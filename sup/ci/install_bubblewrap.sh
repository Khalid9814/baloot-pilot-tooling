#!/bin/bash
# GitHub release API supplied this official v0.11.1 asset digest (2026-11-14).
set -euo pipefail
sudo apt-get install -y --no-install-recommends gcc libc6-dev pkg-config meson ninja-build libcap-dev libselinux1-dev xz-utils
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
archive="$stage/bubblewrap-0.11.1.tar.xz"
curl --proto '=https' --proto-redir '=https' --tlsv1.2 --fail --location --silent --show-error \
  https://github.com/containers/bubblewrap/releases/download/v0.11.1/bubblewrap-0.11.1.tar.xz \
  --output "$archive"
printf '%s  %s\n' c1b7455a1283b1295879a46d5f001dfd088c0bb0f238abb5e128b3583a246f71 "$archive" | sha256sum --check --strict -
# Extraction and compilation are unprivileged and happen only after verification.
tar -xJf "$archive" -C "$stage"
meson setup "$stage/build" "$stage/bubblewrap-0.11.1" -Dman=disabled -Dselinux=enabled
ninja -C "$stage/build" bwrap
[ "$("$stage/build/bwrap" --version)" = 'bubblewrap 0.11.1' ]
# No setuid bit, sysctl, AppArmor change, or additional sandbox mount.
sudo install -o root -g root -m 0755 "$stage/build/bwrap" /usr/bin/bwrap
[ "$(/usr/bin/bwrap --version)" = 'bubblewrap 0.11.1' ]
