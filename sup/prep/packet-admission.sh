rq_dir() {
  local tc d; tc=$(grep -m1 '^TASK_CODE:' "$1" 2>/dev/null | sed 's/^TASK_CODE: *//')
  for d in $(cat "$S"/dedicated-slot-* 2>/dev/null | tr -cd 'A-Za-z0-9._\n-'); do
    case "$tc" in "$d"*) mkdir -p "$S/dedicated-queue"; echo "$S/dedicated-queue"; return ;; esac
  done
  echo "$S/priority-queue"
}

packet_control() {
  if grep -q '^PILOT_RETRY:' "$1"; then python3 "$D/sup/packet_retry.py" effective "$S" "$1";
  else cat -- "$1"; fi
}
retry_envelope() {
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    local patch quoted_patch quoted_state
    patch=$(sed -n 's/^PREVIOUS-ATTEMPT-PATCH: *//p' "$1" | tail -1)
    if [ -n "$patch" ]; then
      case "$patch" in "$S"/wip-*.patch) ;; *) return 1;; esac
      printf -v quoted_patch '%q' "$patch"; printf -v quoted_state '%q' "$KW_S"
      $KW_SSH "t=\$(mktemp $quoted_state/.retry-patch.XXXXXX) && cat > \"\$t\" && mv -fT \"\$t\" $quoted_patch" < "$patch" || return 1
    fi
    python3 - "$1" "$2" <<'RETRY_REQUEST' |
import base64,json,sys
from pathlib import Path
print(json.dumps(dict(candidate=base64.b64encode(Path(sys.argv[1]).read_bytes()).decode(),baseline=base64.b64encode(Path(sys.argv[2]).read_bytes()).decode())))
RETRY_REQUEST
      $KW_SSH "python3 '${KW_S%/baloot-state}/sup/packet_retry.py' stream '$KW_S'" | python3 "$D/sup/packet_retry.py" receive "$S"
  else python3 "$D/sup/packet_retry.py" envelope "$S" "$1" "$2"; fi
}
queue_publish() { # Complete stdin becomes visible at one exact destination, atomically, without replacement.
  local dest=$1 tmp rc
  mkdir -p "${dest%/*}" || return 1
  tmp=$(mktemp "${dest%/*}/.packet.XXXXXX") || return 1
  if cat > "$tmp" && [ -s "$tmp" ]; then
    local baseline=${PRIO_SRC:-${PRIO_TAKEN:-${PRIO_FILE:-}}} sealed
    if [ -n "$baseline" ] && [ -s "$baseline" ]; then
      sealed=$(mktemp "${dest%/*}/.retry.XXXXXX") || return 1
      retry_envelope "$tmp" "$baseline" > "$sealed" || { rm -f "$tmp" "$sealed"; return 1; }
      mv "$sealed" "$tmp" || return 1
    fi
    ln "$tmp" "$dest"; rc=$?
  else rc=1; fi
  rm -f "$tmp"; return "$rc"
}
packet_branches() { # One explicit agreed base/work pair; Git validates ref syntax.
  python3 - "$1" <<'PYBRANCHES'
from pathlib import Path
import re, subprocess, sys
try:
    text = Path(sys.argv[1]).read_text()
    values = []
    codes = re.findall(r'^TASK_CODE: *([A-Za-z0-9][A-Za-z0-9._-]*) *$', text, re.M)
    # Existing owner default c6769881753, already delivered by the task prompt:
    # absent administrative fields mean main / codex/<task-code lowercase>.
    defaults = {'BASE_BRANCH':'main', 'WORK_BRANCH':'codex/'+codes[0].lower()} if len(codes)==1 else {}
    for field in ('BASE_BRANCH', 'WORK_BRANCH'):
        matches = re.findall(r'^'+field+r':([^\r\n]*)$', text, re.M)
        if not matches and field in defaults: matches = [defaults[field]]
        if len(matches) != 1: raise ValueError('one explicit '+field+' required')
        value = matches[0].strip()
        if (not value or value.startswith('-') or re.search(r'\s', value) or
                subprocess.run(['git','check-ref-format','refs/heads/'+value], capture_output=True).returncode):
            raise ValueError('invalid '+field)
        values.append(value)
    if values[0] == values[1]: raise ValueError('base and work branches must differ')
    print(*values)
except (OSError, ValueError) as error:
    sys.exit(str(error))
PYBRANCHES
}
packet_observation() { # packet, prior checksum, additive GATE-MERGED values
  local packet=$1 before=$2 gates=$3 tmp
  case "$packet" in "$S/priority-task.md"|"$S/priority-queue/"*|"$S/dedicated-queue/"*) ;; *) return 0 ;; esac
  (
    flock -w 30 6 || exit 1
    [ "$(sha256sum "$packet")" = "$before" ] || exit 1
    tmp=$(mktemp "${packet%/*}/.prerequisite.XXXXXX") || exit 1
    { head -1 "$packet"; printf 'GATE-MERGED: %s\n' "$gates"; tail -n +2 "$packet" | sed '/^GATE-MERGED:/d'; } > "$tmp" &&
      retry_envelope "$tmp" "$packet" > "$tmp.issued" && mv -fT "$tmp.issued" "$packet" || { rm -f "$tmp"; exit 1; }
  ) 6> "$D/.prep-packet.lock"
}
packet_admit() { # Every route checks the exact reserved bytes at the final handoff.
  PACKET_ADMISSION_GATES=""
  local pause_source=${PACKET_RESERVATION_SOURCE:-$1}
  if [ -z "${DED:-}" ] && [ -n "$(find "$S/pause-new-prs" -mmin -360 2>/dev/null)" ]; then
    case "${pause_source##*/}" in 00-*.md|01-*.md) ;; *) return 1 ;; esac
  fi
  python3 - "$D/sup" "$S" "$1" <<'CHECK_TERMINAL' || return 1
import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from task_terminal import problem
reason=problem(sys.argv[2],Path(sys.argv[3]).read_bytes())
if reason:sys.exit(reason)
CHECK_TERMINAL
  local packet=$1 family=${2:-} tc d g st titles a1 open_a1 claimed_a1 src f fpat
  local controls; controls=$(packet_control "$packet") || return 1
  tc=$(sed -n 's/^TASK_CODE: *//p' "$packet" | head -1)
  [ -n "$tc" ] || return 1
  local canonical_prs
  canonical_prs=$(gh pr list -R "$R" --state open --limit 200 --json title,body,headRefName) || return 1
  python3 - "$tc" "$canonical_prs" <<'TASK_IDENTITY' || return 1
import json,re,sys
rows=json.loads(sys.argv[2]);code=sys.argv[1]
if not isinstance(rows,list) or len(rows)>=200:raise ValueError('incomplete active task census')
if any('('+code+')' in row.get('title','') or re.search(r'^TASK_CODE: *'+re.escape(code)+r' *$',row.get('body',''),re.M) for row in rows):sys.exit(1)
TASK_IDENTITY
  if [ -n "$family" ]; then
    case "$tc" in "$family"*) ;; *) return 1 ;; esac
    titles=$(gh pr list -R "$R" --state open --limit 100 --json title --jq '.[].title') || return 1
    printf '%s\n' "$titles" | grep -qF "($family" && return 1
  else
    for d in $(cat "$S"/dedicated-slot-* 2>/dev/null | tr -cd 'A-Za-z0-9._\n-'); do
      case "$tc" in "$d"*) return 1 ;; esac
    done
  fi
  for g in $(printf '%s\n' "$controls" | sed -n 's/^GATE-MERGED: *//p'); do
    st=$(gh pr view "$g" -R "$R" --json state --jq .state) || return 1
    case "$st" in MERGED|CLOSED) ;; *) return 1 ;; esac
  done
  for g in $(printf '%s\n' "$controls" | sed -n 's/^GATE-TASK-MERGED: *//p'); do
    titles=$(gh pr list -R "$R" --state merged --search "$g in:title" --limit 20 --json title --jq '.[].title') || return 1
    printf '%s\n' "$titles" | grep -qF "($g)" || return 1
  done
  for a1 in $(printf '%s\n' "$controls" | sed -n 's/^GATE-A1-DONE: *//p'); do
    [[ "$a1" =~ ^A1-[0-9]+$ ]] || return 1
    GH_NOCACHE=1 gh api "repos/$R/contents/docs/architecture/A1_STATUS.md?ref=main" --jq .content | base64 --decode | grep -qE "^\| $a1 \| DONE \|" || return 1
  done
  if head -1 "$packet" | sed 's/^# *//' | grep -qE '^A1-[0-9]+'; then
    open_a1=$(gh pr list -R "$R" --state open --limit 200 --json title --jq '[.[] | select(.title | test("\\bA1-[0-9]+"))] | length') || return 1
    [[ "$open_a1" =~ ^[0-9]+$ ]] || return 1
    claimed_a1=$(grep -lE ': (# *)?A1-[0-9]+' "$S"/claims/* 2>/dev/null | grep -v "/slot$SLOT\$" | wc -l)
    [ $((open_a1 + claimed_a1)) -lt "$A1_CAP" ] || return 1
  fi
  src=$(basename "$packet" | sed -n 's/.*followup-pr\([0-9][0-9]*\)-.*/\1/p')
  [ -n "$src" ] || src=$(head -3 "$packet" | grep -oE 'FOLLOWUP from cloud review of PR #[0-9]+|FOLLOWUP-[0-9]+' | grep -oE '[0-9]+' | head -1)
  if [ -n "$src" ]; then
    fpat="FOLLOWUP from cloud review of PR #$src\b|FOLLOWUP-$src\b|findings from PR #$src\b"
    for f in "$S"/priority-task.inflight-slot* "$S"/claims/*; do
      [ -f "$f" ] || continue
      [ "$f" -ef "$packet" ] && continue
      [ "$(basename "$f")" = "slot$SLOT" ] && continue
      grep -qE "$fpat" "$f" && return 1
    done
    titles=$(gh pr list -R "$R" --state open --limit 200 --json title --jq '.[].title') || return 1
    printf '%s\n' "$titles" | grep -q "FOLLOWUP-$src" && return 1
  fi
  A1_CAP="${A1_CAP:-4}" SLOT="$SLOT" python3 "$D/sup/queue_readiness.py" "$packet" "$S" --family "$family" --source-name "${pause_source##*/}" > /dev/null
  local readiness_rc=$?
  # queue-gate's legacy writer runs on a private observation copy. It cannot
  # mutate the admitted packet; only a validated additive wait gate is returned.
  local observation rc observed_before
  observed_before=$(sha256sum "$packet") || return 1
  observation=$(mktemp "$S/.admission-observation.XXXXXX") || return 1
  cp "$packet" "$observation" || { rm -f "$observation"; return 1; }
  PILOT_QUEUE_OBSERVATION=1 bash "$D/sup/queue-gate.sh" "$observation" > /dev/null; rc=$?
  PACKET_ADMISSION_GATES=$(python3 - "$packet" "$observation" <<'PYOBSERVATION'
from pathlib import Path
import re, sys
def parts(name):
    lines = Path(name).read_bytes().splitlines(keepends=True)
    gates = [line for line in lines if line.startswith(b'GATE-MERGED:')]
    if len(gates) > 1 or any(not re.fullmatch(rb'GATE-MERGED: *(?:[1-9][0-9]* *)+\n?', line) for line in gates):
        raise ValueError('invalid prerequisite observation')
    return b''.join(line for line in lines if not line.startswith(b'GATE-MERGED:')), set(gates[0][12:].split()) if gates else set()
try:
    before, old = parts(sys.argv[1]); after, new = parts(sys.argv[2])
    if before != after or not old <= new: raise ValueError('admission changed task bytes or removed prerequisites')
    if new != old: print(' '.join(n.decode() for n in sorted(new, key=int)))
except (OSError, ValueError) as error:
    sys.exit(str(error))
PYOBSERVATION
  ) || { rm -f "$observation"; return 1; }
  rm -f "$observation"
  if [ -n "$PACKET_ADMISSION_GATES" ] && [ -z "${PACKET_RESERVATION_SOURCE:-}" ]; then
    packet_observation "$packet" "$observed_before" "$PACKET_ADMISSION_GATES" || return 1
  fi
  [ "$readiness_rc" = 0 ] || return 1
  return "$rc"

}
