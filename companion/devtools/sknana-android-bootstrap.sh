#!/usr/bin/env bash
set -Eeuo pipefail

# Optional Android SDK/emulator setup. The owner must run this in an
# interactive shell and make each Android SDK license decision themselves.

SCRIPT_NAME="${BASH_SOURCE[0]}"
fail() {
  printf '%s: %s\n' "$(basename -- "$SCRIPT_NAME")" "$*" >&2
  exit 1
}

if [[ ! -t 0 ]]; then
  fail "run this optional Android setup interactively so you can review the SDK licenses"
fi

printf 'This will configure an isolated Android SDK under %s/sdk/android-sdk-baloot.\n' "$HOME"
printf 'Android SDK license prompts will be shown; accept only licenses you agree to.\n'
read -r -p 'Continue with Android SDK/emulator setup? [y/N] ' continue_setup
case "$continue_setup" in
  [Yy]|[Yy][Ee][Ss]) ;;
  *) printf 'Android SDK setup cancelled.\n'; exit 0 ;;
esac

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
require_tool sha256sum coreutils
require_tool unzip unzip
require_tool java openjdk-17-jdk-headless
require_tool ldd libc-bin
require_tool ldconfig libc-bin

if (( ${#MISSING_TOOLS[@]} > 0 )); then
  printf 'Missing required commands: %s\n' "${MISSING_TOOLS[*]}" >&2
  printf 'Required Ubuntu apt packages (this script does not use sudo): %s\n' \
    "$(printf '%s\n' "${APT_PACKAGES[@]}" | sort -u | tr '\n' ' ')" >&2
  printf 'Ask an administrator to install those packages, then rerun this script.\n' >&2
  exit 2
fi

if ! java -version 2>&1 | head -1 | grep -Eq '"(17|1[89]|[2-9][0-9])([.]|")'; then
  printf 'Java 17 or newer is required for the Android toolchain. Install apt package openjdk-17-jdk-headless.\n' >&2
  exit 2
fi

if ! ldconfig -p 2>/dev/null | grep -q 'libGLU.so.1'; then
  printf 'Missing Android Emulator prerequisite: libGLU.so.1. Install Ubuntu apt package libglu1-mesa, then rerun.\n' >&2
  exit 2
fi

if [[ "$(uname -m)" != "x86_64" ]]; then
  fail "this Android emulator setup currently supports x86_64 Linux hosts; found $(uname -m)"
fi

HOME_SDK="$HOME/sdk"
ANDROID_HOME="$HOME_SDK/android-sdk-baloot"
ANDROID_USER_HOME="$HOME/.android-baloot"
ANDROID_AVD_HOME="$ANDROID_USER_HOME/avd"
export ANDROID_HOME ANDROID_USER_HOME ANDROID_AVD_HOME
export ANDROID_SDK_ROOT="$ANDROID_HOME"

ANDROID_TOOLS_REVISION="15859902"
ANDROID_TOOLS_SHA256="4e4c464f145a7512b57d088ac6c278c03c9eea610886b35a5e0804e74eedf583"
ANDROID_TOOLS_ARCHIVE="$HOME/.cache/baloot-sdk-downloads/android/commandlinetools-linux-${ANDROID_TOOLS_REVISION}_${ANDROID_TOOLS_SHA256}.zip"
DOWNLOAD_TMP=""
INSTALL_TMP=""
cleanup() {
  [[ -z "$DOWNLOAD_TMP" ]] || rm -rf -- "$DOWNLOAD_TMP"
  [[ -z "$INSTALL_TMP" ]] || rm -rf -- "$INSTALL_TMP"
}
trap cleanup EXIT

mkdir -p "$(dirname "$ANDROID_TOOLS_ARCHIVE")" "$ANDROID_HOME/cmdline-tools" "$ANDROID_USER_HOME"
if [[ ! -f "$ANDROID_TOOLS_ARCHIVE" ]]; then
  DOWNLOAD_TMP="$(mktemp -d "$HOME/.cache/baloot-sdk-downloads/android/.download.XXXXXX")"
  curl --fail --location --retry 3 --silent --show-error \
    "https://dl.google.com/android/repository/commandlinetools-linux-${ANDROID_TOOLS_REVISION}_latest.zip" \
    --output "$DOWNLOAD_TMP/android-tools.zip"
  printf '%s  %s\n' "$ANDROID_TOOLS_SHA256" "$DOWNLOAD_TMP/android-tools.zip" | sha256sum --check --status \
    || fail "Android command-line tools SHA-256 did not match Google's published checksum"
  mv -- "$DOWNLOAD_TMP/android-tools.zip" "$ANDROID_TOOLS_ARCHIVE"
  rm -rf -- "$DOWNLOAD_TMP"
  DOWNLOAD_TMP=""
else
  printf '%s  %s\n' "$ANDROID_TOOLS_SHA256" "$ANDROID_TOOLS_ARCHIVE" | sha256sum --check --status \
    || fail "cached Android command-line tools SHA-256 did not match Google's published checksum"
fi

SDK_TOOLS="$ANDROID_HOME/cmdline-tools/latest"
SDK_TOOLS_MARKER="$SDK_TOOLS/.baloot-commandlinetools-revision"
if [[ -e "$SDK_TOOLS" ]]; then
  [[ -f "$SDK_TOOLS_MARKER" && "$(cat "$SDK_TOOLS_MARKER")" == "$ANDROID_TOOLS_REVISION" ]] \
    || fail "refusing to replace unrecognized existing SDK tools at $SDK_TOOLS"
else
  INSTALL_TMP="$(mktemp -d "$ANDROID_HOME/cmdline-tools/.install.XXXXXX")"
  unzip -q "$ANDROID_TOOLS_ARCHIVE" -d "$INSTALL_TMP"
  [[ -x "$INSTALL_TMP/cmdline-tools/bin/sdkmanager" ]] || fail "Android command-line tools archive layout was unexpected"
  mv -- "$INSTALL_TMP/cmdline-tools" "$SDK_TOOLS"
  printf '%s\n' "$ANDROID_TOOLS_REVISION" > "$SDK_TOOLS_MARKER"
  rm -rf -- "$INSTALL_TMP"
  INSTALL_TMP=""
fi

SDKMANAGER="$SDK_TOOLS/bin/sdkmanager"
AVDMANAGER="$SDK_TOOLS/bin/avdmanager"
EMULATOR="$ANDROID_HOME/emulator/emulator"
export PATH="$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$SDK_TOOLS/bin:$PATH"

printf '\nReview the Android SDK license prompts below.\n'
"$SDKMANAGER" --sdk_root="$ANDROID_HOME" --licenses
"$SDKMANAGER" --sdk_root="$ANDROID_HOME" \
  "platform-tools" \
  "platforms;android-36" \
  "build-tools;36.0.0" \
  "emulator" \
  "system-images;android-36;google_apis;x86_64"

if ! "$AVDMANAGER" list avd | grep -Fq "Name: Baloot_API_36"; then
  "$AVDMANAGER" create avd \
    --name "Baloot_API_36" \
    --package "system-images;android-36;google_apis;x86_64" \
    --device "pixel_2"
fi

if [[ -x "$EMULATOR" ]]; then
  MISSING_EMULATOR_LIBS="$(ldd "$EMULATOR" 2>/dev/null | awk '/not found/ {print $1}' | sort -u || true)"
  if [[ -n "$MISSING_EMULATOR_LIBS" ]]; then
    printf 'Android Emulator has missing shared libraries: %s\n' "$MISSING_EMULATOR_LIBS" >&2
    printf 'Check Ubuntu apt packages for those libraries; this script does not invoke apt or sudo.\n' >&2
  fi
fi

IS_WSL=0
if grep -qiE 'microsoft|wsl' /proc/sys/kernel/osrelease 2>/dev/null; then
  IS_WSL=1
fi

KVM_READY=0
if [[ -r /dev/kvm && -w /dev/kvm && -x "$EMULATOR" ]]; then
  set +e
  ACCEL_OUTPUT="$("$EMULATOR" -accel-check 2>&1)"
  ACCEL_STATUS=$?
  set -e
  printf '%s\n' "$ACCEL_OUTPUT"
  if (( ACCEL_STATUS == 0 )) && grep -qi 'usable' <<< "$ACCEL_OUTPUT"; then
    KVM_READY=1
  fi
fi

if (( KVM_READY == 1 )); then
  printf 'Android emulator acceleration: KVM is usable.\n'
  printf 'Launch with: %s -avd Baloot_API_36\n' "$EMULATOR"
  if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
    printf 'No GUI display was detected; for headless runs use: %s -avd Baloot_API_36 -no-window -no-audio\n' "$EMULATOR"
  fi
elif (( IS_WSL == 1 )); then
  printf 'Android Emulator packages and AVD are installed, but this WSL instance has no usable /dev/kvm.\n' >&2
  printf 'The Linux Android Emulator cannot run with supported acceleration without KVM. No apt package can add missing WSL KVM passthrough.\n' >&2
  printf 'Use a WSL kernel/host that exposes readable and writable /dev/kvm, or run the emulator on Windows with Windows Hypervisor Platform and connect from WSL using adb.\n' >&2
else
  printf 'Android Emulator packages and AVD are installed, but KVM is unavailable or inaccessible to this user.\n' >&2
  printf 'Check CPU virtualization, /dev/kvm, and user access to the kvm group; a missing device or group access requires host/admin configuration.\n' >&2
fi

printf '\nAndroid SDK setup complete.\n'
printf 'ANDROID_HOME=%s\nANDROID_AVD_HOME=%s\n' "$ANDROID_HOME" "$ANDROID_AVD_HOME"
