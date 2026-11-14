#!/usr/bin/env python3
"""Create isolated Baloot worktrees with reusable download caches."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Sequence

from flutter_machine import parse_flutter_machine_output
from mainsync import main as sync_main


NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
VERSION_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?\Z")
WORKFLOW_PIN_RE = re.compile(r"^\s*flutter-version:\s*[\"']?([0-9]+\.[0-9]+\.[0-9]+)[\"']?\s*(?:#.*)?$")
PUBSPEC_FLUTTER_PIN_RE = re.compile(r"^\s+flutter:\s*[\"']?([0-9]+\.[0-9]+\.[0-9]+)[\"']?\s*(?:#.*)?$")
PLACEHOLDER_DATABASE_URL = "postgresql://codex:codex@127.0.0.1:1/baloot_codegen"


class ToolError(RuntimeError):
    """Raised for an invalid or unsafe tool operation."""


def workspace_root() -> Path:
    value = os.environ.get("BALOOT_WORKSPACE_ROOT")
    if value:
        return Path(value).expanduser().resolve()
    return Path(__file__).resolve().parents[2]


def repo_root() -> Path:
    value = os.environ.get("BALOOT_REPO_ROOT")
    root = Path(value).expanduser() if value else workspace_root() / "baloot-platform"
    root = root.resolve()
    result = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--show-toplevel"],
        check=True,
        capture_output=True,
        text=True,
    )
    git_root = Path(result.stdout.strip()).resolve()
    if git_root != root:
        raise ToolError(f"Configured repo root is not the Git toplevel: {root}")
    return root


def worktree_parent(root: Path | None = None) -> Path:
    return (root or repo_root()).parent.resolve()


def validate_name(name: str) -> str:
    if not NAME_RE.fullmatch(name) or name in {".", ".."}:
        raise ToolError("Worktree name must be one safe path component (letters, digits, ., _ or -).")
    return name


def worktree_path(name: str, root: Path | None = None) -> Path:
    safe_name = validate_name(name)
    return worktree_parent(root) / f"wt-{safe_name}"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def platform_key() -> str:
    system = platform.system().lower().replace(" ", "")
    machine = platform.machine().lower().replace(" ", "")
    distro = "unknown"
    distro_version = "unknown"
    if system == "linux":
        try:
            os_release = platform.freedesktop_os_release()
            distro = os_release.get("ID", "linux").lower()
            distro_version = os_release.get("VERSION_ID", "unknown").lower()
        except (AttributeError, OSError):
            distro = "linux"
        libc, libc_version = platform.libc_ver()
        libc_tag = f"{libc.lower()}{libc_version}" if libc else "libc-unknown"
        return key_segment(f"{system}-{distro}{distro_version}-{machine}-{libc_tag}")
    return key_segment(f"{system}-{platform.release()}-{machine}")


def key_segment(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", value)


def npm_cache_key(
    lock_hash: str,
    node_version: str,
    npm_version: str,
    platform_tag: str,
) -> str:
    return "-".join(
        (
            lock_hash,
            f"node-{key_segment(node_version)}",
            f"npm-{key_segment(npm_version)}",
            key_segment(platform_tag),
        )
    )


def prisma_cache_key(
    lock_hashes: Sequence[str],
    node_version: str,
    npm_version: str,
    platform_tag: str,
) -> str:
    combined = hashlib.sha256("\n".join(sorted(lock_hashes)).encode("ascii")).hexdigest()
    return npm_cache_key(combined, node_version, npm_version, platform_tag)


def read_flutter_pin(root: Path | None = None) -> tuple[str, str]:
    repo = root or repo_root()
    fvmrc = repo / ".fvmrc"
    if fvmrc.is_file():
        try:
            config = json.loads(fvmrc.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as error:
            raise ToolError(f"Cannot parse {fvmrc}: {error}") from error
        pin = config if isinstance(config, str) else config.get("flutter") or config.get("flutterVersion")
        if not isinstance(pin, str) or not VERSION_RE.fullmatch(pin):
            raise ToolError(f"{fvmrc} must contain an exact Flutter version.")
        return pin, ".fvmrc"

    workflow_versions: set[str] = set()
    workflow_paths: list[str] = []
    workflow_dir = repo / ".github" / "workflows"
    if workflow_dir.is_dir():
        for path in sorted((*workflow_dir.glob("*.yml"), *workflow_dir.glob("*.yaml"))):
            for line in path.read_text(encoding="utf-8").splitlines():
                match = WORKFLOW_PIN_RE.match(line)
                if match:
                    workflow_versions.add(match.group(1))
                    workflow_paths.append(str(path.relative_to(repo)))
    if workflow_versions:
        if len(workflow_versions) != 1:
            raise ToolError(f"Flutter workflow pins disagree: {sorted(workflow_versions)}")
        version = next(iter(workflow_versions))
        pubspec = repo / "apps" / "mobile" / "pubspec.yaml"
        pubspec_versions = {
            match.group(1)
            for line in pubspec.read_text(encoding="utf-8").splitlines()
            if (match := PUBSPEC_FLUTTER_PIN_RE.match(line))
        } if pubspec.is_file() else set()
        if pubspec_versions and pubspec_versions != {version}:
            raise ToolError(f"pubspec Flutter pin {sorted(pubspec_versions)} disagrees with workflows ({version}).")
        return version, ", ".join(sorted(set(workflow_paths)))

    pubspec = repo / "apps" / "mobile" / "pubspec.yaml"
    if pubspec.is_file():
        versions = {
            match.group(1)
            for line in pubspec.read_text(encoding="utf-8").splitlines()
            if (match := PUBSPEC_FLUTTER_PIN_RE.match(line))
        }
        if len(versions) == 1:
            return next(iter(versions)), "apps/mobile/pubspec.yaml"
    raise ToolError("No exact Flutter SDK pin found in .fvmrc, CI workflows, or apps/mobile/pubspec.yaml.")


def command_output(args: Sequence[str], cwd: Path | None = None) -> str:
    result = subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True)
    return result.stdout.strip()


def node_toolchain() -> tuple[str, str]:
    return command_output(["node", "--version"]), command_output(["npm", "--version"])


def lockfiles(root: Path) -> list[tuple[str, Path]]:
    candidates = [
        ("root", root / "package-lock.json"),
        ("apps-api", root / "apps" / "api" / "package-lock.json"),
    ]
    existing = [(label, path) for label, path in candidates if path.is_file()]
    if not existing or existing[0][0] != "root":
        raise ToolError(f"Root package-lock.json is required in {root}.")
    if (root / "apps" / "api").is_dir() and not (root / "apps" / "api" / "package-lock.json").is_file():
        raise ToolError("apps/api exists but has no package-lock.json.")
    return existing


def timed_run(
    label: str,
    args: Sequence[str],
    cwd: Path,
    env: dict[str, str],
) -> float:
    started = time.perf_counter()
    print(f"[run] {label}: {' '.join(args)} (cwd={cwd})", flush=True)
    subprocess.run(args, cwd=cwd, env=env, check=True)
    elapsed = time.perf_counter() - started
    print(f"[time] {label}: {elapsed:.2f}s", flush=True)
    return elapsed


def verify_prisma_engine_cache(api_dir: Path, env: dict[str, str], expected_cache_home: Path) -> None:
    result = subprocess.run(
        ["npm", "exec", "--", "prisma", "debug"],
        cwd=api_dir,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    output = result.stdout + "\n" + result.stderr
    match = re.search(
        r"Local cache directory for engines files\s*[-]+\s*Path:\s*(\S+)",
        output,
        flags=re.IGNORECASE,
    )
    if not match:
        raise ToolError("Prisma debug output did not report its engine cache directory.")
    actual = Path(match.group(1)).resolve()
    expected = (expected_cache_home / "prisma").resolve()
    if actual != expected:
        raise ToolError(f"Prisma engine cache mismatch: expected {expected}, got {actual}")
    print(f"[cache] Prisma debug verified engines directory: {actual}", flush=True)


def install_worktree(root: Path) -> None:
    lock_list = lockfiles(root)
    node_version, npm_version = node_toolchain()
    platform_tag = platform_key()
    lock_hashes = [sha256_file(path) for _, path in lock_list]
    prisma_key = prisma_cache_key(lock_hashes, node_version, npm_version, platform_tag)
    prisma_cache_home = Path.home() / ".cache" / "baloot-prisma" / prisma_key
    prisma_cache_home.mkdir(parents=True, exist_ok=True)

    print(f"[toolchain] node={node_version} npm={npm_version} platform={platform_tag}", flush=True)
    print(f"[cache] Prisma XDG_CACHE_HOME={prisma_cache_home}; engines={prisma_cache_home / 'prisma'}", flush=True)
    install_env = os.environ.copy()
    install_env["XDG_CACHE_HOME"] = str(prisma_cache_home)
    install_env["DATABASE_URL"] = PLACEHOLDER_DATABASE_URL
    measurements: list[tuple[str, str, float, Path]] = []

    for (label, lockfile), lock_hash in zip(lock_list, lock_hashes):
        cache_key = npm_cache_key(lock_hash, node_version, npm_version, platform_tag)
        npm_cache = Path.home() / ".cache" / "baloot-npm" / cache_key
        npm_cache.mkdir(parents=True, exist_ok=True)
        install_env["npm_config_cache"] = str(npm_cache)
        install_env["npm_config_prefer_offline"] = "true"
        package_dir = root if label == "root" else root / "apps" / "api"
        elapsed = timed_run(f"npm-ci-{label}", ["flock", "-x", str(Path.home() / ".cache" / "baloot-npm-ci.lock"), "nice", "-n", "10", "npm", "ci", "--prefer-offline", "--no-audit", "--no-fund"], package_dir, install_env)
        measurements.append((label, lock_hash, elapsed, npm_cache))

    api_dir = root / "apps" / "api"
    if api_dir.is_dir():
        generate_env = install_env.copy()
        generate_env["DATABASE_URL"] = PLACEHOLDER_DATABASE_URL
        generate_env["XDG_CACHE_HOME"] = str(prisma_cache_home)
        timed_run("prisma-generate", ["npm", "run", "db:generate"], api_dir, generate_env)
        verify_prisma_engine_cache(api_dir, generate_env, prisma_cache_home)

    build_env = install_env.copy()
    build_env["XDG_CACHE_HOME"] = str(prisma_cache_home)
    timed_run("rule-engine-build", ["npm", "run", "build:rule-engine"], root, build_env)
    # Claude 2026-11-03: apps/api imports packages/game-protocol/dist (env.ts); build it too (verify-impl-lr182b-r2 setup failure).
    timed_run("game-protocol-build", ["npm", "run", "build:game-protocol"], root, build_env)

    print("[install-summary] npm ci timings:", flush=True)
    for label, lock_hash, elapsed, cache in measurements:
        print(
            f"[install-summary] {label}: {elapsed:.2f}s lock_sha256={lock_hash} npm_cache={cache}",
            flush=True,
        )
    print("[install-summary] npm caches contain package downloads only; node_modules, Prisma client output, and build output stay in this worktree.", flush=True)


def parse_worktree_paths(output: str) -> set[Path]:
    result: set[Path] = set()
    for line in output.splitlines():
        if line.startswith("worktree "):
            result.add(Path(line[len("worktree "):]).resolve())
    return result


def registered_paths(root: Path) -> set[Path]:
    output = command_output(["git", "-C", str(root), "worktree", "list", "--porcelain"])
    return parse_worktree_paths(output)


def get_worktree(name: str, root: Path) -> Path:
    expected = worktree_path(name, root)
    if expected.resolve() not in registered_paths(root):
        raise ToolError(f"Exact worktree path is not registered: {expected}")
    return expected


def add_worktree(name: str, ref: str, detach: bool = False) -> Path:
    safe_name = validate_name(name)
    if not ref or ref.startswith("-") or "\n" in ref or "\0" in ref:
        raise ToolError("Ref must be a non-empty Git ref and cannot start with '-'.")
    root = repo_root()
    path = worktree_path(safe_name, root)
    if path.exists() or path.is_symlink():
        raise ToolError(f"Target path already exists: {path}")
    if detach:
        args = ["git", "-C", str(root), "worktree", "add", "--detach", str(path), ref]
    else:
        args = ["git", "-C", str(root), "worktree", "add", "-b", f"codex/{safe_name}", str(path), ref]
    subprocess.run(args, check=True)
    print(f"[worktree] created {path}", flush=True)
    try:
        install_worktree(path)
    except Exception:
        print(f"[worktree] setup failed; retained for inspection at {path}", file=sys.stderr, flush=True)
        raise
    return path


def remove_worktree(name: str) -> Path:
    root = repo_root()
    path = get_worktree(name, root)
    if path.resolve() == root.resolve():
        raise ToolError("Refusing to remove the main clone.")
    status = command_output(
        ["git", "-C", str(path), "status", "--porcelain=v1", "--untracked-files=all"]
    )
    if status:
        raise ToolError(
            f"Refusing to remove a worktree with tracked changes or visible untracked files: {path}\n{status}"
        )
    # --force only removes ignored install/build artifacts after status has proved the
    # exact worktree has no tracked changes or non-ignored untracked files.
    subprocess.run(
        ["git", "-C", str(root), "worktree", "remove", "--force", str(path)],
        check=True,
    )
    print(f"[worktree] removed exact path {path}; its branch, if any, was retained.", flush=True)
    return path


def flutter_dart_version(flutter_home: Path) -> str:
    version_file = flutter_home / "bin" / "cache" / "dart-sdk" / "version"
    if version_file.is_file():
        return version_file.read_text(encoding="utf-8").strip()
    env = os.environ.copy()
    env["CI"] = "true"
    result = subprocess.run(
        [
            str(flutter_home / "bin" / "flutter"),
            "--disable-analytics",
            "--version",
            "--machine",
        ],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )
    try:
        version = parse_flutter_machine_output(f"{result.stdout}\n{result.stderr}")
        return version["dartSdkVersion"]
    except (ValueError, KeyError, TypeError) as error:
        raise ToolError(f"Could not determine Dart SDK version from {flutter_home}.") from error


def pub_cache_path(root: Path, flutter_home: Path, flutter_version: str | None = None) -> Path:
    lockfile = root / "apps" / "mobile" / "pubspec.lock"
    if not lockfile.is_file():
        raise ToolError(f"Mobile pubspec.lock is missing: {lockfile}")
    version = flutter_version or read_flutter_pin(root)[0]
    dart_version = flutter_dart_version(flutter_home)
    cache_key = "-".join(
        (
            sha256_file(lockfile),
            f"flutter-{key_segment(version)}",
            f"dart-{key_segment(dart_version)}",
            platform_key(),
        )
    )
    return Path.home() / ".cache" / "baloot-pub" / cache_key


@contextmanager
def pub_cache_lock(cache_path: Path):
    lock_dir = cache_path.parent / ".locks"
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock_path = lock_dir / f"{cache_path.name}.lock"
    with lock_path.open("a", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def prepare_pub_dependencies(
    root: Path,
    flutter_home: Path,
    flutter_version: str,
    env: dict[str, str],
) -> Path:
    mobile_dir = root / "apps" / "mobile"
    lockfile = mobile_dir / "pubspec.lock"
    cache_root = Path.home() / ".cache" / "baloot-pub"
    cache_root.mkdir(parents=True, exist_ok=True)
    temporary_cache: Path | None = None

    if not lockfile.is_file():
        temporary_cache = Path(tempfile.mkdtemp(prefix=".bootstrap-", dir=cache_root))
        bootstrap_env = env.copy()
        bootstrap_env["PUB_CACHE"] = str(temporary_cache)
        print("[mobile] pubspec.lock is not tracked in this repo; resolving it with a private, per-worktree cache first.", flush=True)
        subprocess.run(
            [str(flutter_home / "bin" / "flutter"), "pub", "get"],
            cwd=mobile_dir,
            env=bootstrap_env,
            check=True,
        )
        if not lockfile.is_file():
            shutil.rmtree(temporary_cache, ignore_errors=True)
            raise ToolError("flutter pub get did not produce apps/mobile/pubspec.lock.")

    cache_path = pub_cache_path(root, flutter_home, flutter_version)
    try:
        with pub_cache_lock(cache_path):
            if temporary_cache is not None:
                if cache_path.exists():
                    shutil.rmtree(temporary_cache)
                else:
                    temporary_cache.rename(cache_path)
                temporary_cache = None
            cache_path.mkdir(parents=True, exist_ok=True)
            env["PUB_CACHE"] = str(cache_path)
            # A second get updates this worktree's .dart_tool paths after a
            # private bootstrap cache is promoted into the lockfile-keyed cache.
            subprocess.run(
                [str(flutter_home / "bin" / "flutter"), "pub", "get", "--enforce-lockfile"],
                cwd=mobile_dir,
                env=env,
                check=True,
            )
    finally:
        if temporary_cache is not None:
            shutil.rmtree(temporary_cache, ignore_errors=True)
    return cache_path


def android_sdk_for_mobile() -> Path | None:
    configured = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    if configured:
        return Path(configured).expanduser()
    for candidate in (
        Path.home() / "sdk" / "android-sdk-baloot",
        Path.home() / "sdk" / "android-sdk",
    ):
        if candidate.is_dir():
            return candidate
    return None


def java_home_for_mobile() -> Path | None:
    configured = os.environ.get("JAVA_HOME")
    if configured:
        return Path(configured).expanduser()
    for candidate in (
        Path.home() / "sdk" / "jdk17-local",
        Path.home() / "sdk" / "jdk17-openjdk-headless" / "usr",
    ):
        if (candidate / "bin" / "java").is_file():
            return candidate
    return None


def mobile_environment(root: Path, flutter_home_override: Path | None = None) -> tuple[dict[str, str], Path]:
    version, source = read_flutter_pin(root)
    flutter_home = flutter_home_override or (Path.home() / "sdk" / f"flutter-{version}")
    flutter_bin = flutter_home / "bin" / "flutter"
    if not flutter_bin.is_file():
        raise ToolError(
            f"Pinned Flutter {version} is not installed at {flutter_home}. "
            "Use the machine bootstrap or install the official SDK there."
        )
    env = os.environ.copy()
    env["FLUTTER_ROOT"] = str(flutter_home)
    env["PATH"] = str(flutter_home / "bin") + os.pathsep + env.get("PATH", "")
    android_sdk = android_sdk_for_mobile()
    if android_sdk:
        env["ANDROID_HOME"] = str(android_sdk)
        env["ANDROID_SDK_ROOT"] = str(android_sdk)
        env["PATH"] = os.pathsep.join(
            (str(android_sdk / "platform-tools"), str(android_sdk / "emulator"), env["PATH"])
        )
        avd_home = Path.home() / ".android-baloot" / "avd"
        if avd_home.is_dir():
            env.setdefault("ANDROID_AVD_HOME", str(avd_home))
    java_home = java_home_for_mobile()
    if java_home:
        env["JAVA_HOME"] = str(java_home)
        env["PATH"] = str(java_home / "bin") + os.pathsep + env["PATH"]
    pub_cache = prepare_pub_dependencies(root, flutter_home, version, env)
    print(f"[mobile] Flutter {version} from {source}: {flutter_home}", flush=True)
    print(f"[mobile] PUB_CACHE={pub_cache}", flush=True)
    return env, pub_cache


def cli(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    new_parser = commands.add_parser("new", help="create a task or review worktree")
    new_parser.add_argument("name")
    new_parser.add_argument("ref")
    new_parser.add_argument(
        "--detach",
        action="store_true",
        help="make a detached review worktree instead of creating branch codex/<name>",
    )

    rm_parser = commands.add_parser("rm", help="remove exactly ~/work/wt-<name>")
    rm_parser.add_argument("name")

    sync_parser = commands.add_parser("sync", help="merge origin/main with required Codex trailers")
    sync_parser.add_argument("name")

    run_parser = commands.add_parser("run", help="run a command in a registered worktree")
    run_parser.add_argument("name")
    run_parser.add_argument("--mobile", action="store_true", help="use pinned Flutter and PUB_CACHE in apps/mobile")
    run_parser.add_argument("argv", nargs=argparse.REMAINDER)

    pub_parser = commands.add_parser("pub-bootstrap", help="populate the mobile lockfile-keyed PUB_CACHE")
    pub_parser.add_argument("--repo", type=Path, required=True)
    pub_parser.add_argument("--flutter-home", type=Path, required=True)

    args = parser.parse_args(argv)
    try:
        if args.command == "sync":
            return sync_main([str(get_worktree(args.name, repo_root()))])
        if args.command == "new":
            add_worktree(args.name, args.ref, args.detach)
            return 0
        if args.command == "rm":
            remove_worktree(args.name)
            return 0
        if args.command == "pub-bootstrap":
            mobile_environment(args.repo.resolve(), args.flutter_home.expanduser().resolve())
            return 0
        if args.command == "run":
            root = repo_root()
            worktree = get_worktree(args.name, root)
            command = list(args.argv)
            if command and command[0] == "--":
                command.pop(0)
            if not command:
                raise ToolError("Provide a command after --.")
            if args.mobile:
                env, _ = mobile_environment(worktree)
                cwd = worktree / "apps" / "mobile"
                if not cwd.is_dir():
                    raise ToolError(f"Mobile app directory does not exist: {cwd}")
            else:
                env = os.environ.copy()
                cwd = worktree
            subprocess.run(command, cwd=cwd, env=env, check=True)
            return 0
    except (ToolError, subprocess.CalledProcessError, OSError) as error:
        print(f"wt.py: {error}", file=sys.stderr)
        return getattr(error, "returncode", 1) or 1
    return 2


if __name__ == "__main__":
    raise SystemExit(cli())
