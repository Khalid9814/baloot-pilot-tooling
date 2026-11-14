# Standing guidance remains binding across rounds; deliver the complete oldest-first set to both writer and reviewer.
standing_guidance() {
  local pr="$1" dest="$2" f tmp
  tmp=$(mktemp) || return 1
  for f in $(ls -tr "$S"/guidance-used-"$pr"-*.md "$S/guidance-$pr.md" 2>/dev/null); do
    [ -s "$f" ] || continue
    printf '\n===== SUPERVISOR GUIDANCE (%s) =====\n' "$(basename "$f")" >> "$tmp"
    cat "$f" >> "$tmp"
  done
  if [ ! -s "$tmp" ]; then rm -f "$tmp"; return 1; fi
  { echo "STANDING SUPERVISOR GUIDANCE FOR THIS PR (every round, oldest first; a LATER entry overrides an EARLIER one; these rulings stay in force on every fix round until the PR merges, even when the review findings seem to ask for something else - if a finding conflicts with a ruling, follow the ruling and answer the finding with the ruling's reason)."; cat "$tmp"; } > "$dest"
  rm -f "$tmp"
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
