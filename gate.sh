# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/sup/landed_entry.py" "$0" "$@" ;;
esac
# Shared by the light gate, pre-launch baseline and author self-check. No second test mapper.
gate_pinned_tests() { # base; include staged/unstaged new paths for the author self-check
  local base=$1 path name changed untracked matches rc selected=''
  changed=$(git diff --name-only "$base") || return 2
  untracked=$(git ls-files --others --exclude-standard) || return 2
  changed=$(printf '%s\n%s\n' "$changed" "$untracked" | sort -u) || return 2
  while IFS= read -r path; do
    case "$path" in .github/workflows/*.yml|.github/workflows/*.yaml|scripts/*.mjs|scripts/*.sh)
      name=${path##*/}; rc=0
      matches=$(git grep -l -F "$name" -- 'scripts/*.test.mjs' 'scripts/**/*.test.mjs' 'apps/api/src/**/*.ci.spec.ts') || rc=$?
      [ "$rc" -le 1 ] || return 2
      selected+=$'\n'"$matches" ;;
    esac
    case "$path" in scripts/*.test.mjs|*.ci.spec.ts) selected+=$'\n'"$path" ;; esac
  done <<< "$changed"
  printf '%s\n' "$selected" | sort -u | while IFS= read -r path; do [ ! -f "$path" ] || printf '%s\n' "$path"; done
}

gate_base_run() { # base, output, argv...; clean checkout INSIDE this run, never the live checkout
  local base=$1 output=$2 root repo=$PWD rc path
  shift 2
  root=$(mktemp -d "$W/baseline-XXXXXX") || return 2
  if ! git worktree add -q --detach "$root/checkout" "$base" 2> "$root/setup.log"; then
    cat "$root/setup.log" > "$output"; rm -rf "$root"; return 2
  fi
  # Every comparison owns dependencies resolved from this checkout's lockfiles.
  # The command supplies its setup; sharing HEAD's tree would falsify the base.
  (cd "$root/checkout" && "$@") > "$output" 2>&1; rc=$?
  git worktree remove --force "$root/checkout" 2>/dev/null
  rm -rf "$root"
  return "$rc"
}

gate_tap_same_failures() { # a timeout/loader error without named TAP assertions proves nothing
  python3 - "$1" "$2" <<'TAP'
import json, re, sys
from collections import Counter
from pathlib import Path
import yaml

def failures(path):
    lines = Path(path).read_text(errors='replace').splitlines()
    if not lines or lines[0] != 'TAP version 13':
        return None
    parents, failed, results = {}, [], 0
    i = 1
    while i < len(lines):
        line = lines[i]
        sub = re.fullmatch(r'( *)# Subtest: (.+)', line)
        if sub:
            depth = len(sub[1])
            parents = {k:v for k,v in parents.items() if k < depth}
            parents[depth] = sub[2]
        result = re.fullmatch(r'( *)(not ok|ok) (\d+) - (.+)', line)
        if result:
            results += 1
            depth = len(result[1])
            if result[2] == 'not ok':
                if i+1 >= len(lines) or lines[i+1].strip() != '---':
                    return None
                j = i+2
                while j < len(lines) and lines[j].strip() != '...':
                    j += 1
                if j == len(lines):
                    return None
                diagnostic = yaml.safe_load('\n'.join(lines[i+2:j]))
                if not isinstance(diagnostic, dict) or diagnostic.get('failureType') not in ('testCodeFailure', 'subtestsFailed'):
                    return None
                if diagnostic.get('code') in ('ERR_MODULE_NOT_FOUND', 'MODULE_NOT_FOUND'):
                    return None
                # Timing, checkout path and runtime stack are execution details, not assertion identity.
                diagnostic = {k:v for k,v in diagnostic.items() if k not in ('duration_ms', 'location', 'stack')}
                name = [v for k,v in sorted(parents.items()) if k < depth] + [result[4]]
                failed.append((name, diagnostic))
                i = j
        elif re.search(r'^(?:Error|SyntaxError|ReferenceError|TypeError):|Bail out!|^\s*not ok ', line):
            return None
        i += 1
    text = '\n'.join(lines)
    def summary(key):
        values = re.findall(r'^# '+key+r' (\d+)$', text, re.M)
        return int(values[0]) if len(values) == 1 else None
    if (not failed or summary('fail') != sum(d.get('type') != 'suite' for _,d in failed)
            or summary('tests') is None or summary('suites') is None
            or summary('tests') + summary('suites') != results
            or summary('cancelled') != 0 or not re.search(r'^1\.\.\d+$', text, re.M)):
        return None
    # Aggregating parents report a changing count of failed children. Their
    # completeness is checked above; compare the fully qualified assertions.
    assertions=[]
    for name, diagnostic in failed:
        if diagnostic.get('failureType')=='subtestsFailed':
            if not any(len(child)>len(name) and child[:len(name)]==name for child,_ in failed):return None
        else:assertions.append(json.dumps([name,diagnostic],sort_keys=True))
    return Counter(assertions) or None
try:
    a, b = map(failures, sys.argv[1:])
except (OSError, ValueError, yaml.YAMLError):
    a = b = None
sys.exit(0 if a and b and a <= b else 1)
TAP
}

gate_pinned_on_base() { # base, file, head TAP; reused verbatim by pre-launch
  local rc
  # Reobserve a failed HEAD under the same setup contract used for the base.
  # The first failure alone may have run with stale or differently built deps.
  gate_node_record "$W/pin-node-head.tap" "$2" > "$W/pin-node-head.tap" 2>&1; rc=$?
  [ "$rc" = 1 ] || return 1
  gate_tap_same_failures "$3" "$W/pin-node-head.tap" || return 1
  gate_base_run "$1" "$W/pin-base.tap" gate_node_record "$W/pin-base.tap" "$2"; rc=$?
  [ "$rc" = 1 ] || return 1
  gate_tap_same_failures "$W/pin-node-head.tap" "$W/pin-base.tap"
}

gate_node_record() { # TAP path (setup log sibling), test file
  local tap=$1 spec=$2 project script
  bash "$D/nm-cache.sh" "$PWD" root > "$tap.setup" 2>&1 || return 2
  if [ -f apps/api/package.json ]; then
    bash "$D/nm-cache.sh" "$PWD/apps/api" api >> "$tap.setup" 2>&1 || return 2
  fi
  for project in "$PWD" "$PWD/apps/api"; do
    [ -f "$project/package.json" ] || continue
    if (cd "$project" && node -e 'process.exit((require("./package.json").scripts||{})["db:generate"]?0:1)'); then
      (cd "$project" && rm -rf node_modules/.prisma && DATABASE_URL="${DATABASE_URL:-postgresql://gate:gate@127.0.0.1:5432/generate_only}" npm run -s db:generate && chmod -R u+w node_modules/.prisma) >> "$tap.setup" 2>&1 || return 2
    fi
  done
  for script in generate:game-protocol build:rule-engine build:game-protocol; do
    if node -e 'process.exit((require("./package.json").scripts||{})[process.argv[1]]?0:1)' "$script"; then
      npm run -s "$script" >> "$tap.setup" 2>&1 || return 2
    fi
  done
  timeout 300 node --test --test-reporter=tap "$spec"
}

gate_known_main_run() { # output; keep the gate's discovery/commands authoritative
  local output=$1
  shift
  # Own installs, as required by gate.py (which rejects shared node_modules symlinks).
  bash "$D/nm-cache.sh" "$PWD" root > "$output.setup" 2>&1 || return 2
  [ ! -f apps/api/package.json ] || bash "$D/nm-cache.sh" "$PWD/apps/api" api >> "$output.setup" 2>&1 || return 2
  BALOOT_GATE_BASELINE_OUT="$W/nochange-baseline.json" BALOOT_GATE_NO_CACHE=1 \
    python3 /home/khalid/work/codex-tasks/devtools/gate_slot_run.py -- timeout 2400 \
    python3 "$D/sup/nochange_main_gate.py" "$W/nochange-changed.json" > "$output" 2>&1
}

# Markers are derived caches. Admission rechecks the current owner decision and exclusions.
gate_light_authorized() { # PR number or empty (pre-PR task)
  local cp=${1:-} code= title= author= meta c
  GATE_LIGHT_AUTHOR=
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    bash "${D:-/home/khalid/work/baloot-autopilot3}/sup/decision-sync.sh" || return 1
  fi
  local state=${S:-/home/khalid/work/baloot-autopilot3/baloot-state}
  if [ -f "${W:-/nonexistent}/task.md" ]; then
    code=$(sed -n 's/^TASK_CODE:[[:space:]]*//p' "$W/task.md" | head -1)
    [[ "$code" =~ ^[A-Za-z0-9._-]+$ ]] || return 1
  fi
  if [[ "$cp" =~ ^[0-9]+$ ]]; then
    meta=$(gh pr view "$cp" -R "${R:-Khalid9814/baloot-platform}" --json author,title --jq '[.author.login,.title]|@tsv') || return 1
    [[ "$meta" == *$'\t'* ]] || return 1
    author=${meta%%$'\t'*}; title=${meta#*$'\t'}
    GATE_LIGHT_AUTHOR=$author
  else
    [ -n "$code" ] || return 1
  fi
  python3 - "${D:-/home/khalid/work/baloot-autopilot3}/sup" "$author" "$state/no-light-gate-codes" "$code" "$title" <<'OWNER'
import os, sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from plan_owner import Owner
from light_gate_policy import load_exclusions, authorized
ledger=Path(os.environ.get('BALOOT_OWNER_LEDGER',os.environ.get('LEDGER','/home/khalid/work/codex-tasks/claude-ledger.md')))
chain=Path(os.environ.get('OWNER_CHAIN','/home/khalid/work/codex-tasks/owner-answers.chain.tsv'))
try:
    codes=load_exclusions(sys.argv[3])
    owner=Owner(dict(slices=[]),ledger.read_text,chain.read_text)
    sys.exit(0 if authorized(owner,sys.argv[2],sys.argv[4],sys.argv[5],codes) else 1)
except (OSError,ValueError,KeyError,TypeError) as error:
    print('light gate authority unresolved: '+str(error),file=sys.stderr)
    sys.exit(1)
OWNER
}

gate_fast_checks() { # base, log; no heavy exception waives these protections
  local base=$1 output=$2 rc=0 check step_rc head tree tools
  tools=${CODEX_TASKS_DEVTOOLS:-${PILOT_TEST_TOOLS_ROOT:-/home/khalid/work/codex-tasks}/devtools}
  head=$(git rev-parse HEAD) || return 1
  tree=$(git rev-parse HEAD^{tree}) || return 1
  : > "$W/gate-commands.jsonl"
  : > "$W/gate.log.commands.jsonl"
  rm -f "$W/gate.log.commands.seal.json"
  rm -f "$W/gate-run.json"
  fast_step() {
    local command=$1; shift
    echo "### $command" >> "$output"
    "$@" >> "$output" 2>&1; step_rc=$?
    if [ "$step_rc" != 0 ]; then echo "### FAILED: $command" >> "$output"; rc=1; fi
    python3 "$tools/gate_run_manifest.py" step "$W/gate-commands.jsonl" "$command" "$step_rc" "$output" || rc=1
  }
  for check in removed-tests removed-refs pr-size; do
    fast_step "$check" python3 -B "$D/$check.py" "$base"
  done
  if [ "${GATE_LIGHT_AUTHOR:-}" = app/dependabot ]; then
    fast_step 'commit-trailers: owner Dependabot identity waiver (lesson 231)' true
  else
    fast_step commit-trailers python3 "$tools/gate.py" commit-trailers "$PWD"
  fi
  fast_step 'git diff --check base HEAD' git diff --check "$base" HEAD
  fast_step 'git diff --check' git diff --check
  fast_step 'git diff --cached --check' git diff --cached --check
  if [ "$rc" = 0 ]; then
    python3 "$tools/gate_run_manifest.py" seal "$W/no-heavy-execution.json" "$W/gate-commands.jsonl" "$output" "$W/gate-run.json" "$head" "$(git rev-parse "$base")" "$tree" light || rc=1
  fi
  return "$rc"
}

gate_api_specs() { (cd apps/api && timeout 900 npm exec -- vitest run --maxWorkers="${VITEST_MAX_WORKERS:-4}" "$@"); }

gate_api_baseline_record() { # output JSON, spec; independent dependencies on the exact base
  bash "$D/nm-cache.sh" "$PWD" root > "$1.setup" 2>&1 || return 2
  bash "$D/nm-cache.sh" "$PWD/apps/api" api >> "$1.setup" 2>&1 || return 2
  printf '%s\n' "$PWD" > "$1.root"
  gate_api_specs --reporter=json --reporter=default --outputFile.json="$1" "${@:2}"
}

gate_vitest_same_failures() { # head/base JSON, head/base checkout roots, relative API spec
  python3 - "$@" <<'VITEST'
import json, sys
from collections import Counter
from pathlib import Path

def failures(path,root,spec):
    value=json.loads(Path(path).read_text())
    counts=('numTotalTests','numPassedTests','numFailedTests','numPendingTests','numTodoTests')
    suites=('numTotalTestSuites','numPassedTestSuites','numFailedTestSuites','numPendingTestSuites')
    if (not isinstance(value,dict) or any(type(value.get(k)) is not int or value[k]<0 for k in counts+suites) or
        type(value.get('success')) is not bool or value.get('unhandledErrors') or
        value.get('numRuntimeErrorTestSuites',0)!=0 or value['numPendingTests'] or value['numTodoTests'] or
        value['numPendingTestSuites'] or not value['numTotalTestSuites'] or
        value['numTotalTestSuites']!=sum(value[k] for k in suites[1:])):return None
    rows=value.get('testResults')
    if not isinstance(rows,list) or not rows:return None
    failed=Counter();passed=total=0
    expected=Path(root)/'apps/api'/spec
    for row in rows:
        if not isinstance(row,dict) or row.get('name')!=str(expected) or row.get('message','')!='':return None
        assertions=row.get('assertionResults')
        if not isinstance(assertions,list) or not assertions or row.get('status') not in ('passed','failed'):return None
        file_failed=False
        for a in assertions:
            if not isinstance(a,dict) or not isinstance(a.get('fullName'),str) or not a['fullName']:return None
            total+=1
            if a.get('status')=='passed':passed+=1
            elif a.get('status')=='failed':
                messages=a.get('failureMessages')
                if not isinstance(messages,list) or not messages or not all(isinstance(m,str) and m for m in messages):return None
                # Normalize only the checkout prefix; preserve assertion/stack details.
                messages=[m.replace(root+'/', '<checkout>/') for m in messages]
                failed[json.dumps([spec,a['fullName'],messages],sort_keys=True)]+=1;file_failed=True
            else:return None
        if (row['status']=='failed')!=file_failed:return None
    if total!=value['numTotalTests'] or passed!=value['numPassedTests'] or sum(failed.values())!=value['numFailedTests']:return None
    if value['success'] != (not failed):return None
    return failed
try:
    head,base,head_root,base_root,spec=sys.argv[1:]
    a=failures(head,head_root,spec);b=failures(base,base_root,spec)
except (OSError,ValueError,TypeError,KeyError):a=b=None
sys.exit(0 if a is not None and b is not None and a<=b else 1)
VITEST
}

gate_api_pinned() { # base, relative spec; only identical reproduced assertions are pre-existing
  local base=$1 spec=$2 head="$W/pin-api-head.json" baseline="$W/pin-api-base.json" result
  rm -f "$head" "$baseline" "$baseline.root"
  gate_api_specs --reporter=json --reporter=default --outputFile.json="$head" "$spec" > "$head.log" 2>&1; result=$?
  cat "$head.log" >> "$W/gate.log"
  grep -qiE 'Unhandled (Errors|Rejections?)|Uncaught Exception|Failed Suites' "$head.log" && return 1
  if [ "$result" = 0 ]; then gate_vitest_same_failures "$head" "$head" "$PWD" "$PWD" "$spec"; return $?; fi
  cat "$head" >> "$W/gate.log" 2>/dev/null
  [ "$result" = 1 ] || return 1
  gate_base_run "$base" "$W/pin-api-base.log" gate_api_baseline_record "$baseline" "$spec"; result=$?
  [ "$result" = 1 ] && [ -s "$baseline.root" ] && [ -f "$W/pin-api-base.log" ] || return 1
  grep -qiE 'Unhandled (Errors|Rejections?)|Uncaught Exception|Failed Suites' "$W/pin-api-base.log" && return 1
  gate_vitest_same_failures "$head" "$baseline" "$PWD" "$(cat "$baseline.root")" "$spec" || return 1
  echo "#   PRE-EXISTING on base ${base:0:8}: apps/api/$spec (identical assertions)" >> "$W/gate.log"
}

# Sourced by prep.sh. Local CI gate: the GitHub CI commands that need no database, run on the committed
# HEAD before pushing, so a broken commit costs minutes here instead of a full CI cycle.
# Supervisor 2026-11-08 (lesson 42, slot 2 ran 153 min on #1647): agents ran the FULL gate.py themselves and the pilot then ran the
# same gate right after the commit, so every round took a heavy-check slot twice and agents queued for slots for 20-40 min.
# The pilot gate (and its Codex fix pass) stays the authority; agents run only what proves THEIR change.
GATE_PROMPT='SPEED RULE (lesson 113, Aqar addendum 17): run each whole-project check (lint, typecheck, typecheck:specs, build, a full test suite) AT MOST ONCE, after your last edit; never re-run one only to confirm it still passes. While fixing a specific error, run only the affected file(s) or the single failing test. The autopilot re-runs the complete local gate after your commit, so quality is unchanged. EDGE-CASE SELF-REVIEW (lesson 89): before committing, list for each changed function the empty, null, duplicate, stale-stateVersion, wrong-player, hidden-card and timeout inputs, and confirm a test covers each one that applies; add the missing tests. Before you commit, prove your change with FOCUSED checks only: re-run each command that failed in the evidence, the node/vitest tests of the files you changed (through bash /home/khalid/work/baloot-autopilot3/heavy.sh <cmd> when they need a database or a heavy suite), npm run lint when you changed lint-covered files, and git diff --check origin/main. Do NOT run the full gate.py yourself: the autopilot runs the complete Baloot local gate (python3 /home/khalid/work/codex-tasks/devtools/gate.py "$PWD" --base origin/main) right after your commit and gives you its failures if any. Fix the root cause of every failure; never skip/disable tests or weaken checks. Follow /home/khalid/work/baloot-autopilot3/rules/standing-lessons.md, rules/before-push.md and rules/reuse-before-invent.md (use the pilot-established frozen .autopilot admission artifact and repeat its LIBRARY_ADMISSION entries in the PR body).'
# Owner 2026-11-04 07:05Z («نعم»): library-first rule for every writer task and fix.

# Supervisor 2026-10-30 (root fix, ESCALATE-1745 after 6 rounds): a failing command's output is written BEFORE its
# "### FAILED" marker, but the extract used grep -A40 (lines AFTER the marker), so Codex never saw why a check failed.
# Print each failed section: its command header, the last 60 output lines, then the marker.
gate_failures() { # $1 = gate.log
  awk '/^### /&&!/^### (FAILED|took|TIMEOUT)/{n=0; delete buf; hdr=$0; next}
       /^### FAILED/{print hdr; s=(n>60?n-60:0); for(i=s;i<n;i++) print buf[i]; print; print ""; next}
       /^### (took|TIMEOUT)/{next} {buf[n++]=$0}' "$1"
}

local_gate() { # 0 = every check passed; output in $W/gate.log
  local rc=0 base gate_head gate_tree gate_tools gate_base
  gate_tools=${CODEX_TASKS_DEVTOOLS:-${PILOT_TEST_TOOLS_ROOT:-/home/khalid/work/codex-tasks}/devtools}
  gate_head=$(git rev-parse HEAD) || return 1
  gate_tree=$(git rev-parse HEAD^{tree}) || return 1
  gate_base=$(git rev-parse origin/main) || return 1
  base=$(git merge-base origin/main HEAD) || return 1
  export BALOOT_GATE_MANIFEST="$W/gate-execution.json"
  rm -f "$BALOOT_GATE_MANIFEST" "$W/gate-run.json"
  : > "$W/gate-commands.jsonl"
  printf 'GATE IDENTITY head=%s base=%s tree=%s mode=heavy\n' "$gate_head" "$gate_base" "$gate_tree" > "$W/gate.log"
  gate_run() {
    local census_offset; census_offset=$(wc -c < "$W/gate.log")
    local t0=$SECONDS command=$1 identity=${2:-$1}
    export VITEST_MAX_WORKERS=$(bash -c '. "$1" 2>/dev/null; echo "${VITEST_WORKERS:-4}"' _ "$S/load-level" 2>/dev/null || echo 4)  # shared load governor (supervisor 2026-10-30)
    echo "### $identity" >> "$W/gate.log"
    [ "$identity" = "$command" ] || echo "COMMAND: $command" >> "$W/gate.log"
    # Lesson 41 (#1647): the gate.py slot is taken BEFORE the 2400 s timer (gate_slot_run.py); waiting for a slot held by an
    # agent's own gate.py run no longer turns into a fake INFRA timeout. A real timeout (exit 124) is marked explicitly.
    local _rc
    # Lesson 60 (ESCALATE-1672: sknana got this gate.sh via ap3-sync but not the new devtools file, so every gate "failed" in 0 s
    # and the PR was counted and escalated): use gate_slot_run.py only when it exists on this host; otherwise the old direct run.
    if [[ "$1" == *"/devtools/gate.py"* ]] && [ -f /home/khalid/work/codex-tasks/devtools/gate_slot_run.py ]; then
      /usr/bin/python3 /home/khalid/work/codex-tasks/devtools/gate_slot_run.py -- timeout 2400 bash -c "$1" >> "$W/gate.log" 2>&1; _rc=$?
    else
      timeout 2400 bash -c "$1" >> "$W/gate.log" 2>&1; _rc=$?
    fi
    python3 "$gate_tools/gate_run_manifest.py" step "$W/gate-commands.jsonl" "$identity" "$_rc" "$W/gate.log" || rc=1
    [ "$_rc" = 124 ] && echo "### TIMEOUT" >> "$W/gate.log"
    if [ "$_rc" != 0 ]; then echo "### FAILED: $identity" >> "$W/gate.log"; rc=1; fi

    echo "### took $((SECONDS - t0))s" >> "$W/gate.log"
    python3 - "$W/gate.log" "$census_offset" "$identity" "$_rc" <<'COMMAND_RESULT'
import hashlib,json,sys
from pathlib import Path
log=Path(sys.argv[1]);raw=log.read_bytes()[int(sys.argv[2]):];out=log.with_name(log.name+'.command-'+str(int(sys.argv[2]))+'.log');out.write_bytes(raw)
rows=Path(str(log)+'.commands.jsonl')
with rows.open('a') as stream:stream.write(json.dumps(dict(command=sys.argv[3],exit_code=int(sys.argv[4]),output_path=str(out),output_sha256=hashlib.sha256(raw).hexdigest()))+'\n')
Path(str(log)+'.commands.seal.json').write_text(json.dumps(dict(log_sha256=hashlib.sha256(log.read_bytes()).hexdigest(),census_sha256=hashlib.sha256(rows.read_bytes()).hexdigest())))
COMMAND_RESULT
  }
  # Baloot port: delegate the complete local gate and overlap policy to codex-tasks tools.
  local changed_paths=() task=${BALOOT_TASK:-autopilot-pr-${pr:-${fixpr:-${adopt:-new}}}} self_pr="" _tc
  # Supervisor 2026-11-08 (root fix, B029-1A2-FIX failed overlapcheck as "autopilot-pr-new", so its registered #1527 overlap
  # stack never applied): a new-PR run uses the TASK_CODE its packet declares ($W/task.md) as the overlap self-task.
  if [ -z "${BALOOT_TASK:-}" ] && [ -z "${pr:-${fixpr:-${adopt:-}}}" ] && [ -f "${W:-/nonexistent}/task.md" ]; then
    _tc=$(grep -m1 -oE '^TASK_CODE: *[A-Za-z0-9._-]+' "$W/task.md" | sed 's/^TASK_CODE: *//')
    [ -n "$_tc" ] && task=$_tc
  fi
  _p=${pr:-${fixpr:-${adopt:-}}}; [ -n "$_p" ] && self_pr="--self-pr $_p"
  mapfile -t changed_paths < <(git diff --name-only "$base" HEAD)
  if printf '%s\n' "${changed_paths[@]}" | grep -q '^admin-web/'; then
    gate_run "bash /home/khalid/work/baloot-autopilot3/nm-cache.sh \"$PWD/admin-web\" admin-web > /dev/null"
  fi
  # Ported from Aqar gate (supervisor 2026-11-07): fast test-protection checks first (removed test titles incl. Flutter, removed references,
  # PR size soft limit); justifications are read from the PR body. proven-kept.py is Aqar-only (no state-machine bindings file in Baloot). diff-hygiene (blank lines) is not ported: no Baloot CI rule backs it.
  # Lesson 84 (Aqar transfer item 3): after merging main, package-lock.json may differ from the lock node_modules was installed for;
  # checks/generators on the old tree pass locally and fail on CI. Re-sync (cache hit ~5 s) whenever the stamped key differs.
  local _lsd _lsn _lsk
  for _lsd in "$PWD:root" "$PWD/apps/api:api"; do
    _lsn=${_lsd##*:}; _lsd=${_lsd%:*}; [ -f "$_lsd/package-lock.json" ] || continue
    _lsk=$(printf '%s %s' "$(node -v)" "$(sha256sum "$_lsd/package-lock.json" | cut -d' ' -f1)" | sha256sum | cut -c1-20)
    [ "$(cat "$_lsd/node_modules/.baloot-lock-key" 2>/dev/null)" = "$_lsk" ] || gate_run "bash /home/khalid/work/baloot-autopilot3/nm-cache.sh \"$_lsd\" $_lsn > /dev/null"
  done
  gate_run "python3 -B /home/khalid/work/baloot-autopilot3/removed-tests.py $base"
  gate_run "python3 -B /home/khalid/work/baloot-autopilot3/removed-refs.py $base"
  gate_run "python3 -B /home/khalid/work/baloot-autopilot3/pr-size.py $base" pr-size
  # Lesson 97 (#1665 self-triage: rul001-give-three.test.mjs ERR_MODULE_NOT_FOUND packages/rule-engine/dist/index.js): the workspace
  # packages are built before their tests in CI (build:rule-engine / build:game-protocol); the local gate must do the same, or every
  # affected-test bundle that imports a built package fails as a fake PR defect.
  for _bs in build:rule-engine build:game-protocol; do
    node -e 'process.exit((require("./package.json").scripts||{})[process.argv[1]]?0:1)' "$_bs" 2>/dev/null && gate_run "npm run -s $_bs"
  done
  # Lesson (PR #1710 no-change round 3, 2026-11-10: affected API tests failed "Cannot find module '.prisma/client/default'"): CI runs
  # `npm run db:generate` in each project before its tests; the Prisma client is derived from the schema (not the lockfile), and the
  # apps/api cache/npm-ci path never generates it. Generate it in every project that defines db:generate, every gate run, like CI.
  # A stale node_modules/.prisma is removed first: files copied from the read-only shared cache make a second generate fail with EACCES.
  # prisma.config.ts requires DATABASE_URL to be set even for generate (no connection is made); keep a real one, else a placeholder.
  for _gd in "$PWD" "$PWD/apps/api"; do
    [ -f "$_gd/package.json" ] && (cd "$_gd" && node -e 'process.exit((require("./package.json").scripts||{})["db:generate"]?0:1)') 2>/dev/null \
      && gate_run "(cd \"$_gd\" && rm -rf node_modules/.prisma && DATABASE_URL=\"\${DATABASE_URL:-postgresql://gate:gate@127.0.0.1:5432/generate_only}\" npm run -s db:generate > /dev/null && chmod -R u+w node_modules/.prisma)"
    # Lesson 206: the generated client is copied from read-only cache files, so it was read-only and gate.py's OWN later
    # 'Prisma client generation prerequisite' step failed with EACCES (#1710 rounds 4-5: 27 API spec files failed to load).
  done
  gate_run "/usr/bin/python3 /home/khalid/work/codex-tasks/devtools/gate.py \"$PWD\" --base origin/main"
  if [ "${#changed_paths[@]}" -gt 0 ]; then
    # Baloot reason: quote each generated path independently before the gate's bash -c wrapper.
    # Supervisor 2026-11-08 (root fix, no-change rounds): in a fix round only paths NEW relative to the PR's published head need a clear
    # overlap check; paths the PR already changes are its own scope (merge order handles shared paths).
    local _np=("${changed_paths[@]}") _rb
    if [ -n "$_p" ]; then
      _rb=$(git rev-parse --abbrev-ref HEAD 2>/dev/null)
      if git rev-parse -q --verify "origin/$_rb" > /dev/null; then
        mapfile -t _np < <(comm -23 <(printf '%s\n' "${changed_paths[@]}" | sort -u) <(git diff --name-only "$base" "origin/$_rb" 2>/dev/null | sort -u))
      fi
    fi
    if [ "${#_np[@]}" -gt 0 ]; then
      local path_args; printf -v path_args '%q ' "${_np[@]}"
      gate_run "/usr/bin/python3 /home/khalid/work/codex-tasks/devtools/overlapcheck.py --self-task \"$task\" $self_pr $path_args"
    fi
  fi
  # Leave the checkout exactly at HEAD (ignored files such as node_modules stay).
  git reset -q --hard HEAD; git clean -qfd -e .autopilot
  find . -name __pycache__ -type d -not -path './node_modules/*' -prune -exec rm -rf {} +
  if [ "$rc" = 0 ]; then
    python3 "$gate_tools/gate_run_manifest.py" seal "$BALOOT_GATE_MANIFEST" "$W/gate-commands.jsonl" "$W/gate.log" "$W/gate-run.json" "$gate_head" "$gate_base" "$gate_tree" heavy || rc=1
  fi
  return $rc
}

# Lesson 234 (plan v47/v48 heavy_gate_record): every passed local gate is recorded as
# <utc> <head sha> <branch> <sha256 of gate.log> <mode heavy|light> in baloot-state/heavy-gate-pass.tsv (EXT completion evidence).
record_gate_pass() {
  python3 "$D/sup/record-gate-pass.py" --state "$S" --head "$(git rev-parse HEAD)" \
    --branch "$(git rev-parse --abbrev-ref HEAD)" --log "$W/gate.log" --manifest "$W/gate-run.json" --mode "${LAST_GATE_MODE:-heavy}" || return 1
  LAST_GATE_MODE=
}

gate_and_fix() { # after the commit, before the push: 0 = gate passes, possibly after one Codex fix round
  # Supervisor 2026-10-29 (root fix): Codex repeatedly forgot to regenerate the package manifest / README counts / code map
  # after its last edit (#1729, #1733 x2), failing the gate on generated files alone. Regenerate them mechanically first.
  if declare -F regen_generated > /dev/null && regen_generated; then
    git diff --cached --quiet || git commit -q -m "chore: regenerate generated artifacts (autopilot)"
  fi
  local_gate && { log "local CI gate passed"; record_gate_pass || return 1; return 0; }
  log "local CI gate failed ($(grep -c '^### FAILED' "$W/gate.log") checks); Codex fixing"
  gate_failures "$W/gate.log" | tail -400 > .autopilot/local-gate.log
  printf '%s\n' \
    "The local CI gate failed on your commit. These are the same commands as the GitHub CI jobs that need no database." \
    "Output: .autopilot/local-gate.log (each failing command is marked \"### FAILED: <command>\")." \
    "Read AGENTS.md and run its Git checks. Fix the ROOT cause of every failure properly: never skip or disable tests," \
    "never weaken checks, lint rules, types or assertions. Re-run each failing command to prove it passes, then commit." \
    "Use the frozen .autopilot admission file supplied by the pilot. The pilot runs append-only phase A and archives it before this repair; repeat LIBRARY_ADMISSION and the repair note in the PR body." \
    "After all edits: git add -A; if you changed packages/game-protocol/src run npm run generate:game-protocol; git add -A; re-run python3 /home/khalid/work/codex-tasks/devtools/gate.py \"\$PWD\" --base origin/main LAST." \
    "Do not push." > "$W/gate-fix.md"
  codex_run "$W/repo" "$W/gate-fix.md" "$W/gate-fix.out"
  if [ -n "$(git diff --name-only --diff-filter=U)" ] || [ -e "$(git rev-parse --git-dir)/MERGE_HEAD" ]; then git merge --abort 2>/dev/null; fi
  git add -A; git diff --cached --quiet || git commit -q -m "fix: local CI gate findings (autopilot)" || git reset -q --hard HEAD
  local_gate && { log "local CI gate passed after fix"; record_gate_pass || return 1; return 0; }
  return 1
}

gate_failed() { # pr: pushed but the local gate still fails -> back to needs-fix with the gate output as evidence
  local pr=$1
  { echo "# Why PR #$pr left the queue (checks: local CI gate, $(date -u +%FT%TZ))"
    echo "The local CI gate (GitHub CI commands that need no database) still fails after one fix round:"
    gate_failures "$W/gate.log" | head -300; } > "$S/evidence-$pr.md"
  # Lesson 196 (#1712, 998 lines: "pr-size: split required" sent it into fix rounds that cannot split a PR): a size failure is
  # never a fix-round problem. It goes straight to the split checkpoint (owner rule, lesson 132) with the size report as evidence.
  if grep -q '^### FAILED: pr-size' "$W/gate.log" 2>/dev/null; then
    gh pr edit "$pr" -R "$R" --remove-label autopilot:preparing --remove-label autopilot:prepared --add-label autopilot:escalated > /dev/null
    echo "$pr split-checkpoint pr-size: SPLIT (owner rule lesson 132; size gate, lesson 196) $S/evidence-$pr.md" > "$S/ESCALATE-$pr"; mirror_esc "$pr" 2>/dev/null
    log "PR #$pr exceeds the PR size limit; escalated for a split (lesson 196)"; return
  fi
  local evidence_head; evidence_head=$(git -C "$W/repo" rev-parse HEAD) || return 1
  python3 "${D:-${BASH_SOURCE[0]%/*}}/sup/primary_evidence.py" seal "$S/evidence-$pr.md" "$pr" "$evidence_head" "${W##*/}" || return 1
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    . "$D/sup/primary-evidence.sh"
    mirror_primary_evidence "$pr" || return 1
  fi
  gh pr edit "$pr" -R "$R" --remove-label autopilot:preparing --remove-label autopilot:prepared --add-label autopilot:needs-fix > /dev/null
  log "PR #$pr local CI gate still failing; back to needs-fix"
}

# Owner 2026-11-02 ~19:30Z: «ما يصير أكثر من فحص بنفس الوقت». Only ONE local CI gate may run at a time across all prep slots:
# local_gate() is wrapped with a machine-wide lock; other slots wait (logged) instead of running tsc/eslint/vitest in parallel.
eval "$(declare -f local_gate | sed '1s/^local_gate/_local_gate_unlocked/')"
local_gate() { # owner 2026-11-02 ~21:55Z: TWO heavy checks at a time (slots .gate.lock and .gate.lock.2)
  local rc t0=$SECONDS l got= waited=0
  # Owner exception (#1527 c6699296350): a PR with baloot-state/github-ci-only-<N> runs only light local
  # checks; heavy lanes are judged by GitHub CI after push. No heavy-check slot is taken.
  local _cp=${pr:-${fixpr:-${adopt:-}}} _cb
  if gate_light_authorized "$_cp"; then
    _cb=$(git merge-base origin/main HEAD) || return 1
    printf 'GATE IDENTITY head=%s base=%s tree=%s mode=light\n' "$(git rev-parse HEAD)" "$_cb" "$(git rev-parse HEAD^{tree})" > "$W/gate.log"
    echo "### light gate (current owner authorization; heavy lanes on GitHub CI)" >> "$W/gate.log"
    gate_fast_checks "$_cb" "$W/gate.log" || return 1
    # Lesson 124 (#1691 passed the light gate, then GitHub "Ready workflow contracts :: Test S17a PostgreSQL workflow contract" failed):
    # the light gate skips HEAVY lanes only. Every fast contract test that pins a file this PR changes runs here: node tests under
    # scripts/ and apps/api *.ci.spec.ts files that name a changed .github/workflows file or a changed script (git grep, the same rule
    # as lesson 116), plus the tests the PR itself changes. The full selected set is retained; each command has an execution deadline.
    local _pin=() _f _spec=() _pins _manifest_tools
    _manifest_tools=${CODEX_TASKS_DEVTOOLS:-${PILOT_TEST_TOOLS_ROOT:-/home/khalid/work/codex-tasks}/devtools}
    _pins=$(gate_pinned_tests "$_cb") || { echo '### pinned test discovery' >> "$W/gate.log"; echo '### FAILED: pinned test discovery' >> "$W/gate.log"; return 1; }
    [ -z "$_pins" ] || mapfile -t _pin <<< "$_pins"
    if [ "${#_pin[@]}" -gt 0 ]; then
      for _f in "${_pin[@]}"; do case "$_f" in apps/api/*) _spec+=("${_f#apps/api/}") ;; esac; done
      local _nt=(); for _f in "${_pin[@]}"; do case "$_f" in scripts/*) _nt+=("$_f") ;; esac; done
      echo "### light gate: pinned contract tests (${#_pin[@]}): ${_pin[*]}" >> "$W/gate.log"
      # Lesson 127 (#1691: the pinned set included ci-parity lifecycle tests that also fail on main, e.g. "stab-001a-qualification did not
      # run" without real PostgreSQL lanes): each pinned file runs alone; a file that fails is re-run on the merge-base. Failing there too =
      # pre-existing (logged, not the PR's); failing only on the PR head = the PR's failure.
      local _bad=() _pre=()
      for _f in "${_nt[@]}"; do
        if timeout 300 node --test --test-reporter=tap "$_f" > "$W/pin-head.tap" 2>&1; then
          cat "$W/pin-head.tap" >> "$W/gate.log"
          python3 "$_manifest_tools/gate_run_manifest.py" step "$W/gate-commands.jsonl" "node --test $_f" 0 "$W/gate.log" || return 1
          continue
        fi
        cat "$W/pin-head.tap" >> "$W/gate.log"
        if gate_pinned_on_base "$_cb" "$_f" "$W/pin-head.tap"; then
          _pre+=("$_f")
          python3 "$_manifest_tools/gate_run_manifest.py" step "$W/gate-commands.jsonl" "node --test $_f (exact baseline assertions)" 0 "$W/gate.log" || return 1; else _bad+=("$_f"); fi
      done
      [ "${#_pre[@]}" -gt 0 ] && { echo "#   (lesson 299) PRE-EXISTING on base ${_cb:0:8} (not this PR): ${_pre[*]}" >> "$W/gate.log"; log "PR #$_cp light gate: pinned tests also failing on base: ${_pre[*]}"; }
      if [ "${#_bad[@]}" -gt 0 ]; then
        echo "### FAILED: node --test ${_bad[*]} (pass on base ${_cb:0:8}, fail on this head)" >> "$W/gate.log"; log "PR #$_cp light gate failed (pinned contract tests: ${_bad[*]})"; return 1
      fi
      for _f in "${_spec[@]}"; do
        gate_api_pinned "$_cb" "$_f" || { echo "### FAILED: vitest $_f" >> "$W/gate.log"; log "PR #$_cp light gate failed (pinned contract spec $_f)"; return 1; }
        python3 "$_manifest_tools/gate_run_manifest.py" step "$W/gate-commands.jsonl" "vitest $_f" 0 "$W/gate.log" || return 1
      done
    fi
    if git diff --check "$_cb" HEAD >/dev/null 2>&1; then
      python3 "$_manifest_tools/gate_run_manifest.py" seal "$W/no-heavy-execution.json" "$W/gate-commands.jsonl" "$W/gate.log" "$W/gate-run.json" "$(git rev-parse HEAD)" "$_cb" "$(git rev-parse HEAD^{tree})" light || return 1
      log "PR #$_cp light gate passed; heavy checks left to GitHub CI (owner exception)"; LAST_GATE_MODE=light; return 0; fi
    echo "### FAILED: git diff --check" >> "$W/gate.log"; log "PR #$_cp light gate failed (git diff --check)"; return 1
  fi
  while :; do
    # Lesson 75 item 3: ONE heavy gate per host by default (two competing gates both hit the 2400 s timeout). BALOOT_HEAVY_LOCKS=2 restores two.
    for l in /home/khalid/work/baloot-autopilot3/.gate.lock $([ "${BALOOT_HEAVY_LOCKS:-1}" -ge 2 ] && echo /home/khalid/work/baloot-autopilot3/.gate.lock.2); do
      exec 6>"$l"; if flock -n 6; then got=$l; break 2; fi; exec 6>&-
    done
    [ "$waited" = 0 ] && log "local gate queued: heavy-check slot busy (${BALOOT_HEAVY_LOCKS:-1} at a time)"
    waited=1
    if [ $((SECONDS - t0)) -ge 5400 ]; then
      { echo "### local gate lock"; echo "waited 90 min for a heavy-check slot; not a code failure"; echo "### FAILED: gate lock timeout"; } > "$W/gate.log"
      log "local gate lock wait timed out after 90 min"; return 1
    fi
    sleep 5
  done
  [ "$waited" = 1 ] && log "local gate started after waiting $((SECONDS - t0))s for a heavy-check slot"
  _local_gate_unlocked "$@"; rc=$?
  flock -u 6; exec 6>&-
  return $rc
}

# Owner 2026-11-02 ~20:35Z: short gate summary for agents + no Codex fix round for infrastructure-only failures.
. /home/khalid/work/baloot-autopilot3/gate-summary.sh

