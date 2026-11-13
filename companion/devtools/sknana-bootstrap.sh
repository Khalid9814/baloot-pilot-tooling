#!/usr/bin/env bash
set -Eeuo pipefail

# Bootstrap the pinned Flutter SDK and pub cache in a user's home directory.
# Android tooling and license decisions live in sknana-android-bootstrap.sh.
# This script deliberately does not invoke apt, sudo, or alter shell startup files.

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE_ROOT="${BALOOT_WORKSPACE_ROOT:-$(cd -- "$SCRIPT_DIR/../.." && pwd)}"
REPO_ROOT="${BALOOT_REPO_ROOT:-$WORKSPACE_ROOT/baloot-platform}"

fail() {
  printf 'sknana-bootstrap: %s\n' "$*" >&2
  exit 1
}

if ! git -C "$REPO_ROOT" rev-parse --show-toplevel >/dev/null 2>&1; then
  fail "expected the repository at $REPO_ROOT; set BALOOT_REPO_ROOT if it is elsewhere"
fi

MISSING_TOOLS=()
APT_PACKAGES=()
require_tool() {
  local tool="$1"
  local package="$2"
  if ! command -v "$tool" >/dev/null 2>&1; then
    MISSING_TOOLS+=("$tool")
    APT_PACKAGES+=("$package")
  fi
}

require_tool curl curl
require_tool git git
require_tool python3 python3
require_tool tar tar
require_tool xz xz-utils
require_tool sha256sum coreutils

if (( ${#MISSING_TOOLS[@]} > 0 )); then
  printf 'Missing required commands: %s\n' "${MISSING_TOOLS[*]}" >&2
  printf 'Required Ubuntu apt packages (this script does not use sudo): %s\n' \
    "$(printf '%s\n' "${APT_PACKAGES[@]}" | sort -u | tr '\n' ' ')" >&2
  printf 'Ask an administrator to install those packages, then rerun this script.\n' >&2
  exit 2
fi

# Read the repository's exact pin, then pair it with the official Flutter
# release metadata so the SDK archive and its SHA-256 are verified before use.
RELEASE_INFO="$(python3 - "$REPO_ROOT" <<'PY'
import json
import re
import sys
import urllib.request
from pathlib import Path

repo = Path(sys.argv[1])
version_re = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
workflow_re = re.compile(r"^\s*flutter-version:\s*[\"']?([0-9]+\.[0-9]+\.[0-9]+)[\"']?\s*(?:#.*)?$")
pubspec_re = re.compile(r"^\s+flutter:\s*[\"']?([0-9]+\.[0-9]+\.[0-9]+)[\"']?\s*(?:#.*)?$")

version = None
source = None
fvmrc = repo / ".fvmrc"
if fvmrc.is_file():
    config = json.loads(fvmrc.read_text(encoding="utf-8"))
    version = config if isinstance(config, str) else config.get("flutter") or config.get("flutterVersion")
    source = ".fvmrc"
    if not isinstance(version, str) or not version_re.fullmatch(version):
        raise SystemExit(".fvmrc must contain an exact Flutter version")
else:
    versions = set()
    paths = []
    workflow_dir = repo / ".github" / "workflows"
    if workflow_dir.is_dir():
        for path in sorted((*workflow_dir.glob("*.yml"), *workflow_dir.glob("*.yaml"))):
            for line in path.read_text(encoding="utf-8").splitlines():
                match = workflow_re.match(line)
                if match:
                    versions.add(match.group(1))
                    paths.append(str(path.relative_to(repo)))
    if len(versions) > 1:
        raise SystemExit(f"Flutter workflow pins disagree: {sorted(versions)}")
    if versions:
        version = next(iter(versions))
        source = ", ".join(sorted(set(paths)))
        pubspec = repo / "apps" / "mobile" / "pubspec.yaml"
        pins = {
            match.group(1)
            for line in pubspec.read_text(encoding="utf-8").splitlines()
            if (match := pubspec_re.match(line))
        } if pubspec.is_file() else set()
        if pins and pins != {version}:
            raise SystemExit(f"pubspec Flutter pin {sorted(pins)} disagrees with workflows ({version})")
    else:
        pubspec = repo / "apps" / "mobile" / "pubspec.yaml"
        pins = {
            match.group(1)
            for line in pubspec.read_text(encoding="utf-8").splitlines()
            if (match := pubspec_re.match(line))
        } if pubspec.is_file() else set()
        if len(pins) != 1:
            raise SystemExit("No exact Flutter version pin found in .fvmrc, workflows, or pubspec.yaml")
        version = next(iter(pins))
        source = "apps/mobile/pubspec.yaml"

url = "https://storage.googleapis.com/flutter_infra_release/releases/releases_linux.json"
with urllib.request.urlopen(url, timeout=45) as response:
    releases = json.load(response)["releases"]
matches = [
    release for release in releases
    if release.get("version") == version
    and release.get("channel") == "stable"
    and release.get("archive", "").endswith(f"linux/flutter_linux_{version}-stable.tar.xz")
]
if len(matches) != 1:
    raise SystemExit(f"Expected one official stable Flutter {version} Linux archive; found {len(matches)}")
release = matches[0]
for field in ("archive", "sha256", "dart_sdk_version"):
    if not release.get(field):
        raise SystemExit(f"Official release metadata is missing {field}")
print(version)
print(source)
print(release["archive"])
print(release["sha256"])
print(release["dart_sdk_version"])
PY
)"
mapfile -t RELEASE_FIELDS <<< "$RELEASE_INFO"
if (( ${#RELEASE_FIELDS[@]} != 5 )); then
  fail "could not read Flutter release metadata"
fi
FLUTTER_VERSION="${RELEASE_FIELDS[0]}"
FLUTTER_PIN_SOURCE="${RELEASE_FIELDS[1]}"
FLUTTER_ARCHIVE="${RELEASE_FIELDS[2]}"
FLUTTER_SHA256="${RELEASE_FIELDS[3]}"
EXPECTED_DART_VERSION="${RELEASE_FIELDS[4]}"

HOME_SDK="$HOME/sdk"
mkdir -p "$HOME_SDK" "$HOME/.cache/baloot-pub"
FLUTTER_HOME="$HOME_SDK/flutter-$FLUTTER_VERSION"
DOWNLOAD_TMP=""
INSTALL_TMP=""

flutter_machine_versions() {
  local output
  output="$(CI=true "$FLUTTER_HOME/bin/flutter" --disable-analytics --version --machine 2>&1)" || return
  python3 "$SCRIPT_DIR/flutter_machine.py" <<< "$output"
}

cleanup() {
  [[ -z "$DOWNLOAD_TMP" ]] || rm -rf -- "$DOWNLOAD_TMP"
  [[ -z "$INSTALL_TMP" ]] || rm -rf -- "$INSTALL_TMP"
}
trap cleanup EXIT

release_cache="$HOME/.cache/baloot-sdk-downloads/flutter/linux-x86_64/$FLUTTER_VERSION-$FLUTTER_SHA256"
archive_path="$release_cache/flutter_linux_${FLUTTER_VERSION}-stable.tar.xz"
mkdir -p "$release_cache"

if [[ -e "$FLUTTER_HOME" || -L "$FLUTTER_HOME" ]]; then
  [[ -x "$FLUTTER_HOME/bin/flutter" ]] || fail "existing Flutter target is not an SDK: $FLUTTER_HOME"
  existing_versions="$(flutter_machine_versions)" || fail "could not read version metadata from $FLUTTER_HOME"
  mapfile -t existing_version_fields <<< "$existing_versions"
  (( ${#existing_version_fields[@]} == 2 )) || fail "Flutter returned incomplete version metadata at $FLUTTER_HOME"
  actual_flutter_version="${existing_version_fields[0]}"
  actual_dart_version="${existing_version_fields[1]}"
  [[ "$actual_flutter_version" == "$FLUTTER_VERSION" ]] || fail "refusing to replace $FLUTTER_HOME (it reports Flutter $actual_flutter_version)"
  [[ "$actual_dart_version" == "$EXPECTED_DART_VERSION" ]] || fail "SDK Dart version mismatch at $FLUTTER_HOME"
else
  if [[ ! -f "$archive_path" ]]; then
    DOWNLOAD_TMP="$(mktemp -d "$release_cache/.download.XXXXXX")"
    curl --fail --location --retry 3 --silent --show-error \
      "https://storage.googleapis.com/flutter_infra_release/releases/$FLUTTER_ARCHIVE" \
      --output "$DOWNLOAD_TMP/flutter.tar.xz"
    printf '%s  %s\n' "$FLUTTER_SHA256" "$DOWNLOAD_TMP/flutter.tar.xz" | sha256sum --check --status \
      || fail "official Flutter archive SHA-256 did not match release metadata"
    mv -- "$DOWNLOAD_TMP/flutter.tar.xz" "$archive_path"
    rm -rf -- "$DOWNLOAD_TMP"
    DOWNLOAD_TMP=""
  else
    printf '%s  %s\n' "$FLUTTER_SHA256" "$archive_path" | sha256sum --check --status \
      || fail "cached Flutter archive SHA-256 did not match release metadata"
  fi
  INSTALL_TMP="$(mktemp -d "$HOME_SDK/.flutter-$FLUTTER_VERSION.XXXXXX")"
  tar -xJf "$archive_path" -C "$INSTALL_TMP"
  [[ -x "$INSTALL_TMP/flutter/bin/flutter" ]] || fail "official archive did not contain flutter/bin/flutter"
  mv -- "$INSTALL_TMP/flutter" "$FLUTTER_HOME"
  rm -rf -- "$INSTALL_TMP"
  INSTALL_TMP=""
fi

# Persist the analytics opt-out before normal Flutter commands. CI suppresses
# first-run welcome prompts; the JSON reader still tolerates startup text.
CI=true "$FLUTTER_HOME/bin/flutter" --disable-analytics config --no-analytics >/dev/null 2>&1 \
  || fail "could not disable Flutter analytics"
FLUTTER_VERSION_INFO="$(flutter_machine_versions)" || fail "could not read Flutter version metadata"
mapfile -t FLUTTER_VERSION_FIELDS <<< "$FLUTTER_VERSION_INFO"
(( ${#FLUTTER_VERSION_FIELDS[@]} == 2 )) || fail "Flutter returned incomplete version metadata"
ACTUAL_FLUTTER_VERSION="${FLUTTER_VERSION_FIELDS[0]}"
ACTUAL_DART_VERSION="${FLUTTER_VERSION_FIELDS[1]}"
[[ "$ACTUAL_FLUTTER_VERSION" == "$FLUTTER_VERSION" ]] || fail "installed Flutter reports $ACTUAL_FLUTTER_VERSION, expected $FLUTTER_VERSION"
[[ "$ACTUAL_DART_VERSION" == "$EXPECTED_DART_VERSION" ]] || fail "installed Dart reports $ACTUAL_DART_VERSION, expected $EXPECTED_DART_VERSION"

export FLUTTER_ROOT="$FLUTTER_HOME"
export PATH="$FLUTTER_HOME/bin:$PATH"

printf 'Flutter pin: %s from %s (Dart %s)\n' "$FLUTTER_VERSION" "$FLUTTER_PIN_SOURCE" "$ACTUAL_DART_VERSION"
printf 'Flutter SDK: %s\n' "$FLUTTER_HOME"

python3 "$SCRIPT_DIR/wt.py" pub-bootstrap --repo "$REPO_ROOT" --flutter-home "$FLUTTER_HOME"
PUB_CACHE="$(python3 - "$SCRIPT_DIR" "$REPO_ROOT" "$FLUTTER_HOME" "$FLUTTER_VERSION" <<'PY'
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from wt import pub_cache_path

print(pub_cache_path(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]))
PY
)"
export PUB_CACHE
printf 'PUB_CACHE: %s\n' "$PUB_CACHE"

printf '\nFlutter and pub bootstrap complete.\n'
printf 'For mobile worktrees, wt.py run <name> --mobile -- flutter test sets FLUTTER_ROOT and the lockfile-keyed PUB_CACHE automatically.\n'
printf 'Run ./sknana-android-bootstrap.sh interactively only if you want the isolated Android SDK and emulator.\n'
printf 'FLUTTER_ROOT=%s\nPUB_CACHE=%s\n' "$FLUTTER_ROOT" "$PUB_CACHE"
