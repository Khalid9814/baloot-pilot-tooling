#!/bin/bash
# Owner 2026-11-11 DAILY-POLISH F1(b): the ONE list of host tools the pilot needs. Prints "<tool> present|missing", one per line.
# Run on khalidWorks by sup/health_invariants.py and on sknana by cmdlink.sh ap3-sync (written to baloot-state/host-deps-sknana.txt);
# the watchdog raises CRIT when the two hosts differ. Metadata lines start with #
# so the existing present/missing reader remains authoritative.
set -u
# Match prep.sh's final PATH assignment, which replaces the earlier SDK PATH.
# FLUTTER_ROOT is still exported there, even when flutter is not resolvable.
for _fr in "${FLUTTER_ROOT:-/nonexistent}" "$HOME/development/flutter" "$HOME/flutter" /opt/flutter; do
  [ -x "$_fr/bin/flutter" ] && { export FLUTTER_ROOT="$_fr"; break; }
done
export PATH=${BALOOT_BIN_DIR:-/home/khalid/.npm-global/bin}:/usr/local/bin:/usr/bin:/bin
if timeout -k 1 4 python3 -c 'import psutil' > /dev/null 2>&1; then echo "python3-psutil present"; else echo "python3-psutil missing"; fi
for t in python3 strace socat bwrap node codex gh flutter; do
  executable=$(command -v "$t" 2>/dev/null || true)
  # Lesson 345: prep.sh (line ~1316) and devtools/gate_dart_inputs.py resolve flutter through FLUTTER_ROOT, not PATH;
  # check the tool the way its consumers find it.
  if [ "$t" = flutter ] && [ -x "${FLUTTER_ROOT:-/nonexistent}/bin/flutter" ]; then executable=$FLUTTER_ROOT/bin/flutter; fi
  state=missing; version=unavailable
  if [ -n "$executable" ]; then
    option=--version
    case "$t" in strace|socat) option=-V ;; flutter) option='--no-version-check --version' ;; esac
    # Lesson 345: flutter --version waits on an online version check (>4 s offline); option words are fixed literals.
    # shellcheck disable=SC2086
    if [ "$t" = flutter ]; then
      # Lesson 354: starting the flutter tool takes more than 4 s when the host is loaded (load average 18 with
      # parallel fixers), so the probe reported a present SDK as missing. The SDK records its own installed version;
      # an executable launcher plus a readable version record proves the same thing without starting the tool.
      _real_flutter=$(readlink -f -- "$executable")
      _fv="$(dirname "$(dirname "$_real_flutter")")/bin/cache/flutter.version.json"
      if version=$(python3 -c 'import json,sys;d=json.load(open(sys.argv[1]));print("Flutter",d["frameworkVersion"],d.get("channel",""))' "$_fv" 2>&1); then state=present; fi
    elif version=$(timeout -k 1 4 "$executable" $option 2>&1); then state=present; fi
  fi
  echo "$t $state"
  # Include the selected path and probe result without changing the status protocol.
  version=${version//$'\n'/ }; version=${version//$'\r'/ }
  printf '# %s path=%s version=%.240s\n' "$t" "${executable:-unresolved}" "$version"
done
exit 0  # telemetry only; dependency detection must never stop preparation
