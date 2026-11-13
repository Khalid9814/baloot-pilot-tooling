#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Why did PR <pr> leave the slot / get blocked? Compact, ANSI-free extract (supervisor 2026-10-30, token reduction).
set -u
pr=$1; S=/home/khalid/work/baloot-autopilot3/baloot-state; R=Khalid9814/baloot-platform; ev=$S/evidence-$pr.md
[ -f "$ev" ] || { echo "no evidence-$pr.md"; exit 1; }
head -1 "$ev"
strip() { sed -E 's/\x1b\[[0-9;]*m//g; s/\^\[\[[0-9;]*m//g; s/^[^\t]*\t[^\t]*\t[0-9TZ:.-]+ //'; }
if grep -q "^### FAILED" "$ev"; then grep -vE "^### took" "$ev" | sed -E "s/\x1b\[[0-9;]*m//g" | grep -vE "configLoader|VITE_CONFIG_NATIVE|ESM syntax in a file loaded" | cut -c1-300 | head -45; exit 0; fi
if grep -q 'VERDICT' "$ev"; then sed -n '2,45p' "$ev" | cut -c1-400; exit 0; fi
if grep -q 'Unresolved review threads' "$ev"; then grep -vE 'Useful\?|codex-code-review-finding|^$' "$ev" | sed -n '2,60p' | cut -c1-300; exit 0; fi
if grep -q 'Findings on' "$ev"; then sed -n '/Findings on/,$p' "$ev" | grep -vE 'Useful\?|codex-code-review-finding' | cut -c1-400 | head -40; exit 0; fi
extract() { strip | grep -v ' stderr ' | grep -E '×|✗| FAIL |^FAIL|AssertionError|Error:|error TS|^\s*[-+] |❯ .*:[0-9]+|##\[error\]|CANCELLED' | grep -vE 'Process completed|^\s*[-+] (Expected|Received)$' | awk '!seen[$0]++' | cut -c1-300 | head -40; }
out=$(extract < "$ev")
if [ -z "$out" ]; then
  for id in $(grep -oE 'job [0-9]+' "$ev" | awk '{print $2}' | sort -u | head -3); do
    out+=$'\n'"$(cd /home/khalid/work/baloot-platform && gh run view -R "$R" --job "$id" --log-failed 2>/dev/null | extract)"
  done
fi
grep -E '^- (job|CANCELLED)' "$ev" | cut -c1-160
echo "$out"
[ -n "$out" ] || { echo '(no known pattern; raw head of evidence)'; sed -n '2,40p' "$ev" | cut -c1-300; }
