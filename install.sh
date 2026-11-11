#!/bin/bash
# Copy the private Aqar autopilot and user units; timers are copied but never enabled or started.
set -euo pipefail
SRC=$(cd -- "$(dirname -- "$0")" && pwd)
DEST=${1:-"$HOME/work/baloot-autopilot3"}
UNIT_DIR=${XDG_CONFIG_HOME:-"$HOME/.config"}/systemd/user
mkdir -p "$DEST" "$UNIT_DIR"
cp -a "$SRC/." "$DEST/"
find "$DEST/units" -maxdepth 1 -type f \( -name '*.service' -o -name '*.timer' \) -exec cp -f {} "$UNIT_DIR/" \;
printf 'Installed files in %s and user units in %s. Timer units were copied only; none was enabled or started.\n' "$DEST" "$UNIT_DIR"
