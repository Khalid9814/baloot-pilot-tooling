# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
A = '/home/khalid/work/baloot-autopilot3/'
# 1) gate.sh gate_run: take the gate.py slot before the timer; mark real timeouts
p = A + 'gate.sh'; s = open(p).read()
old = '''    if ! timeout 2400 bash -c "$1" >> "$W/gate.log" 2>&1; then echo "### FAILED: $1" >> "$W/gate.log"; rc=1; fi'''
assert s.count(old) == 1, 'gate_run'
new = '''    # Lesson 41 (#1647): the gate.py slot is taken BEFORE the 2400 s timer (gate_slot_run.py); waiting for a slot held by an
    # agent's own gate.py run no longer turns into a fake INFRA timeout. A real timeout (exit 124) is marked explicitly.
    local _rc
    if [[ "$1" == *"/devtools/gate.py"* ]]; then
      /usr/bin/python3 /home/khalid/work/codex-tasks/devtools/gate_slot_run.py -- timeout 2400 bash -c "$1" >> "$W/gate.log" 2>&1; _rc=$?
    else
      timeout 2400 bash -c "$1" >> "$W/gate.log" 2>&1; _rc=$?
    fi
    [ "$_rc" = 124 ] && echo "### TIMEOUT" >> "$W/gate.log"
    if [ "$_rc" != 0 ]; then echo "### FAILED: $1" >> "$W/gate.log"; rc=1; fi'''
s = s.replace(old, new); open(p, 'w').write(s)

# 2) gate-summary.sh: classify INFRA by the explicit timeout marker (duration now includes the slot wait)
p = A + 'gate-summary.sh'; s = open(p).read()
old = '''      st = failed ? ((dur + 0) >= 2395 || cmd ~ /gate lock/ ? "INFRA" : "FAIL") : "PASS"'''
assert s.count(old) == 1, 'st'
s = s.replace(old, '''      st = failed ? (timedout || cmd ~ /gate lock/ ? "INFRA" : "FAIL") : "PASS"''')
old = '''      cmd = ""; failed = 0; dur = 0; n = 0; delete buf'''
assert s.count(old) == 1, 'reset'
s = s.replace(old, '''      cmd = ""; failed = 0; timedout = 0; dur = 0; n = 0; delete buf''')
old = '''    /^### FAILED/ { failed = 1; next }'''
assert s.count(old) == 1, 'failed rule'
s = s.replace(old, '''    /^### TIMEOUT/ { timedout = 1; next }  # lesson 41: explicit exit-124 marker from gate_run
    /^### FAILED/ { failed = 1; next }''')
# infra-only evidence is not a PR defect
old = '''  { echo "# Why PR #$pr left the queue (checks: local CI gate, $(date -u +%FT%TZ))"
    echo "The local CI gate (GitHub CI commands that need no database) still fails after one fix round:"
    echo; gate_summary "$W/gate.log"; } > "$S/evidence-$pr.md"'''
assert s.count(old) == 1, 'gate_failed'
s = s.replace(old, '''  if gate_only_infra "$W/gate.log"; then
    # Lesson 41: only infrastructure failures (timeout / gate lock): NOT a PR defect. "(checks-infra" is not counted as a fix
    # round (prep.sh) and a no-change round re-queues it so the gate simply runs again.
    { echo "# Why PR #$pr left the queue (checks-infra: local CI gate timed out twice, NOT a code failure, $(date -u +%FT%TZ))"
      echo "Every real check passed or did not run; the gate hit only infrastructure limits. Make NO code change for this."
      echo; gate_summary "$W/gate.log"; } > "$S/evidence-$pr.md"
  else
  { echo "# Why PR #$pr left the queue (checks: local CI gate, $(date -u +%FT%TZ))"
    echo "The local CI gate (GitHub CI commands that need no database) still fails after one fix round:"
    echo; gate_summary "$W/gate.log"; } > "$S/evidence-$pr.md"
  fi''')
open(p, 'w').write(s)

# 3) prep.sh: an infra-only round does not count toward escalation
p = A + 'prep.sh'; s = open(p).read()
old = '''  head -1 "$S/evidence-$fixpr.md" 2>/dev/null | grep -q '(conflicts' || echo $((cnt + 1)) > "$S/fixcount-$fixpr"'''
assert s.count(old) == 1, 'fixcount'
s = s.replace(old, '''  head -1 "$S/evidence-$fixpr.md" 2>/dev/null | grep -qE '\\((conflicts|checks-infra)' || echo $((cnt + 1)) > "$S/fixcount-$fixpr"  # lesson 41''')
open(p, 'w').write(s)
print('ok')
