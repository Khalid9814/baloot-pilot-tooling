#!/usr/bin/env python3
"""One connected synthetic task, real pilot validators, stubbed external effects.

Fixture builders are shared with the offline suite. Their signed syscall evidence
is rederived by the real isolation verifier; no isolation verdict is patched.
"""
import argparse
from contextlib import ExitStack, redirect_stdout
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time
import traceback
from types import SimpleNamespace
from unittest.mock import Mock, patch
TREE=Path(sys.argv[1]).resolve()
sys.path[:0]=[str(TREE),str(TREE/'sup')]
from sup.tests.support.prep_source import read_prep; from sup.checks.baloot_source import read_baloot
from sup.tests.test_agreement_producer import ProducerTests
from sup.tests.test_agreement_inputs import AgreementInputs
from sup.tests.test_plan_enforcement import PN
from sup.tests.test_polish3_b1_prep import function
import agreement_producer as ap
import agreement_inputs as ai
import agreement_sources as sources
import packet_agreement as pa
import plan_remedy
import plan_agreement
import queue_readiness
import task_custody
from plan_evidence import Provider


class ExpectedDefect(Exception):pass


def sha(raw):return hashlib.sha256(raw).hexdigest()


def require(condition,reason):
    if not condition:raise AssertionError(reason)


class Scenario:
    def __init__(self):
        self.started=time.monotonic()
        self.root=Path(os.environ['PILOT_TEST_ROOT'])/'e2e'
        self.root.mkdir()
        self.state=self.root/'host-a';self.state.mkdir()
        self.worker=self.root/'host-b';self.worker.mkdir()
        self.work=self.root/'work';self.work.mkdir()
        self.repo=self.root/'repo';self.repo.mkdir()
        self.tasks=self.root/'tasks';self.tasks.mkdir()
        self.stack=ExitStack()
        self.rows=[]
        self.policy=json.loads((TREE/'sup/tests/e2e/expected-failures.json').read_text())
        self.env=dict(os.environ,BALOOT_STATE=str(self.state),PILOT_ROOT=str(TREE),PILOT_REPO=str(self.repo),
                      E2E_GITHUB_DB=str(self.root/'github.json'),E2E_GH_TRANSCRIPT=str(self.root/'gh.jsonl'),
                      BALOOT2_SHADOW='0',PILOT_PLAN=str(self.root/'missing-plan'),E2E_MODEL_TRANSCRIPT=str(self.root/'models.jsonl'),BALOOT_LOG=str(self.state/'pilot.log'))
        for k in ('GIT_DIR','GIT_WORK_TREE'):self.env.pop(k,None)
        self.bin=self.root/'bin';self.bin.mkdir()
        for name,source in (('gh','github.py'),('codex','model.py'),('claude','model.py')):
            shutil.copy2(TREE/'sup/tests/e2e'/source,self.bin/name)
        # All service/SSH/Telegram effects must be scheduled through fixtures.
        for name in ('ssh','curl','systemctl','systemd-run','wget'):
            (self.bin/name).write_text('#!/bin/sh\necho "unexpected external fixture effect: $0 $*" >&2\nexit 97\n');(self.bin/name).chmod(0o755)
        self.env['PATH']=str(self.bin)+':'+os.environ['PATH']
        self.stack.enter_context(patch.dict(os.environ,self.env))
        self.artifacts=[]

    def command(self,args,*,cwd=None,env=None,check=True):
        result=subprocess.run(list(map(str,args)),cwd=cwd or self.repo,env=env or self.env,capture_output=True,text=True,timeout=100)
        if check:require(result.returncode==0,f'rc={result.returncode} {str(args)[:180]}\n{result.stdout[-2000:]}\n{result.stderr[-2000:]}')
        return result

    def git(self,*args):return self.command(['git',*args]).stdout.strip()

    def db(self):return json.loads((self.root/'github.json').read_text())

    def save_db(self,data):(self.root/'github.json').write_text(json.dumps(data))

    def artifact(self,*paths):
        for path in paths:
            path=Path(path)
            require(path.is_file(),'missing handoff artifact '+str(path))
            require(path.is_relative_to(Path(os.environ['PILOT_TEST_ROOT'])),'artifact outside private run')
            retained=self.root/'handoffs'/self.current_name/(str(len(self.artifacts))+'-'+path.name)
            retained.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,retained)
            self.artifacts.append(dict(path=str(retained.relative_to(Path(os.environ['PILOT_TEST_ROOT']))),sha256=sha(retained.read_bytes())))

    def seam(self,name,action):
        self.artifacts=[];self.current_name=name;row=dict(name=name)
        try:
            action();row['status']='PASS'
        except ExpectedDefect as error:
            require(name in self.policy,'unlisted expected defect '+name)
            row.update(status='EXPECTED_FAIL',finding=self.policy[name],reason=str(error))
        except Exception as error:
            row.update(status='FAIL',reason=f'{type(error).__name__}: {error}')
            traceback.print_exc()
        row['artifacts']=self.artifacts
        self.rows.append(row)
        print(row['status']+' '+name+(' '+row.get('finding',''))+(' — '+row['reason'] if 'reason' in row else ''),flush=True)

    def foundation(self):
        for family in (socket.AF_INET,socket.AF_INET6,socket.AF_UNIX):
            try:sock=socket.socket(family)
            except PermissionError:pass
            else:sock.close();raise AssertionError('kernel egress filter missing')
        for d in ('docs','docs/agents','scripts'): (self.repo/d).mkdir(parents=True,exist_ok=True)
        self.inputs=AgreementInputs();self.inputs.setUp();self.stack.callback(self.inputs.doCleanups)
        for name,body in self.inputs.files.items():
            target=self.repo/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(body)
        (self.repo/'docs/x.md').write_text('base\n')
        (self.repo/'scripts/file-size.py').write_text('from pathlib import Path\nassert len(Path("docs/x.md").read_text().splitlines()) < 600\n')
        (self.repo/'package.json').write_text(json.dumps({'scripts':{'verify:file-size':'python3 scripts/file-size.py'}}))
        self.command(['git','init','--bare','-q','-b','main',self.root/'origin.git'])
        self.git('init','-q','-b','main');self.git('config','user.name','E2E fixture');self.git('config','user.email','fixture@example.invalid')
        (self.repo/'.git/info/exclude').write_text('.autopilot/\n')
        self.git('add','.');self.git('commit','-qm','fixture base');self.git('remote','add','origin',str(self.root/'origin.git'));self.git('push','-q','origin','main')
        self.base=self.git('rev-parse','HEAD')
        self.producer=ProducerTests();self.producer.setUp();self.stack.callback(self.producer.doCleanups)
        p=self.producer;p.p.state=self.state;p.p.base=self.base;p.state=self.state
        p.p.agreements=self.tasks/'packet-agreements';p.agreements=p.p.agreements
        f=p.fixture;f.inputs['base']=self.base
        for agent in ('Codex','Claude'):
            cfgpath=f.d/(agent.lower()+'-isolation/config.json');cfg=json.loads(cfgpath.read_text());cfg['position']['base']=self.base;cfgpath.write_text(json.dumps(cfg));f.reseal(agent)
        self.slice=p.slice
        self.next=dict(self.slice,slice_id='NEXT',order=2,title='Dependent task',objective='objective of NEXT',expected_files=['docs/next.md'],depends_on=['S1'],depends_on_resolved=['S1'])
        self.plan=dict(version='v53',generated='2026-11-13',execution_policy={'packet_agreement':True},slices=[self.slice,self.next])
        self.inputs.row.update(self.slice);self.inputs.plan['slices']=[self.inputs.row];self.inputs.base=self.base;self.inputs.save_plan()
        self.inputs.files={name:(self.repo/name).read_text() for name in self.inputs.files}
        self.args=SimpleNamespace(root=TREE,state=self.state,repo=self.repo,plan=self.inputs.root/'master-plan.json',
            completions=self.tasks/'completions.tsv',evidence_dir=self.inputs.root/'agreement-inputs',agreements=p.agreements,ledger=self.tasks/'ledger',chain=self.tasks/'chain')
        self.args.plan.write_text(json.dumps(self.plan));self.args.ledger.write_text('synthetic authority\n');self.args.chain.write_text('synthetic transport fixture\n')
        self.penv=PN.Env(self.state,[],[],lambda n:False,lambda base:0 if base==self.base else None,
             lambda path:self.command(['bash',TREE/'sup/packet-hash.sh',path]).stdout.strip(),lambda sid,paths:(0,'RESULT: CLEAR (complete fixture census)'))
        self.penv.agreement=lambda s,packet,base:p.p.validate(p.agreements/s['slice_id'],s,packet)
        data=dict(created=False,merges=0,comments={},files=[dict(filename='docs/x.md')],required=[dict(context='quality',integration_id=7)],runs=[],jobs=[],checks=[],merge_sha='')
        data['pr']=dict(number=7,state='open',title='',body='',created_at='2026-11-13T00:00:00Z',user=dict(login='fixture'),head=dict(sha=self.base,ref='codex/s1',repo=dict(full_name='Khalid9814/baloot-platform')),base=dict(ref='main',sha=self.base,repo=dict(full_name='Khalid9814/baloot-platform')))
        self.save_db(data)
        self.env['FIXTURE_ORIGIN']=str(self.root/'origin.git')
        shim=self.bin/'git'
        shim.write_text('''#!/bin/bash
original=("$@"); while [ "${1:-}" = -c ] || [ "${1:-}" = -C ]; do shift 2; done
if [ "$*" = "remote get-url origin" ]; then echo https://github.com/Khalid9814/baloot-platform.git
elif [ "${1:-}" = fetch ]; then exec /usr/bin/git -c "url.$FIXTURE_ORIGIN.insteadOf=https://github.com/Khalid9814/baloot-platform.git" "${original[@]}"
else exec /usr/bin/git "${original[@]}"; fi
''');shim.chmod(0o755)
        self.artifact(self.args.plan,self.repo/'AGENTS.md',self.root/'github.json')

    def plan_next(self):
        self.chooser=PN.evaluate(self.plan,[],self.penv)
        require(self.chooser['result']=='PACKET_REQUEST',self.chooser)
        require(self.chooser['packet_requests'][0]['slice_id']=='S1' and self.chooser['packet_requests'][0]['request']=='WRITE',self.chooser)
        PN.publish_action(self.state,self.plan,self.chooser)
        require(not (self.work/'chosen-item.txt').exists(),'premature handoff')
        self.artifact(self.state/'plan-next-action.json')

    def remedy(self):
        p=self.producer
        self.out=None
        # Resume an actual legacy generated manifest, rather than an empty dir.
        self.inputs.generate(output_dir=self.args.evidence_dir)
        manifest=self.args.evidence_dir/'S1.json';legacy=json.loads(manifest.read_text())
        legacy['scope_constraints'].remove(sources.acceptance_constraint())
        legacy['open_questions']=['S1: what measurable acceptance or cited primary source establishes completion of objective '+json.dumps(self.slice['objective'])+'?']
        manifest.write_text(json.dumps(legacy));old_manifest=manifest.read_bytes()
        def child(command,env,fd,root,sid,timeout):
            require(sid=='S1','remedy changed identity')
            if 'agreement_inputs.py' in command[1]:
                def real_git(repo,*args):return subprocess.check_output(['git','-C',str(repo),*args])
                with patch.object(ai,'git',real_git):
                    result=ai.generate(sid,tasks=self.inputs.root,repo=self.repo,base=self.base,output_dir=self.args.evidence_dir,state=self.state,owner=self.inputs.owner)
                require(result['status']=='created',result)
                return 0
            require('agreement-producer.py' in command[1],'unexpected remedy child')
            require(any(json.loads(path.read_text())['status']=='running' for path in (self.state/'plan-remedy-attempts').glob('*.json')),'missing running reservation')
            p.evidence=json.loads((self.args.evidence_dir/'S1.json').read_text());p.p.owner_source=self.inputs.owner.block;p.p.primary_source=self.inputs.primary
            p.debate_launcher(converge=2,adopt=True)
            launch=p.p.launch
            def model(directory,agent):
                launch(directory,agent)
                # A completed position may open a lock whose FD is already
                # unlinked when strace resolves it. Exercise actual sealing and
                # every later position/debate replay with that valid syntax.
                from isolation_audit import access_events,seal
                ev=directory/(agent.lower()+'-isolation')
                trace=ev/'trace.123'
                trace.write_text(trace.read_text().replace('2.000 +++',
                    '1.500 openat(AT_FDCWD, "/run/lock", O_RDONLY) = 7</run/lock>(deleted)\n2.000 +++'))
                cfg=json.loads((ev/'config.json').read_text());receipt=json.loads((ev/'receipt.json').read_text())
                events,complete=access_events(ev,cfg,'prove');require(complete,'deleted-FD position incomplete')
                (ev/'access.json').write_text(json.dumps(events))
                seal(ev,cfg,receipt['run_id'],'prove',0,complete)
                response=directory/(agent.lower()+'-position.md')
                result=self.command([agent.lower(),'fixture-position'],env=dict(self.env,E2E_MODEL_RESPONSE=str(response)))
                require(result.stdout==response.read_text(),'model response transport differs')
            p.p.launch=model;p.p.dry_run=self.dry_run
            # Execute the actual CLI parser/eligibility/production/install path.
            # Only chooser process transport and external model/GitHub callbacks
            # are adapted; the chooser result itself comes from real evaluate().
            spec=importlib.util.spec_from_file_location('e2e_producer_cli',TREE/'sup/agreement-producer.py')
            cli=importlib.util.module_from_spec(spec);spec.loader.exec_module(cli)
            real_run=subprocess.run
            def transport(cmd,*args,**kwargs):
                if cmd==['e2e-chooser']:
                    return subprocess.CompletedProcess(cmd,0,json.dumps(PN.evaluate(self.plan,[],self.penv)),'')
                return real_run(cmd,*args,**kwargs)
            interrupted=set()
            def external(cmd,payload=None,**kwargs):
                mode=cmd[0]
                if mode=='e2e-position':
                    model(Path(cmd[cmd.index('--directory')+1]),cmd[cmd.index('--agent')+1]);return ''
                if mode=='e2e-review' and payload['agent']=='Claude' and not interrupted:
                    interrupted.add('assent');raise OSError('injected transient review failure')
                if mode=='e2e-review':return json.dumps(p.p.review(Path(payload['directory']),payload['agent'],Path(payload['packet'])))
                if mode=='e2e-publish':p.p.publish(Path(payload['directory']),payload['metadata']);return ''
                if mode=='e2e-comment':return json.dumps(p.posted[payload['comment_id']])
                if mode=='e2e-dry-run':self.dry_run(Path(cmd[-1]));return ''
                raise AssertionError(cmd)
            arguments=[*command[1:],'--config',str(self.work/'no-config')]
            for flag in ('plan-next','position','review','publish','comment','dry-run'):
                arguments+=['--'+flag+'-command-json',json.dumps(['e2e-chooser' if flag=='plan-next' else 'e2e-'+flag])]
            output=io.StringIO()
            with patch.object(sys,'argv',arguments),patch.object(cli,'Owner',return_value=self.inputs.owner),patch.object(cli,'run',external),patch.object(subprocess,'run',transport),redirect_stdout(output):
                require(cli.main()==1,'missing injected review failure')
                output.seek(0);output.truncate()
                require(cli.main()==0,output.getvalue())
                require(len(p.launched)==4 and p.reviewed==['Codex','Claude'],'partial finalization relaunched completed work')
            self.out=json.loads(output.getvalue())[0];require(self.out['status']=='agreed',self.out)
            data=self.db()
            for cid,comment in p.posted.items():
                url='https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-'+str(cid)
                data['comments'][url]=dict(comment,id=cid,html_url=url,created_at='2026-11-11T00:00:00Z',updated_at='2026-11-11T00:00:00Z',user=dict(login='fixture'))
            self.save_db(data)
            return 0
        self.stack.enter_context(patch.object(sources,'TASKS',self.inputs.root))
        with patch('plan_overlays.load_effective',return_value=self.plan),patch('plan_owner.Owner',return_value=self.inputs.owner),patch.object(plan_remedy,'load_allowed',return_value=True),patch.object(plan_remedy,'run_child',child):
            require(plan_remedy.tick(self.chooser,self.args)==0,'remedy failed')
        require(self.out is not None,'remedy never reached debate')
        require(sources.acceptance_constraint() in json.loads(manifest.read_text())['scope_constraints'],'legacy policy not refreshed')
        require((self.args.evidence_dir/'.history/S1'/(sha(old_manifest)+'.json')).read_bytes()==old_manifest,'legacy bytes not retained')
        records=list((self.state/'plan-remedy-attempts').glob('*.json'))
        require(records and all(json.loads(f.read_text())['status']=='succeeded' for f in records),'unsealed attempt')
        self.artifact(*records)

    def agreement_inputs(self):
        manifest=self.args.evidence_dir/'S1.json';raw=manifest.read_bytes()
        require(not json.loads(raw)['open_questions'],'unexpected unresolved authority')
        self.inputs.generate(output_dir=self.args.evidence_dir)
        require(manifest.read_bytes()==raw,'absent-only input changed')
        self.directory=Path(self.out['directory']);inputs=pa.document(self.directory/'inputs.md')[0]
        require(inputs['base']==self.base and inputs['objective_intent']==self.slice['objective'],'input binding differs')
        self.artifact(manifest,self.directory/'inputs.md',*self.directory.glob('evidence-*.md'))

    def debate(self):
        require([r['status'] for r in self.out['rounds']]==['disagreed','agreed'],'not a two-round debate')
        positions=[]
        for agent in ('codex','claude'):
            path=self.directory/f'round-2/{agent}/{agent}-position.md';meta,body=pa.document(path)
            require(meta['field_decisions']['APPROACH']['action']=='ADOPT','missing ADOPT convergence')
            positions.append(path)
        self.artifact(self.directory/'round-1/codex-position.md',self.directory/'round-1/claude-position.md',*positions)

    def assent(self):
        self.packet=self.producer.p.packet_path(self.slice)
        self.digest=self.penv.packet_hash(self.packet)
        self.agreement=self.producer.p.validate(self.producer.agreements/'S1',self.slice,self.packet)
        require(self.agreement['packet_sha256']==sha(self.packet.read_bytes()),'assents bind different packet')
        self.artifact(self.packet,self.directory/'agreement.md',self.directory/'comparison.md',*self.directory.glob('*assent*'))

    def replay(self):
        p=self.producer
        provider=SimpleNamespace(inputs={},agreement_directory=lambda:p.agreements,
            file=lambda path,missing=None:Path(path).read_bytes() if Path(path).is_file() else missing,api=lambda path:p.posted[int(path.rsplit('/',1)[1])],
            owner=self.inputs.owner,task_document=lambda source,digest:sources.read_tasks(source,digest),git=lambda *args:self.command(['git',*args]))
        actual=plan_agreement.check(provider,self.slice,self.packet,self.base)
        require(actual==self.agreement,'sealed replay differs from producer')
        import integration_scope
        provider.state=self.state;provider.repo=self.repo
        provider.pr=lambda pr:dict(body='TASK_CODE: S1',title='Synthetic S1')
        provider.queue_inventory=lambda:[]
        with patch('plan_evidence.Provider',return_value=provider),patch('plan_overlays.load_effective',return_value=self.plan):
            require(integration_scope.scope(self.state,self.repo,7)==self.slice['expected_files'],
                    'integration adapter refused modern debate')
        self.replay_provider=provider
        self.artifact(self.packet,self.producer.agreements/'S1/agreement.md')

    def dry_run(self,packet):
        # Only the external OS/model launch is scheduled. The actual shell
        # producer does git checkout, census, classification and receipt writes.
        response=self.work/'scope-response.json';response.write_text(json.dumps(dict(version=2,complete=True,blockers=[],findings=[],notes=[])))
        timeout=self.bin/'timeout'
        timeout.write_text('''#!/usr/bin/python3
import os,subprocess,sys
args=sys.argv[1:]
if any(x.endswith('/isolate.py') for x in args):
 out=args[args.index('-o')+1]
 result=subprocess.run(['codex','fixture-dryrun'],capture_output=True,text=True)
 if result.returncode:sys.exit(result.returncode)
 open(out,'w').write(result.stdout);sys.exit(0)
os.execv('/usr/bin/timeout',['timeout',*args])
''');timeout.chmod(0o755)
        try:self.command(['bash',TREE/'sup/packet-dryrun.sh',packet],env=dict(self.env,E2E_MODEL_RESPONSE=str(response)))
        finally:timeout.unlink()

    def receipt(self):
        path=self.state/'packet-ok'/self.digest
        from packet_receipt import load
        row=load(self.state,self.digest,self.packet.read_text())
        require(row['report']['verdict']=='SCOPE_OK' and row['complete'],'producer receipt differs')
        self.artifact(path,self.state/'packet-dryrun'/self.digest)

    def legacy_scope(self):
        from packet_scope import parse_expected
        raw='TASK_CODE: LEGACY\n**EXPECTED_FILES:** ["docs/unrelated.md"]\n'
        path=self.state/'dedicated-queue/legacy.md';path.parent.mkdir();path.write_text(raw)
        try:
            paths,bad=parse_expected(raw.splitlines())
            chosen=PN.evaluate(self.plan,[],self.penv)
            evidence=self.work/'legacy-chooser.json';evidence.write_text(json.dumps(chosen,indent=2))
            self.artifact(path,evidence)
            require(paths==['docs/unrelated.md'] and not bad and chosen['result']=='ADMIT',chosen)
            path.write_text('TASK_CODE: LEGACY\n**EXPECTED_FILES:** docs/unrelated.md or another file\n')
            malformed=PN.evaluate(self.plan,[],self.penv)
            require(malformed['result']=='ADMIT' and malformed['quarantined_queue'],malformed)
            require(list(self.state.glob('ALERTS-queue-packet-*.json')),'missing packet quarantine alert')
            path.write_text('TASK_CODE: LEGACY\nEXPECTED_FILES: '+json.dumps(self.slice['expected_files'])+'\n')
            overlapping=PN.evaluate(self.plan,[],self.penv)
            require(overlapping['result']!='ADMIT' and 'queued task LEGACY' in json.dumps(overlapping),overlapping)
        finally:
            # Explicit fixture migration/removal, never a waived unknown scope.
            path.unlink()

    def queue_receipt(self):
        # Real shell, readiness and chooser consume the same production receipt.
        pilot=self.root/'queue-pilot';pilot.mkdir();(pilot/'sup').symlink_to(TREE/'sup')
        (pilot/'baloot-state').symlink_to(self.state)
        overlap=self.work/'overlap-transport/overlapcheck.py';overlap.parent.mkdir()
        overlap.write_text('print("RESULT: CLEAR (complete fixture census)")\n')
        script=(TREE/'sup/queue-gate.sh').read_text().replace('/home/khalid/work/baloot-autopilot3',str(pilot)).replace('/home/khalid/work/baloot-platform',str(self.repo)).replace('/home/khalid/work/codex-tasks/devtools/overlapcheck.py',str(overlap))
        gate=self.work/'queue-gate.sh';gate.write_text(script)
        path=self.state/'packet-ok'/self.digest;raw=path.read_bytes();row=json.loads(raw)
        observations=[]
        variants={'multiline':json.dumps(row,indent=2),'empty':'','malformed':'{} trailing',
                  'wrong-hash':json.dumps(dict(row,packet_sha256='0'*64)),
                  'wrong-base':json.dumps(dict(row,base='0'*40)),
                  'incomplete':json.dumps(dict(row,complete=False)),
                  'stale-report':json.dumps(dict(row,report_sha256='0'*64)),
                  'override-without-proof':json.dumps(dict(row,report=None,report_sha256=None))}
        try:
            for variant,body in variants.items():
                path.write_text(body)
                with patch.dict(os.environ,CODEX_TASKS_DEVTOOLS=str(overlap.parent),PILOT_REPO=str(self.repo)):
                    facts=queue_readiness.observe(self.packet,self.state)
                shell=self.command(['bash',gate,self.packet],check=False)
                chosen=PN.evaluate(self.plan,[],self.penv)
                good=variant=='multiline'
                require(facts['ready']==good,(variant,facts))
                require(shell.returncode==(0 if good else 1),(variant,shell.stdout,shell.stderr))
                require((chosen['result']=='ADMIT')==good,(variant,chosen))
                observations.append(dict(variant=variant,readiness=facts,shell_rc=shell.returncode,chooser=chosen['result']))
        finally:path.write_bytes(raw)
        # Retry receipts bind original bytes; all scheduling checks see effective
        # fields. Assert the actual shell->receipt process boundary as well.
        from packet_retry import envelope
        from plan_inputs import quarantine_alerts
        original=self.packet.read_bytes()
        retry=self.state/'priority-queue/retry.md';retry.parent.mkdir(exist_ok=True)
        candidate=original.splitlines(keepends=True)
        candidate.insert(1,b'REQUEUED: 1\n')
        retry.write_bytes(envelope(self.state,b''.join(candidate),original))
        checker=self.work/'receipt-boundary.py'
        checker.write_text('import hashlib,runpy,sys\nfrom pathlib import Path\n'
            'sys.path.insert(0,'+repr(str(TREE/'sup'))+')\n'
            'assert hashlib.sha256(Path(sys.argv[4]).read_bytes()).hexdigest()==sys.argv[3], "receipt must consume original bytes"\n'
            'runpy.run_path('+repr(str(TREE/'sup/packet_receipt.py'))+',run_name="__main__")\n')
        retry_gate=self.work/'retry-gate.sh'
        retry_gate.write_text(script.replace('"$D/sup/packet_receipt.py"',str(checker)))
        with patch.dict(os.environ,CODEX_TASKS_DEVTOOLS=str(overlap.parent),PILOT_REPO=str(self.repo)):
            require(queue_readiness.observe(retry,self.state)['ready'],'retry readiness held')
        result=self.command(['bash',retry_gate,retry],check=False)
        require(result.returncode==0,(result.stdout,result.stderr))
        retry.unlink()
        invalid=b'TASK_CODE: BAD\nEXPECTED_FILES: choose a file\n'
        retry.write_bytes(envelope(self.state,invalid.splitlines(keepends=True)[0]+b'REQUEUED: 1\n'+b''.join(invalid.splitlines(keepends=True)[1:]),invalid))
        before=set(self.state.glob('ALERTS-queue-packet-*.json'))
        for _ in range(2):
            result=self.command(['bash',gate,retry],check=False)
            require(result.returncode==1,'malformed retry ran')
        alerts=set(self.state.glob('ALERTS-queue-packet-*.json'))-before
        require(len(alerts)==1,'retry alert identity changed with temp path')
        alert=alerts.pop();require(json.loads(alert.read_text())['packet']=='priority-queue/retry.md','retry alert lost source identity')
        retry.unlink();PN.evaluate(self.plan,[],self.penv)
        require(json.loads(alert.read_text())['status']=='RESOLVED','removed retry alert stayed active')
        require(not quarantine_alerts(self.state),'queue alert still active')
        self.artifact(retry_gate,checker,alert)
        observation=self.work/'queue-consumers.json';observation.write_text(json.dumps(observations,indent=2))
        self.artifact(self.packet,path,observation)

    def admit(self):
        chosen=PN.evaluate(self.plan,[],self.penv)
        require(chosen['result']=='ADMIT',chosen)
        PN.publish_admission(self.work,chosen['slice'],self.penv)
        require((self.work/'task-packet.md').read_bytes()==self.packet.read_bytes(),'packet changed in handoff')
        require((self.work/'chosen-item.txt').read_text().splitlines()[0]=='S1','wrong chosen identity')
        self.lease=task_custody.reserve(self.state,self.packet.read_text(),'khalidWorks',os.getpid())
        self.artifact(self.work/'task-packet.md',self.work/'chosen-item.txt',self.state/'task-leases/S1.json',self.state/'plan-admissions.jsonl')

    def sync(self):
        from sup.tests.sync_landing_smoke import smoke
        smoke(TREE,Path(os.environ['PILOT_TEST_TOOLS_ROOT']),self.root/'sync-bootstrap')
        self.artifact(self.root/'sync-bootstrap/sync-smoke.json')
        import decision_inventory
        # These exact authoritative bytes cross a transport stub; reconciliation
        # remains the production consumer, including absence/deletion semantics.
        snapshot=decision_inventory.snapshot(self.state)
        raw=json.dumps(snapshot)
        decision_inventory.reconcile(self.worker,json.loads(raw))
        source=self.state/'task-leases/S1.json'
        replica=self.worker/'task-leases/S1.json'
        # Task custody is not a decision-inventory member; worker receives it via
        # the state-generation archive in the real deployment. Retain transport
        # bytes explicitly for the two-host exclusivity check below.
        shutil.copytree(self.state/'task-leases',self.worker/'task-leases',dirs_exist_ok=True)
        require(replica.read_bytes()==source.read_bytes(),'two-host lease handoff differs')
        try:task_custody.reserve(self.worker,self.packet.read_text(),'sknana',os.getpid())
        except ValueError:pass
        else:raise AssertionError('worker duplicated task custody')
        self.artifact(source,replica)

    def shell(self,script,*,env=None,check=True):
        pre='''set -euo pipefail
D="$PILOT_ROOT"; S="$BALOOT_STATE"; W="$E2E_WORK"; R=Khalid9814/baloot-platform
LA_TC=S1; LA_ARCH="$E2E_ARCHIVE"; LA_NEW=""; fixpr=""; adopt=""; ISOLATION_FLOW=prep-implementation
log(){ echo "$*" >> "$S/events"; }
'''
        return self.command(['bash','-c',pre+script],env=dict(self.env,E2E_WORK=str(self.work),E2E_ARCHIVE=str(self.root/'archive'),**(env or {})),check=check)

    def phase_a(self):
        self.git('checkout','-qb','codex/s1')
        (self.repo/'.autopilot').mkdir()
        shutil.copy2(self.work/'task-packet.md',self.repo/'.autopilot/task-packet.md')
        self.admission=self.repo/'.autopilot/S1-libadmit.md'
        self.admission.write_text('LIBRARY_ADMISSION: fixture documents | Python@3.12 | pathlib.Path | installed docs | docs/x.md\n')
        (self.root/'archive/S1').mkdir(parents=True)
        shutil.copy2(self.admission,self.root/'archive/S1/latest.md')
        (self.work/'writer.md').write_text('Implement the approved documentation change.\n')
        response=self.work/'phase-a-response.json'
        response.write_text(json.dumps(dict(verdict='ADMITTED',paths=[],admission_sha256=sha(self.admission.read_bytes()),reason='Existing admission covers the writer')))
        code='\n'.join(function(n) for n in ('phase_a_identity','la_get','writer_admission_before','writer_admission_recover','writer_admission_after'))+'''
claim_fence(){ return 0; }
codex_run(){ codex fixture-phase-a > "$3"; }
writer_admission_before "$PILOT_REPO" "$W/writer.md"
writer_admission_after
'''
        self.shell(code,env=dict(E2E_MODEL_RESPONSE=str(response)))
        receipt=json.loads((self.work/'writer-admission.out').read_text())
        require(receipt['admission_sha256']==sha(self.admission.read_bytes()) and not (self.repo/'.autopilot/round-verdict.json').exists(),'phase A wrote repair verdict or lost archive binding')
        self.artifact(self.admission,self.work/'writer-admission.out',self.work/'libadmit-frozen.md')

    def writer(self):
        response=self.work/'writer-response.json'
        response.write_text(json.dumps(dict(verdict='CHANGED',paths=['docs/x.md'],reason='Implemented the approved fixture documentation')))
        self.command(['codex','fixture-writer'],env=dict(self.env,E2E_MODEL_RESPONSE=str(response)))
        (self.repo/'docs/x.md').write_text('base\nApproved fixture documentation.\n')
        shutil.copy2(response,self.repo/'.autopilot/round-verdict.json')
        (self.repo/'.autopilot/pr-title.txt').write_text('docs: fixture work (S1)\n')
        (self.repo/'.autopilot/pr-body.md').write_text('(S1)\n'+self.admission.read_text())
        self.git('add','docs/x.md');self.git('commit','-qm','docs: implement fixture (S1)')
        self.head=self.git('rev-parse','HEAD')
        code=function('writer_admission_after')+'\nwriter_admission_after\n'+function('fix_verdict')+'\nfix_verdict .autopilot/round-verdict.json\n'
        result=self.shell(code)
        require(result.stdout.strip()=='CHANGED','real verdict consumer did not classify writer')
        self.artifact(self.repo/'.autopilot/round-verdict.json',self.repo/'.autopilot/pr-body.md')

    def frozen_body(self):
        # Known repair path: actual writer's proposed replacement body omits
        # frozen entries. Feed it to the production deterministic consumer.
        bad=self.repo/'.autopilot/pr-body-update.md';bad.write_text('(S1)\n')
        current=self.repo/'.autopilot/pr-body-current.md';current.write_text('(S1)\n'+self.admission.read_text())
        used=self.work/'selfcheck-repair-used';used.touch()
        code='\n'.join(function(n) for n in ('nochange_snapshot_tree','author_selfcheck_key','author_selfcheck_once','author_selfcheck'))+'''
publication_gate(){ python3 scripts/file-size.py; }
claim_fence(){ [ -f "$S/task-leases/S1.json" ]; }
lease_publish(){ "$@"; }
author_selfcheck 7
'''
        try:
            result=self.shell(code,check=False)
            log=self.work/'selfcheck.log'
            self.artifact(bad,self.admission,log)
            if result.returncode and 'LIBRARY_ADMISSION missing or not repeated' in log.read_text():
                raise ExpectedDefect('real prep replacement-body handoff omits frozen admission and refuses after the spent repair opportunity')
            require(result.returncode==0,result.stdout+result.stderr)
            require(self.admission.read_text().strip() in bad.read_text(),'successful handoff lost frozen entries')
        finally:
            bad.unlink(missing_ok=True);current.unlink(missing_ok=True);used.unlink(missing_ok=True)

    def local_gate(self):
        body=self.repo/'.autopilot/pr-body.md'
        self.command(['python3',TREE/'sup/author_selfcheck.py',self.repo,self.packet,body,self.admission,self.work/'absent-guidance'])
        result=self.command(['python3','scripts/file-size.py'])
        log=self.work/'gate.log';log.write_text('python3 scripts/file-size.py rc=0\n'+result.stdout)
        # The tiny gate command is the external executor boundary. Its complete
        # manifest is validated by record-gate-pass before any publication.
        from sup.tests.gate_manifest_fixture import write as gate_manifest
        gate_manifest(log,self.head)
        self.command(['python3',TREE/'sup/record-gate-pass.py','--state',self.state,'--head',self.head,'--branch','codex/s1','--log',log,'--mode','heavy'])
        self.artifact(log,Path(str(log)+'.manifest.json'),self.state/'heavy-gate-pass.tsv')

    def push(self):
        # Use prep's actual guarded push function. Only app-sized gate execution
        # and remote observation are injected, with the exact current SHA.
        functions='\n'.join(function(n) for n in ('publication_gate','published_head_matches','ensure_draft','gpush'))
        code=functions+'''
fixpr=""; adopt=""; newpr=""; br=codex/s1; TASK_BASE_BRANCH=main
setup_tree(){ return 0; }
author_selfcheck(){ python3 "$D/sup/author_selfcheck.py" "$PILOT_REPO" "$W/task-packet.md" .autopilot/pr-body.md .autopilot/S1-libadmit.md "$W/absent-guidance"; }
local_gate(){ python3 scripts/file-size.py; }
record_gate_pass(){ return 0; }
claim_fence(){ [ -f "$S/task-leases/S1.json" ]; }
lease_publish(){ "$@"; }
gpush -q -u origin HEAD
'''
        self.shell(code)
        remote=self.command(['git','--git-dir',self.root/'origin.git','rev-parse','refs/heads/codex/s1']).stdout.strip()
        require(remote==self.head,'guarded push published a different head')
        record=self.work/'published-head';record.write_text(remote+'\n');self.artifact(record)

    def pr_create(self):
        provider=self.replay_provider;provider.open_prs=[];provider.merged=[]
        from sup.tests.plan_receipt_fixture import Qualification
        approved=dict(self.plan,enforcement_status='VERIFIED',authority=dict(status='APPROVED fixture'))
        q=Qualification(self.root/'recovery-qualification',json.dumps(approved).encode())
        receipt=q.write(q.tasks/'plan-enforcement-receipt.md')
        # Substitute immutable fixture authority and external transports. The
        # real executable/receipt/owner-chain verifiers now run during recovery.
        with q.activate(ap.chooser()),patch.object(Provider,'__init__',lambda obj,*args:obj.__dict__.update(provider.__dict__)),patch('plan_overlays.load_effective',return_value=q.plan):
            task_custody.initial_authority(self.state,self.repo,dict(task_code='S1',values=dict(TASK_WORK_BRANCH='codex/s1')))
            run=self.root/'baloot-runs/prep1.recovery';run.mkdir(parents=True)
            shutil.copytree(self.repo,run/'repo')
            task_custody.update(self.state,'S1',self.lease['generation'],run=str(run),branch='codex/s1',phase='branching')
            values={k:'' for k in task_custody.INITIAL_FIELDS}
            values.update(W=str(run),SLOT='1',PLAN_NEXT='S1',TASK_BASE_BRANCH='main',TASK_WORK_BRANCH='codex/s1',
                          TASK_LEASE_RECORD=json.dumps(self.lease),LA_EPOCH='1')
            job=task_custody.initial_save(self.state,values)
            (job.parent/'00-corrupt.json').write_text('{broken')
            resumed=task_custody.initial_next(self.state,1)
            require(str(run) in resumed and 'LA_EPOCH=1' in resumed,'corrupt job prevented exact recovery of valid job')
            self.artifact(job,self.state/'ESCALATE-initial-00-corrupt.json')
            receipt.write_text('{}')
            try:task_custody.initial_authority(self.state,self.repo,dict(task_code='S1',values=dict(TASK_WORK_BRANCH='codex/s1')))
            except ValueError as error:require('plan no longer executable' in str(error),'wrong executability refusal')
            else:raise AssertionError('recovery accepted invalid enforcement receipt')
            q.write(receipt)
            blocked=dict(self.slice,owner_gate=True,owner_gate_item='OWNER-PENDING')
            plan=dict(q.plan,slices=[blocked,dict(slice_id='OWNER-PENDING',kind='OWNER',order=2)])
            with patch('plan_overlays.load_effective',return_value=plan):
                try:task_custody.initial_authority(self.state,self.repo,dict(task_code='S1'))
                except ValueError as error:require('owner_gate_item' in str(error),'wrong recovery refusal')
                else:raise AssertionError('recovery skipped pending owner authority')
        self.artifact(receipt,q.tasks/'owner-answers.chain.tsv',q.checkpoint)
        source=read_prep((TREE/'prep.sh'))
        start=source.index('url=""\nfor try in 1 2 3; do')
        end=source.index('\nnewpr=${url##*/};',start)
        # Execute the entire production creation/reconciliation loop.
        result=self.shell(function('initial_pr_matches')+'\nTASK_BASE_BRANCH=main; PRIO_LABEL=""\n'+source[start:end]+'\nprintf "%s\\n" "$url" > "$W/pr-url"\n')
        data=self.db();pr=data['pr']
        require(data['created'] and pr['head']['sha']==self.head and pr['head']['ref']=='codex/s1','PR binding differs')
        require(pr['draft'] and set(pr['labels'])=={'autopilot','autopilot:preparing'} and '(S1)' in pr['body'],'PR handoff differs')
        task_custody.update(self.state,'S1',self.lease['generation'],pr=7,phase='bound')
        # Hand the real local-gate transcript through the primary evidence
        # producer/consumer contract, rather than inventing a preparation row.
        from primary_evidence import collection,seal,verify
        evidence=self.state/'evidence-7.md';shutil.copy2(self.work/'gate.log',evidence)
        collection(evidence,7,self.head,'begin');seal(evidence,7,self.head,self.work.name)
        require(verify(evidence,7,self.head),'prep evidence is not producer/head bound')
        collection(evidence,7,self.head,'done')
        self.artifact(self.root/'github.json',self.work/'pr-url',self.state/'task-leases/S1.json',evidence,Path(str(evidence)+'.identity.json'),self.state/'primary-evidence-collection-7.json')

    def review(self):
        data=self.db();pr=data['pr']
        person=lambda agent,instance:dict(agent=agent,model=agent+'-fixture',instance=instance)
        value=dict(pr=7,head=self.head,slice_id='S1',objective=self.slice['objective'],finding_sha256='c'*64,
                   author=person('Codex','author'),author_assessment=dict(complete=True,head=self.head,assessment_text='Author verified exact packet scope, errors and tests.',authored_by='fixture',scope=['docs/x.md']),decisions=[])
        def post(obj,cid):
            url='https://github.com/Khalid9814/baloot-platform/pull/7#issuecomment-'+str(cid)
            raw=json.dumps(obj);data['comments'][url]=dict(id=cid,html_url=url,issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/7',created_at='2026-11-11T00:00:00Z',updated_at='2026-11-11T00:00:00Z',user=dict(login='fixture'),body=raw)
            return dict(published_url=url,published_sha256=sha(raw.encode()),comment_id=cid,updated_at='2026-11-11T00:00:00Z')
        for cid,agent in ((101,'Claude'),(102,'Codex')):
            ref=post(dict(kind='pilot-merge-decision',pr=7,slice_id='S1',objective=self.slice['objective'],head=self.head,verdict='PASS',model=agent),cid);value['decisions'].append(dict(ref,model=agent))
        value['independent_review']=post(dict(head=self.head,slice_id='S1',objective=self.slice['objective'],sha256='c'*64,outcome='PASS',reviewer=person('Claude','reviewer')),103)
        # Bind the exact upstream agreement bytes as published source evidence.
        upstream=(self.producer.agreements/'S1/agreement.md').read_text()
        value['agreement']=dict(url=pa.document(self.producer.agreements/'S1/agreement.md')[0]['posted_comment_url'],sha256=sha(upstream.encode()))
        pr['body']+='\nMERGE_ASSESSMENT: '+json.dumps(value)+'\n'
        from sup.tests import review_fixture
        c=dict(id=18,created_at='2026-11-11T00:00:00Z',updated_at='2026-11-11T00:00:00Z',body='Claude review PASS at head '+self.head)
        def api(endpoint,pages=False):
            if endpoint=='pulls/7':return pr
            if endpoint.startswith('pulls/7/comments'):return []
            if endpoint.startswith('issues/7/comments'):return list(data['comments'].values())+[c]
            if endpoint.startswith('issues/comments/'):
                return next(row for row in data['comments'].values() if str(row['id'])==endpoint.split('/')[-1])
            raise ValueError(endpoint)
        review_fixture.install(self.state,c,7,self.head,metadata=pr,api=api,context='CI (pull_request) / quality')
        data['comments'][c['html_url']]=c
        (self.state/'sup-reviewed').write_text(f'7 {self.head} patch {c["html_url"]} 18 {c["updated_at"]}\n')
        self.save_db(data)
        self.artifact(self.root/'github.json',self.state/'sup-reviewed',self.state/'review-publications/18.json')

    def ci(self):
        data=self.db();stamp='2026-11-11T00:00:00Z'
        from sup.tests import ci_fixture
        ci_fixture.install(self.state,self.head,context='CI (pull_request) / quality')
        data['runs']=[dict(id=1,workflow_id=10,event='pull_request',created_at=stamp,status='completed',conclusion='success',name='CI',html_url='https://fixture.invalid/run/1',run_attempt=1)]
        names=['quality']+['large-output-'+str(i) for i in range(2300)]
        data['checks']=[dict(id=100+i,name=n,status='completed',conclusion='success',app=dict(id=7,slug='github-actions'),head_sha=self.head,check_suite=dict(id=30,head_sha=self.head),output=dict(summary='padding '*100)) for i,n in enumerate(names)]
        data['jobs']=[dict(id=100+i,name=n,run_id=1,run_attempt=1,status='completed',conclusion='success',html_url='https://fixture.invalid/job/'+str(i),check_run_url='https://fixture.invalid/check/'+str(100+i),started_at=stamp,completed_at=stamp,steps=[dict(name='Run focused tests',status='completed',conclusion='success',started_at=stamp)]) for i,n in enumerate(names)]
        self.save_db(data)
        self.command(['gh','pr','ready','7'])
        result=self.command(['bash',TREE/'sup/checks-judge.sh',self.head])
        self.checks=self.work/'checks-current.tsv';self.checks.write_text(result.stdout)
        require(len(json.dumps(data['checks']))>200000 and self.checks.stat().st_size>1048576,'transport fixture below regression boundary')
        from merge_slot import required_green
        require(required_green(result.stdout,data['required'],state=self.state,head=self.head,pr=7),'object/app-bound CI rejected')
        wrong=[dict(context='quality',integration_id=999)]
        require(not required_green(result.stdout,wrong,state=self.state,head=self.head,pr=7),'wrong app authorized')
        self.artifact(self.checks,self.state/f'ci-contract-7-{self.head}.json',self.state/f'ready-head-7-{self.head}.json')

    def slot_objects(self):
        source=read_baloot(TREE/'baloot.sh');start=source.index('slot_checks() {');end=source.index('\n}\n',start)+3
        code=source[start:end]+'\npr=7; slot_checks "$E2E_HEAD" "$E2E_REQUIRED"\n'
        data=self.db();saved=json.loads(json.dumps(data))
        variants=[['quality'],[dict(context='quality')],[dict(context='quality',integration_id=None)],saved['required']]
        try:
            for required in variants:
                self.save_db(dict(saved,required=required))
                result=self.shell(code,env=dict(E2E_HEAD=self.head,E2E_REQUIRED=json.dumps(required)),check=False)
                require(result.returncode==0 and result.stdout.strip().endswith('true'),result.stderr+result.stdout)
            for variant in ('wrong-app','red','pending','malformed','bad-required'):
                row=json.loads(json.dumps(saved));required=row['required']
                if variant=='wrong-app':required=[dict(context='quality',integration_id=999)]
                elif variant=='red':row['jobs'][0]['conclusion']='failure'
                elif variant=='pending':row['runs'][0]['status']='in_progress'
                elif variant=='malformed':row['checks']='truncated'
                else:required=[dict(context='quality',integration_id=True)]
                self.save_db(row)
                result=self.shell(code,env=dict(E2E_HEAD=self.head,E2E_REQUIRED=json.dumps(required),BALOOT_CHECKS_CACHE=str(self.root/('slot-cache-'+variant))),check=False)
                if variant in ('malformed','bad-required'):require(result.returncode==2,(variant,result.stdout,result.stderr))
                else:require(result.returncode==0 and result.stdout.strip().endswith('false'),(variant,result.stdout,result.stderr))
        finally:self.save_db(saved)
        self.artifact(self.work/'checks-current.tsv')

    def transport_consumers(self):
        # Execute the unchanged assertions from selftest, at sizes beyond both
        # execve's single-argument limit and a pipe buffer. The historical REST
        # stub is strict and separate from the task's mutable GitHub database.
        text=(TREE/'sup/selftest.sh').read_text()
        start=text.index('out=$(bash "$A/sup/checks-judge.sh" 6ee310')
        end=text.index('# 3. review verdict',start)
        script='set -uo pipefail\nA="$PILOT_TREE"; R=fixture/repo; fail=0\nok(){ :; }; bad(){ echo "$*" >&2; fail=$((fail+1)); }\n'+text[start:end]+'\n[ "$fail" = 0 ]\n'
        env=dict(self.env,PATH=str(TREE/'sup/tests/e2e/bin')+':'+self.env['PATH'],E2E_CHECK_COUNT='2300',BALOOT_CHECKS_CACHE=str(self.root/'historical-cache'))
        self.command(['bash','-c',script],env=env)
        data=self.db();saved=json.loads(json.dumps(data))
        from merge_slot import required_green
        try:
            for variant in ('red','pending','malformed','command-failure'):
                row=json.loads(json.dumps(saved))
                if variant=='red':row['jobs'][0]['conclusion']='failure'
                elif variant=='pending':row['runs'][0]['status']='in_progress'
                elif variant=='malformed':row['checks']='truncated'
                self.save_db(row)
                env=dict(self.env,BALOOT_CHECKS_CACHE=str(self.root/('negative-cache-'+variant)),E2E_FAIL_ENDPOINT='check-runs' if variant=='command-failure' else '')
                result=self.command(['bash',TREE/'sup/checks-judge.sh',self.head],env=env,check=False)
                if variant in ('malformed','command-failure'):require(result.returncode==2,variant+' became green')
                else:require(result.returncode==0 and not required_green(result.stdout,row['required'],state=self.state,head=self.head,pr=7),variant+' authorized a merge')
        finally:self.save_db(saved)
        self.artifact(self.checks,self.root/'gh.jsonl')

    def merge_record(self):
        import merge_record
        # The caller supplies a fixture plan, rather than the fixed live v53
        # installation. Writer and subsequent Completion checks remain real.
        merge_record.write_record(self.state,7,self.head,self.repo,self.args.plan)
        require('MERGE_RECORD:' in self.db()['pr']['body'],'record was not read back into PR body')
        record=self.state/'merge-records'/f'7-{self.head}.json'
        require(json.loads(record.read_text())['agreement']['sha256']==sha((self.producer.agreements/'S1/agreement.md').read_bytes()),'merge record dropped upstream agreement')
        self.artifact(record,record.with_suffix('.published.json'))

    def engine(self,merged=False):
        from plan_completion import Completion
        pr=self.db()['pr']
        p=Provider(self.plan,self.state,self.repo,merged=[pr] if merged else [],open_prs=[] if merged else [pr])
        p.owner=self.inputs.owner
        p.agreements=self.producer.agreements
        return Completion(self.plan,[],p)

    def merge_slot(self):
        import merge_enforcement
        engine=self.engine()
        require(engine.merge_ready(7),'real modern-task merge_ready refused: '+str(engine.problems))
        merge_enforcement.candidate(self.repo,self.state,7)
        source=read_baloot(TREE/'baloot.sh')
        def shell_function(name):
            start=source.index(name+'() {');return source[start:source.index('\n}\n',start)+3]
        # The external GitHub squash boundary executes real local Git.
        self.git('checkout','-q','main');self.git('merge','--squash','codex/s1');self.git('commit','-qm','fixture squash (S1)');self.merge_sha=self.git('rev-parse','HEAD');self.git('checkout','-q','codex/s1')
        data=self.db();data['merge_sha']=self.merge_sha;self.save_db(data)
        start=source.index('  if (\n    flock -x 7',source.index('# Final guard refreshes'))
        end=source.index('\n    log "PR #$pr merge requested"',start)
        code=shell_function('slot_merge_intent')+'\n'+shell_function('slot_merge_record')+'''
slot_merge_reconcile(){ return 91; }
pr=7; GATE_SHA="$E2E_HEAD"
'''+source[start:end]+'\nelse exit 92; fi\n'
        self.shell(code,env=dict(E2E_HEAD=self.head))
        self.git('push','-q','origin','main');self.git('fetch','-q','origin','main')
        require(self.db()['merges']==1 and self.db()['pr']['merged'],'merge publication missing')
        require((self.state/'slot-merged-heads').read_text().split()==[self.merge_sha,'7',self.head],'journal head/merge mismatch')
        require(not (self.state/'slot-merge-intent-7.json').exists(),'intent not closed')
        self.artifact(self.state/'slot-merged-heads',self.work/'merge-response.json',self.root/'github.json')

    def postmerge(self):
        # The real custody reconciliation consumes the fake authoritative closed
        # PR. Simulate a dead prior worker, retaining its exact generation.
        from claim_identity import dead
        row=json.loads((self.state/'task-leases/S1.json').read_text())
        row['identity']['pid']=2147483647
        (self.state/'task-leases/S1.json').write_text(json.dumps(row))
        require(task_custody.reconcile(self.state,'S1',lambda _:None),'terminal lease did not close')
        closed=json.loads((self.state/'task-leases/S1.json').read_text())
        require(closed['terminal']=='merged' and closed['phase']=='released','lease terminal differs')
        self.penv.merged_titles=[(7,'docs: fixture work (S1)')];self.penv.merged_number=lambda n:n==7
        engine=self.engine(merged=True)
        require(engine.done('S1'),'strict postmerge completion refused: '+str(engine.problems))
        self.penv.completion=engine
        self.plan['execution_policy']['completion_records']=True
        out=PN.evaluate(self.plan,[],self.penv)
        require(out.get('slice_id')=='NEXT' or out.get('slice',{}).get('slice_id')=='NEXT',out)
        require(any(r['slice_id']=='NEXT' for r in out['packet_requests']),'dependent next slice not released')
        self.artifact(self.state/'task-leases/S1.json')

    def owner(self):
        # Existing fixture supplies a synthetic owner chain and Telegram wire
        # transport. Run its canonical-question -> tap -> real prep verifier
        # assertion, retaining the exact application/echo receipts.
        from sup.tests.test_owner_telegram import Telegram
        t=Telegram();t.setUp();self.stack.callback(t.doCleanups)
        t.test_scope_applies_through_real_prep_verifier_before_unhold()
        self.artifact(t.state/'owner-scope-1726',t.state/'owner-telegram.audit.jsonl',t.root/'chain.tsv.checkpoint.json')
        continued=Telegram();continued.setUp();self.stack.callback(continued.doCleanups)
        continued.test_continue_canonical_accept_uses_real_verifier_and_central_lifecycle()
        self.artifact(continued.state/'owner-continue-1726',continued.state/'pr-lifecycle-1726.json',continued.state/'owner-telegram.audit.jsonl')

    def finish(self):
        result=dict(version=1,candidate=str(TREE),seconds=time.monotonic()-self.started,seams=self.rows)
        output=Path(os.environ['PILOT_TEST_ROOT'])/'e2e-report.json';output.write_text(json.dumps(result,indent=2)+'\n')
        self.stack.close()
        return 0 if all(row['status'] in ('PASS','EXPECTED_FAIL') for row in self.rows) else 1


def main():
    from landing import check_unit_launchers,check_runtime_entries
    check_unit_launchers(TREE/'units')
    check_runtime_entries(TREE)
    s=Scenario()
    seams=(('fixture-and-egress',s.foundation),('plan-slice-plan-next',s.plan_next),('plan-remedy',s.remedy),
       ('agreement-inputs',s.agreement_inputs),('debate-two-round-adopt',s.debate),('assent-finalization',s.assent),
       ('replay-verification',s.replay),('dry-run-receipt',s.receipt),('legacy-queue-scope',s.legacy_scope),
       ('queue-receipt',s.queue_receipt),('plan-admission-handoff',s.admit),('two-host-sync',s.sync),
       ('phase-a-admission',s.phase_a),('writer-round-verdict',s.writer),('writer-frozen-admission',s.frozen_body),
       ('local-gate',s.local_gate),('guarded-push-publication',s.push),('pr-creation-prep-evidence',s.pr_create),
       ('independent-review',s.review),('ci-judge-large-object-checks',s.ci),('transport-consumer-negatives',s.transport_consumers),('slot-required-objects',s.slot_objects),
       ('merge-record',s.merge_record),('merge-slot-publication',s.merge_slot),('postmerge-close-next-slice',s.postmerge),
       ('owner-question-tap-apply-release',s.owner))
    for name,action in seams:s.seam(name,action)
    return s.finish()


if __name__=='__main__':sys.exit(main())
