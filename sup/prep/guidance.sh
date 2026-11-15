# Capture exactly the guidance delivered to the writer, then bind that capture at the central RPC.
standing_guidance() {
  local pr="$1" dest="$2" identity
  REPAIR_GUIDANCE_CAPTURE=$(mktemp "$W/.repair-guidance.XXXXXX") || return 1
  REPAIR_GUIDANCE_SHA=invalid; REPAIR_GUIDANCE_FILE_SHA=invalid
  REPAIR_GUIDANCE_PATH=$dest
  identity=$(python3 - "$D/sup" "$S" "$pr" "$dest" "$REPAIR_GUIDANCE_CAPTURE" <<'PYGUIDANCE'
import hashlib,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from repair_lifecycle.records import read
state=Path(sys.argv[2]);pr=int(sys.argv[3]);dest=Path(sys.argv[4])
active=state/f'guidance-{pr}.md';raw=read(active,1024*1024)
parts=[]
# Clocks order historical prose only; they neither consume guidance nor grant authority.
for path in sorted(state.glob(f'guidance-used-{pr}-*.md'),key=lambda p:(p.stat().st_mtime_ns,p.name)):
    value=read(path,1024*1024)
    if value:parts.append((path.name,value))
if raw:parts.append((active.name,raw))
body=b''
if parts:
    body=b"STANDING SUPERVISOR GUIDANCE FOR THIS PR (every round, oldest first; a LATER entry overrides an EARLIER one; these rulings stay in force on every fix round until the PR merges, even when the review findings seem to ask for something else - if a finding conflicts with a ruling, follow the ruling and answer the finding with the ruling's reason).\n"
    for name,value in parts:body+=f'\n===== SUPERVISOR GUIDANCE ({name}) =====\n'.encode()+value
    dest.write_bytes(body)
elif dest.exists():dest.unlink()
Path(sys.argv[5]).write_bytes(body)
print(hashlib.sha256(raw).hexdigest() if raw else '-',hashlib.sha256(body).hexdigest() if body else '-')
PYGUIDANCE
) || return 1
  read -r REPAIR_GUIDANCE_SHA REPAIR_GUIDANCE_FILE_SHA <<< "$identity"
  [ "$REPAIR_GUIDANCE_FILE_SHA" != - ]
}
nochange_job_evidence() { # Enrich merge-slot checks before classifying evidence.
  local pr=$1 ev=${2:-"$S/evidence-$1.md"} id tmp raw raw2
  head -1 "$ev" 2>/dev/null | grep -qE '\(checks[:,]' || return 0
  tmp=$(mktemp "$S/.job-evidence-$pr.XXXXXX") || return 1
  raw=$(mktemp "$S/.job-log-$pr.XXXXXX") || { rm -f "$tmp"; return 1; }
  while read -r id; do
    [ -n "$id" ] || continue
    if ! gh run view --job "$id" --log -R "$R" > "$raw" 2>/dev/null || [ ! -s "$raw" ]; then
      rm -f "$tmp" "$raw"; return 1
    fi
    printf '\n## Full job log failure lines %s\n' "$id" >> "$tmp"
    LC_ALL=C sed 's/\x1b\[[0-9;]*m//g' "$raw" | grep -E '✖|AssertionError|not ok' >> "$tmp" || true
    echo '<!-- end job failure lines -->' >> "$tmp"
  done < <(sed -nE 's/^- (CANCELLED )?job ([0-9]+).*/\2/p; s/^## job ([0-9]+).*/\1/p' "$ev" | sort -u)
  # Replace the previous generated excerpt, so retries do not grow the evidence.
  raw2=$(mktemp "$S/.job-combined-$pr.XXXXXX") || { rm -f "$tmp" "$raw"; return 1; }
  awk '/^## Full job log failure lines [0-9]+$/{skip=1;next} /^<!-- end job failure lines -->$/{skip=0;next} !skip{print}' "$ev" > "$raw2"
  if ! cat "$tmp" >> "$raw2" || ! mv "$raw2" "$ev"; then
    rm -f "$tmp" "$raw" "$raw2"; return 1
  fi
  rm -f "$tmp" "$raw"
}
# END nochange_job_evidence
