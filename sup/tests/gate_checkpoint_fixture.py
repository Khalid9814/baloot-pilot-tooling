"""Private hosted gate fixtures use actual maintenance, claim and checkpoint APIs.

Only declared Git/GitHub executables are adapted. This module never supplies a
checkpoint/grant result or resets a charged budget to make a test pass.
"""
import json
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[2]


def shell_initialize(pr):
    """Bash's actual PID owns the private, explicitly adopted claim."""
    return '''
export BALOOT_STATE="$S" BALOOT_HOST=khalidWorks BALOOT2_SHADOW=0
CLAIM_LEASE=$(python3 - "$D" "$S" "'''+str(pr)+'''" $$ <<'PRIVATECLAIM'
import hashlib,json,os,subprocess,sys
from pathlib import Path
sup=Path(sys.argv[1])/'sup';sys.path.insert(0,str(sup))
from repair_lifecycle.records import legacy_inventory
import decision_inventory
state=Path(sys.argv[2]);pr=int(sys.argv[3]);pid=int(sys.argv[4])
request=dict(schema='repair-maintenance/v1',operation='adopt',repo='Khalid9814/baloot-platform',pr=pr,
    reason='Explicit private fixture zero-history baseline',sources={'fixture':hashlib.sha256(b'private fixture baseline').hexdigest()},
    inventory=legacy_inventory(state,pr),baseline=0,unknown=False)
proof=state/('fixture-adoption-'+str(pr)+'.json');raw=(json.dumps(request,sort_keys=True)+'\\n').encode();proof.write_bytes(raw)
decision_inventory.publish_current(state)
result=subprocess.run([sys.executable,str(sup/'pr_lifecycle.py'),'--maintenance',str(state),str(pr),'adopt',str(proof),hashlib.sha256(raw).hexdigest()],capture_output=True,text=True,timeout=20)
if result.returncode:raise AssertionError('private adoption refused: '+result.stderr)
result=subprocess.run(
    ['bash',str(sup/'claim.sh'),'claim-repair-leased-v1',str(pr),'khalidWorks',str(pid)],
    capture_output=True,
    text=True,
    timeout=20,
)
if result.returncode:raise AssertionError('private actual claim refused: '+result.stderr)
print(result.stdout.strip())
PRIVATECLAIM
) || exit 91
CLAIM_VALUES=$(python3 - "$CLAIM_LEASE" <<'PYLEASE'
import json
import sys
lease=json.loads(sys.argv[1])
print(lease["holder"]["claim_generation"])
print(lease["token"])
PYLEASE
) || exit 91
mapfile -t _claim_values <<< "$CLAIM_VALUES"
CLAIM_GENERATION=${_claim_values[0]}
CLAIM_TOKEN=${_claim_values[1]}
unset CLAIM_VALUES _claim_values
unset CLAIM_LEASE
'''


def checkpoint_setup(root, pr=7, *, state=None):
    """Supply the real nested gate runner's private parent context."""
    root = Path(root)
    state = Path(state) if state is not None else root/'state'; state.mkdir(exist_ok=True)
    repo = root/'repo'; repo.mkdir(exist_ok=True)
    for args in (('init','-q'),('config','user.name','Fixture'),
                 ('config','user.email','fixture@example.invalid')):
        subprocess.run(['git',*args],cwd=repo,check=True,capture_output=True)
    (repo/'source').write_text('private gate input\n')
    subprocess.run(['git','add','source'],cwd=repo,check=True,capture_output=True)
    subprocess.run(['git','commit','-qm','private gate input'],cwd=repo,check=True,capture_output=True)
    head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=repo,text=True).strip()
    tree=subprocess.check_output(['git','rev-parse','HEAD^{tree}'],cwd=repo,text=True).strip()
    log=root/'gate.log';previous=log.read_text() if log.exists() else ''
    log.write_text(f'GATE IDENTITY head={head} base={head} tree={tree} mode=heavy\n'+previous)
    (root/'gate-commands.jsonl').write_text('')
    namespace='S="$CASE"' if state==root else 'S="$CASE/state"'
    return '''
W="$CASE"; '''+namespace+'''; D="$PILOT"; R=Khalid9814/baloot-platform; SLOT=1
fixpr='''+str(pr)+'''; adopt=""; newpr=""; br=work
export BALOOT_STATE="$S" BALOOT_HOST=khalidWorks BALOOT2_SHADOW=0
log(){ :; }; mirror_esc(){ :; }
gh(){ printf '%s\\n' "$*" >> "$S/calls"; }
'''+shell_initialize(pr)+'\n'+(ROOT/'sup/prep/claims.sh').read_text()+'\n'


def checkpoint_receipt(root, pr=7):
    """Read actual central output; caller asserts its cause and unchanged charge."""
    state=Path(root)/'state'
    row=json.loads((state/f'pr-lifecycle-{pr}.json').read_bytes())
    checkpoints=[item for item in row.get('checkpoints',[]) if item['id']==row.get('checkpoint')]
    if len(checkpoints)!=1:raise AssertionError('actual typed checkpoint missing')
    return row,checkpoints[0]


def publication_transport(root):
    """Executable adapters cannot escape to a live provider on an unknown route."""
    root=Path(root);binary=root/'bin';binary.mkdir(exist_ok=True)
    actual_git=shutil.which('git')
    if actual_git is None:raise AssertionError('Git fixture prerequisite absent')
    git=binary/'git'
    git.write_text('''#!/usr/bin/python3
import os,subprocess,sys
from pathlib import Path
args=sys.argv[1:];root=Path(os.environ['CASE'])
if args[:1]==['push']:
    head=subprocess.check_output([REAL,'rev-parse','HEAD'],text=True).strip()
    with (root/'state/events').open('a') as out:out.write('push '+head+'\\n')
os.execv(REAL,[REAL,*args])
'''.replace('REAL',repr(actual_git)))
    git.chmod(0o755)
    gh=binary/'gh'
    gh.write_text('''#!/usr/bin/python3
import json,os,subprocess,sys
from pathlib import Path
root=Path(os.environ['CASE']);args=sys.argv[1:]
with (root/'state/gh-executable.jsonl').open('a') as out:out.write(json.dumps(args)+'\\n')
if args[:1]==['api'] and len(args)>1 and args[1]=='repos/Khalid9814/baloot-platform/pulls/42':
    sha=subprocess.check_output([REAL,'rev-parse','refs/remotes/origin/work'],cwd=root,text=True).strip()
    print(json.dumps(dict(number=42,state='open',head=dict(sha=sha))));sys.exit(0)
raise SystemExit('undeclared external GitHub fixture route')
'''.replace('REAL',repr(actual_git)))
    gh.chmod(0o755)
    return binary
