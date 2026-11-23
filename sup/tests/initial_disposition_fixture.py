"""Offline parent/PR transport adapter; claims, RPCs and publishing fences are real."""
import json
import os
import shlex
import sys
from sup.tests import test_repair12_u4 as parent
from sup.tests.test_polish3_b1_prep import function

GH = r'''import fcntl,json,os,sys
import psutil
from pathlib import Path
root=Path(os.environ['CREATION_FIXTURE_ROOT']);args=sys.argv[1:]
if os.environ.get('DISPOSITION_STAGE')!='1':
    os.execv(str(root/'creation-bin/gh'),[str(root/'creation-bin/gh'),*args])
config=json.loads((root/'provider-config.json').read_text());state=Path(config['state'])
claim=state/'claimlock-7'
with (state/'.claimlock.mutex').open('a') as lock:
    try:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);mutex_locked=False
        fcntl.flock(lock,fcntl.LOCK_UN)
    except BlockingIOError:mutex_locked=True
with (state/'.pr-lifecycle-7.mutex').open('a') as lock:
    try:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        lifecycle_locked=False
        fcntl.flock(lock,fcntl.LOCK_UN)
    except BlockingIOError:
        lifecycle_locked=True
publication=state/'publication-7.json'
publication_exists=publication.exists()
publication_identity_live=False
if publication_exists:
    saved=json.loads(publication.read_text()).get('identity')
    try:
        publication_identity_live=(
            saved['boot']==Path('/proc/sys/kernel/random/boot_id').read_text().strip()
            and psutil.Process(saved['pid']).create_time()==saved['created']
        )
    except (KeyError,TypeError,ValueError,psutil.Error):
        pass
entry=dict(
    args=args,
    mutex_locked=mutex_locked,
    generation=(claim/'generation').read_text().strip(),
    identity=json.loads((claim/'identity.json').read_text()),
    protocol=json.loads((claim/'repair-protocol.json').read_text()),
    publication_exists=publication_exists,
    lifecycle_locked=lifecycle_locked,
    publication_identity_live=publication_identity_live,
)
with (root/'disposition-calls.jsonl').open('a') as stream:stream.write(json.dumps(entry)+'\n')
row=json.loads((root/'provider-pr.json').read_text())
if args==['api','repos/Khalid9814/baloot-platform/pulls/7']:print(json.dumps(row))
elif args[:2]==['pr','view'] and '--json' in args and args[args.index('--json')+1]=='headRefOid':
    print(row['head']['sha'])
    if os.environ.get('DISPOSITION_FAULT')=='prepared-generation':
        (claim/'generation').write_text('f'*32+'\n')
elif args[:2]==['pr','edit']:
    if os.environ.get('DISPOSITION_FAULT') in ('label','prepared-label'):raise SystemExit(8)
elif args[:2]==['pr','comment'] and args[-2:]==['--body','@codex review']:pass
else:raise SystemExit('unexpected disposition transport: '+repr(args))
'''

SHELL = r'''
source "$D/sup/prep/claims.sh"
source "$D/gate-summary.sh"
gpush(){ command git push -q -u origin HEAD; }
# This is the only model boundary: production mark_prepared and head/lease
# publishing checks run unchanged. No reviewer process is launched in fixtures.
prereview(){ echo reviewed >> "$W/review-adapter"; return 0; }
gh(){
 if [ "${DISPOSITION_STAGE:-0}" = 1 ]; then command gh "$@"
 else fixture_initial_gh "$@"; fi
}
export -f gh fixture_initial_gh
bash(){
 if [[ "$1" = */claim.sh && "${DISPOSITION_STAGE:-0}" = 1 ]]; then
   if [ "$2" = check ]; then
     cp "$BALOOT_STATE/claimlock-7/generation" "$W/handoff-generation"
     cp "$BALOOT_STATE/claimlock-7/identity.json" "$W/handoff-identity.json"
   elif [ "$2" = release ] && [ "$DISPOSITION_FAULT" = release ]; then
     printf '%s\n' "$*" > "$W/release-uncertain"
     return 23
   fi
 fi
 command bash "$@"
}
python3(){
 if [[ "$1" = */pr_lifecycle.py && "${4:-}" = checkpoint && "$DISPOSITION_FAULT" = generation ]]; then
   # Explicit stale-RPC fault after the actual fresh claim/fence. The actual
   # checkpoint receiver must reject this wrong generation before mutation.
   command python3 "${@:1:7}" 00000000000000000000000000000000
 else fixture_initial_python "$@"; fi
}
tg(){
 [ ! -e "$S/claimlock-7" ] || return 91
 touch "$W/bootstrap-released"
 cp "$S/pr-lifecycle-7.json" "$W/pre-disposition-lifecycle.json"
 cp "$S/pr-creations/"*.json "$W/pre-disposition-creation.json"
 export DISPOSITION_STAGE=1
 if [ "$DISPOSITION_FAULT" = busy ]; then
   command bash "$D/sup/claim.sh" claim-repair-v1 7 khalidWorks "$FIXTURE_PID" > "$W/foreign-generation" || return 92
   cp -r "$S/claimlock-7" "$W/foreign-claim"
 fi
 if [[ "$DISPOSITION_FAULT" = size || "$DISPOSITION_FAULT" = generation || "$DISPOSITION_FAULT" = label ]]; then
   # Deliberately a late observation of the defensive post-create branch.
   # The ordinary first failed gate remains before POST and is tested separately.
   gate=1
   printf '### FAILED: pr-size\nfixture size limit\n' > "$W/gate.log"
 fi
}
'''


def install(case):
    fixture=parent.InitialPublication();fixture.setUp();case.addCleanup(fixture.doCleanups)
    fixture.prelude=fixture.prelude.replace('\ngh(){','\nfixture_initial_gh(){').replace('\npython3(){','\nfixture_initial_python(){')
    fixture.functions+='\n'+SHELL+'\n'+function('mark_prepared')+'\n'+function('published_head_matches')
    directory=fixture.root/'disposition-bin';directory.mkdir()
    script=directory/'gh';script.write_text('#!'+sys.executable+'\n'+GH);script.chmod(0o755)
    fixture.env.update(PATH=str(directory)+':'+fixture.env['PATH'],FIXTURE_PID=str(os.getpid()))
    return fixture


def publish(fixture, fault='normal'):
    fixture.env['DISPOSITION_FAULT']=fault
    projection='\n'.join(k+'='+shlex.quote(v) for k,v in fixture.row()['values'].items())
    script=projection+'\nINITIAL_JOB='+shlex.quote(str(fixture.job))+r'''
CLAIM_GENERATION=caller-token; fixpr=""; adopt=""
initial_publish
rc=$?
printf '%s\n' "$CLAIM_GENERATION|$fixpr|$adopt|${_initial_disposition_pr-unset}" > "$W/restored-context"
exit "$rc"
'''
    return fixture.shell(script)


def calls(fixture):
    path=fixture.root/'disposition-calls.jsonl'
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def adds_label(arguments, label):
    """Inspect an actual add operation; removing a stale label is not adding it."""
    added=[]
    for index, argument in enumerate(arguments):
        if argument=='--add-label':
            if index+1==len(arguments):raise ValueError('missing add-label argument')
            added.extend(arguments[index+1].split(','))
        elif argument.startswith('--add-label='):
            added.extend(argument.split('=',1)[1].split(','))
    return label in added
