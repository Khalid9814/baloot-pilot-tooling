"""Hosted private writer transport; actual post-create custody/accounting is unchanged."""
import json
from pathlib import Path
import shlex
import sys
from sup.tests import initial_disposition_fixture as disposition

SUP=Path(__file__).resolve().parents[1]

WRITER=r'''import hashlib,json,os,signal,sys
from pathlib import Path
args=sys.argv[1:]
assert args[:5]==['5400','nice','-n','15','python3'],args
assert '/sup/isolate.py' in args[5] and args[args.index('--')+1:args.index('--')+3]==['codex','exec'],args
repo=Path(args[args.index('-C')+1]);out=Path(args[args.index('-o')+1])
state=Path(os.environ['S']);work=Path(os.environ['W']);mode=os.environ['WRITER_CASE']
raw=sys.stdin.buffer.read();(work/'writer-stdin').write_bytes(raw)
claim=state/'claimlock-7'
flow=args[args.index('--flow')+1]
if flow not in ('prep-library','prep-review') and os.environ.get('WRITER_PRECREATE')!='1':
    row=json.loads((state/'pr-lifecycle-7.json').read_bytes());attempt=row['rounds']['attempts'][-1]
    identity=json.loads((claim/'identity.json').read_bytes())
    assert attempt['steps'][-1]['prompt_sha256']==hashlib.sha256(raw).hexdigest()
    if len(attempt['steps'])==1:assert attempt['reservation']['inputs']['inputs_sha256']==hashlib.sha256(raw).hexdigest()
    assert identity['pid']==attempt['reservation']['lease']['identity']['pid']
    (work/'at-launch.json').write_text(json.dumps(dict(attempt=attempt,identity=identity,
        generation=(claim/'generation').read_text().strip())))
with (work/'private-writer-calls').open('a') as stream:stream.write(flow+'\n')
if mode=='killed':
    os.kill(os.getppid(),signal.SIGKILL);raise SystemExit(0)
if flow not in ('prep-library','prep-review'):(repo/'x').write_text('controlled postcreate writer result\n')
out.write_text('controlled writer completed\n')
if mode=='unknown':raise SystemExit(124)
code=7 if mode=='failed' else 0
folder=work/'private-writer-evidence';folder.mkdir(exist_ok=True)
(folder/'output.txt').write_bytes(out.read_bytes())
receipt=dict(mode='enforce',run_id='private-postcreate',launcher_complete=True,exit_code=code,
             files={'output.txt':hashlib.sha256(out.read_bytes()).hexdigest()})
(folder/'receipt.json').write_text(json.dumps(receipt))
print('ISOLATION mode=enforce run=private-postcreate evidence='+str(folder),flush=True)
raise SystemExit(code)
'''

GH=r'''import json,os,sys
from pathlib import Path
root=Path(os.environ['CREATION_FIXTURE_ROOT']);args=sys.argv[1:]
if os.environ.get('DISPOSITION_STAGE')=='1' and args[:2]==['pr','view'] and '--json' in args and args[args.index('--json')+1]=='body':
    print(json.loads((root/'provider-pr.json').read_text())['body']);raise SystemExit(0)
os.execv(str(root/'disposition-bin/gh'),[str(root/'disposition-bin/gh'),*args])
'''

SHELL=r'''
# Only deterministic checker/admitted-library and external writer execution are
# fixtures. Actual author_selfcheck/codex_run/RPC/claim/target/completion execute.
source "$D/sup/prep/guidance.sh"
source "$D/sup/prep/writer-admission.sh"
writer_admission_before(){ claim_fence "${fixpr:-${adopt:-}}"; }
writer_admission_after(){ :; }
task_incident(){ printf '%s\n' "$*" >> "$W/writer-incidents"; }
capture_existing_exit(){ :; }; pg_stop(){ :; }
timeout(){
  if [ "$1" = 5400 ]; then
    S="$S" W="$W" WRITER_CASE="$WRITER_CASE" WRITER_PRECREATE="${WRITER_PRECREATE:-}" "$PRIVATE_WRITER" "$@"
  else command timeout "$@"; fi
}
prereview(){
  case "$WRITER_CASE" in
    metadata) return 0 ;;
    block) return 1 ;;
    library|review)
      printf 'read-only phase\n' > "$W/read-prompt"
      if [ "$WRITER_CASE" = library ]; then ISOLATION_FLOW=prep-library codex_run "$W/repo" "$W/read-prompt" "$W/read-output"
      else ISOLATION_FLOW=prep-review codex_run "$W/repo" "$W/read-prompt" "$W/read-output"; fi
      return $? ;;
  esac
  source "$D/sup/prep/author-selfcheck.sh"
  author_selfcheck_once(){
    if [ ! -e "$W/first-selfcheck" ]; then touch "$W/first-selfcheck"; echo fixture-deterministic-failure; return 1; fi
    return 0
  }
  author_selfcheck "$1"
}
# Preserve the parent time/provider transport while observing the real RPC.
eval "$(declare -f python3 | sed '1s/python3/fixture_accounting_python/')"
python3(){
  if [[ "$1" = */pr_lifecycle.py && "${4:-}" = round-reserve && "$WRITER_CASE" = guidance-changed ]]; then
    printf 'new central guidance not delivered\n' > "$S/guidance-7.md"
  fi
  if [[ "$1" = */pr_lifecycle.py && "${4:-}" = round-complete ]]; then
    cp "$S/pr-lifecycle-7.json" "$W/before-complete.json"
    cp "$S/claimlock-7/generation" "$W/completion-generation"
    cp "$S/claimlock-7/identity.json" "$W/completion-identity.json"
    if [ "$WRITER_CASE" = completion-denied ]; then
      fixture_accounting_python "${@:1:7}" 00000000000000000000000000000000
      return $?
    fi
    fixture_accounting_python "$@";local rc=$?
    cp "$S/pr-lifecycle-7.json" "$W/after-complete.json"
    return "$rc"
  fi
  fixture_accounting_python "$@"
}
'''


def install(test):
    case=disposition.install(test)
    directory=case.root/'writer-bin';directory.mkdir()
    for name,source in (('writer',WRITER),('gh',GH)):
        path=directory/name;path.write_text('#!'+sys.executable+'\n'+source);path.chmod(0o755)
    case.env.update(PATH=str(directory)+':'+case.env['PATH'],PRIVATE_WRITER=str(directory/'writer'),MODEL='unused-fixture-model')
    case.functions+='\n'+SHELL
    return case


def publish(case,mode='writer',*,exit_trap=False):
    case.env.update(DISPOSITION_FAULT='normal',WRITER_CASE=mode)
    values='\n'.join(k+'='+shlex.quote(v) for k,v in case.row()['values'].items())
    trap=(SUP/'prep/select-work.sh').read_text().splitlines()[0]+'\n' if exit_trap else ''
    script=values+'\nINITIAL_JOB='+shlex.quote(str(case.job))+'\n'+trap+r'''
CLAIM_GENERATION=caller-token;fixpr="";adopt=""
REPAIR_ATTEMPT=outer-attempt;REPAIR_ATTEMPT_PR=999;REPAIR_STEP=17
REPAIR_WRITER_UNCERTAIN=outer-uncertain;REPAIR_GUIDANCE_SHA=outer-guidance
REPAIR_GUIDANCE_CAPTURE=outer-capture;FIX_REPO=outer-repo
initial_publish
rc=$?
printf '%s\n' "$CLAIM_GENERATION|$REPAIR_ATTEMPT|$REPAIR_ATTEMPT_PR|$REPAIR_STEP|$REPAIR_WRITER_UNCERTAIN|$REPAIR_GUIDANCE_SHA|$REPAIR_GUIDANCE_CAPTURE|$FIX_REPO|${_initial_disposition_pr-unset}" > "$W/outer-accounting-context"
# No normal EXIT fixture should complete another caller's sentinel attempt.
trap - EXIT
exit "$rc"
'''
    return case.shell(script)


def ledger(case):return json.loads((case.state/'pr-lifecycle-7.json').read_bytes())
