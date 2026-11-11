#!/bin/bash
# Owner 2026-11-11 DAILY-POLISH F1(b): the ONE list of host tools the pilot needs. Prints "<tool> present|missing", one per line.
# Run on khalidWorks by sup/health_invariants.py and on sknana by cmdlink.sh ap3-sync (written to baloot-state/host-deps-sknana.txt);
# the watchdog raises CRIT when the two hosts differ. PATH = the slot PATH (prep.sh: BALOOT_BIN_DIR + Flutter) on either host.
set -u
P=$HOME/.npm-global/bin:$HOME/.local/bin
for d in "$HOME"/.nvm/versions/node/*/bin; do [ -d "$d" ] && P=$P:$d; done
for _fr in "$HOME/development/flutter" "$HOME/flutter" /opt/flutter; do [ -x "$_fr/bin/flutter" ] && { P=$P:$_fr/bin; break; }; done
export PATH=$P:/usr/local/bin:/usr/bin:/bin
if python3 -c 'import psutil' > /dev/null 2>&1; then echo "python3-psutil present"; else echo "python3-psutil missing"; fi
for t in python3 strace socat bwrap node codex gh flutter; do
  if command -v "$t" > /dev/null 2>&1; then echo "$t present"; else echo "$t missing"; fi
done
