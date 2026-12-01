"""Explicit hosted gh executable adapter; never available to production code."""
import json
import os
from pathlib import Path
import sys
from sup import decision_inventory

GH = r'''import fcntl,json,os,subprocess,sys
from pathlib import Path
root=Path(os.environ['CREATION_FIXTURE_ROOT']);config=json.loads((root/'provider-config.json').read_text())
args=sys.argv[1:];state=Path(config['state']);lock=(state/'.claimlock.mutex').open('a')
try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
except BlockingIOError:raise SystemExit('fixture detected network under central mutex')
fcntl.flock(lock,fcntl.LOCK_UN);lock.close()
with (root/'provider-calls.jsonl').open('a') as stream:stream.write(json.dumps(args)+'\n')
remote=root/'provider-pr.json';fault=os.environ.get('CREATION_FIXTURE_FAULT','none')
if args[:2]==['pr','create']:
    def option(name):
        if args.count(name)!=1:raise SystemExit('fixture requires exactly one '+name)
        return args[args.index(name)+1]
    repo=option('--repo');branch=option('--head');base=option('--base');title=option('--title')
    body=Path(option('--body-file')).read_text();labels=[args[i+1] for i,x in enumerate(args) if x=='--label']
    if repo!='Khalid9814/baloot-platform' or '--draft' not in args:raise SystemExit('fixture repo/draft differs')
    expected=config.get('expected')
    if expected and any(expected[k]!=v for k,v in dict(repo=repo,branch=branch,base=base,title=title,body=body,labels=labels).items()):
        raise SystemExit('fixture actual create argv/body differs')
    if fault=='before-create':raise SystemExit(7)
    if remote.exists():raise SystemExit('fixture duplicate create refused')
    head=subprocess.check_output(['git','-C',config['repo'],'rev-parse','HEAD'],text=True).strip() if config.get('repo') else config['head']
    row=dict(number=7,html_url='https://github.com/'+repo+'/pull/7',state='open',merged_at=None,
        head=dict(sha=head,ref=branch,repo=dict(full_name=repo)),base=dict(ref=base,repo=dict(full_name=repo)),body=body,title=title)
    remote.write_text(json.dumps(row))
    if config.get('run'):
        run=Path(config['run']);(run/'created').touch();(run/'remote-body').write_text(body)
    if fault=='lost-response':raise SystemExit(7)
    if fault=='oversized':print('x'*8192);raise SystemExit(0)
    print(row['html_url'])
elif args==['api','repos/Khalid9814/baloot-platform/pulls/7']:
    if fault=='get-down':raise SystemExit(8)
    if not remote.exists():raise SystemExit(9)
    print(remote.read_text())
else:raise SystemExit('unexpected fixture provider operation')
'''


def install(root, state, *, request=None, repo=None, run=None):
    decision_inventory.publish_current(state)
    root=Path(root);directory=root/'creation-bin';directory.mkdir(exist_ok=True)
    from sup import decision_inventory
    decision_inventory.publish_current(state)
    config=dict(state=str(state),head='a'*40,repo=str(repo) if repo else None,run=str(run) if run else None)
    if request is not None:config['expected']={k:request[k] for k in ('repo','branch','base','title','body','labels')}
    (root/'provider-config.json').write_text(json.dumps(config))
    script=directory/'gh';script.write_text('#!'+sys.executable+'\n'+GH);script.chmod(0o755)
    return dict(CREATION_FIXTURE_ROOT=str(root),PATH=str(directory)+':'+os.environ['PATH'])


def calls(root):
    path=Path(root)/'provider-calls.jsonl'
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def parent_first_repair(case):
    from sup.tests import repair_credit_fixture,repair_creation_fixture
    from repair_lifecycle.creation import ready
    from pr_lifecycle import transact
    result=case.publish()
    case.assertEqual(result.returncode,0,result.stdout+result.stderr)
    case.assertEqual(case.row()['status'],'bound')
    case.assertTrue(ready(case.state,7))
    lease=json.loads((case.state/'task-leases/S1.json').read_text())
    case.assertEqual((lease['phase'],lease['pr']),('bound',7))
    ledger=json.loads((case.state/'pr-lifecycle-7.json').read_text())
    case.assertEqual((ledger['rounds']['baseline'],ledger['rounds']['attempts']),(0,[]))
    case.assertEqual(len([c for c in repair_creation_fixture.calls(case.root) if c[:2]==['pr','create']]),1)
    repair_credit_fixture.install(case.root);claim=repair_credit_fixture.claim(case.root)
    head=case.git('rev-parse','HEAD')
    def rpc(op,**payload):
        return transact(case.state,7,op,lease=claim,signature=json.dumps(payload).encode().hex())
    try:
        attempt=rpc('round-reserve',head=head,inputs_sha256='d'*64,guidance_sha256='-')['round_receipt']['attempt']
        case.assertTrue(rpc('round-step',attempt=attempt,head=head,prompt_sha256='d'*64,
            guidance_sha256='-',flow='prep-fix',ordinal=1)['round_receipt']['launch'])
        rpc('round-complete',attempt=attempt,head=head,status='completed')
    finally:repair_credit_fixture.release(case.root,claim)
    case.assertEqual((case.state/'fixcount-7').read_text(),'1\n')
    case.assertTrue(ready(case.state,7))
