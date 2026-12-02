"""Cross-row execution regressions; private worktrees and fake commands only."""
from sup.tests.support.prep_source import read_prep
import contextlib, importlib.util, io, json, os
from pathlib import Path
import subprocess, sys, tempfile, unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
TOOLS=Path(os.environ.get('PILOT_TEST_TOOLS_ROOT','/home/khalid/work/devtools4-wt'))/'devtools'
sys.path[:0]=[str(TOOLS),str(ROOT/'sup')]
def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);sys.modules[name]=m;spec.loader.exec_module(m);return m
g=module('c1_execution_gate',TOOLS/'gate.py')
class Execution(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.repo=self.root/'repo';self.repo.mkdir()
        for args in [('init','-q'),('config','user.name','Fixture'),('config','user.email','fixture@example.invalid')]:self.git(*args)
        (self.repo/'source').write_text('original');self.git('add','.');self.git('commit','-qm','fixture');self.head=self.git('rev-parse','HEAD')
    def git(self,*args):return subprocess.run(['git',*args],cwd=self.repo,capture_output=True,text=True,check=True).stdout.strip()
    def snapshot_claim(self, state, host='khalidWorks', pid=None, boot=None, created=None):
        import claim_snapshot
        import decision_inventory

        state = Path(state)
        pid = pid or os.getpid()
        boot = boot or Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        created = created or __import__('psutil').Process(pid).create_time()
        generation = 'a' * 32
        lock = state / 'claimlock-42'
        lock.mkdir()
        (lock / 'holder').write_text(f'{host} {pid}\n')
        (lock / 'generation').write_text(generation + '\n')
        (lock / 'purpose').write_text('repair\n')
        identity = dict(pid=pid, boot=boot, created=created)
        (lock / 'identity.json').write_text(json.dumps(identity))
        decision_inventory.publish_current(state)
        holder = dict(host=host, pid=pid, boot_id=boot, start_time=created,
                      claim_generation=generation)
        lease = claim_snapshot.acquire(state, 42, holder)
        return generation, lease['token']
    def test_G013_flutter_outputs_need_trusted_bytes(self):
        from gate_flutter_outputs import publish,validate
        (self.repo/'.git/info/exclude').write_text('.flutter-plugins-dependencies\n')
        mobile=self.repo/'apps/mobile';mobile.mkdir(parents=True);p=mobile/'.flutter-plugins-dependencies';p.write_text('{}')
        receipt=self.root/'flutter.json';publish(self.repo,receipt)
        with patch.dict(os.environ,BALOOT_FLUTTER_OUTPUTS=str(receipt)):
            self.assertEqual(g.input_identity(self.repo)[0],self.head)
            p.write_text('{"changed":true}')
            with self.assertRaises(ValueError):g.input_identity(self.repo)
    def test_G014_full_stream_preserves_assertions(self):
        script='print("x"*200000); print("not ok 1 - hidden assertion"); raise SystemExit(1)'
        with contextlib.redirect_stdout(io.StringIO()):r=g.run_spec(g.CommandSpec('fixture','fixture',argv=[sys.executable,'-c',script]),self.repo,self.root,1)
        self.assertGreater(len(r.full_output),200000)
        self.assertIn('hidden assertion',r.full_output)
    def test_G016_arbitrary_log_is_not_heavy_pass(self):
        m=module('c1_recorder',ROOT/'sup/record-gate-pass.py');state=self.root/'state';state.mkdir();log=self.root/'failed.log';log.write_text('FAIL assertion\n')
        with self.assertRaises(ValueError):m.record(state,self.head,'work',log,'heavy')
        self.assertFalse((state/'heavy-gate-pass.tsv').exists())
    def test_G009_central_stop_survives_marker(self):
        from pr_lifecycle import transact
        state=self.root/'state';state.mkdir()
        transact(state,42,'nochange',signature='one');row=transact(state,42,'nochange',signature='two')
        self.assertTrue(row['stopped']);(state/'owner-continue-42').touch()
        with self.assertRaises(ValueError):transact(state,42,'check')
    def test_G010_uncertain_remote_omission_retains_claim(self):
        from pr_lifecycle import remote_dead
        saved={'pid':123,'boot':'boot','created':1.0}
        self.assertFalse(remote_dead({'complete':True,'generated':0,'workers':[]},saved))
        self.assertFalse(remote_dead({'complete':True,'generated':__import__('time').time(),'workers':[]},saved))
    def test_G008_every_writer_has_shared_admission_boundary(self):
        text=read_prep((ROOT/'prep.sh'));start=text.index('codex_run() {');end=text.index('\n}',start);body=text[start:end]
        self.assertIn('writer_admission_before',body);self.assertIn('writer_admission_after',body)
        self.assertNotIn('Never create an evidence/admission file',(ROOT/'gate-summary.sh').read_text())
    def test_G010_full_qualified_death_recovers_and_old_generation_cannot_publish(self):
        import time
        from pr_lifecycle import remote_dead
        state=self.root/'state';state.mkdir();lease=state/'claimlock-42';lease.mkdir()
        saved=dict(pid=123,boot='old-boot',created=1.0,observed=time.time()-10)
        (lease/'holder').write_text('sknana 123\n');(lease/'identity.json').write_text(json.dumps(saved));(lease/'generation').write_text('b'*32)
        env=dict(os.environ,BALOOT_STATE=str(state))
        command=['bash',str(ROOT/'sup/claim.sh')]
        snap=dict(complete=True,generated=time.time(),boot='old-boot',processes={'123':1.0})
        (state/'sknana-working.json').write_text(json.dumps(snap))
        self.assertNotEqual(subprocess.run(command+['claim','42','khalidWorks',str(os.getpid())],env=env,capture_output=True).returncode,0)
        snap['generated']=time.time();snap['processes']={};(state/'sknana-working.json').write_text(json.dumps(snap))
        self.assertTrue(remote_dead(snap,saved))
        claim=subprocess.run(command+['claim','42','khalidWorks',str(os.getpid())],env=env,capture_output=True,text=True)
        self.assertEqual(claim.returncode,0,claim.stderr);generation=claim.stdout.strip();self.assertEqual(len(generation),32)
        self.assertNotEqual(subprocess.run(command+['check','42','sknana','123','b'*32],env=env,capture_output=True).returncode,0)
        self.assertEqual(subprocess.run(command+['check','42','khalidWorks',str(os.getpid()),generation],env=env,capture_output=True).returncode,0)
    def test_G009_claim_stop_and_verified_continuation_epoch(self):
        from pr_lifecycle import transact
        from sup.tests.owner_fixture import write
        state=self.root/'state';state.mkdir();transact(state,42,'nochange',signature='a');transact(state,42,'nochange',signature='b')
        env=dict(os.environ,BALOOT_STATE=str(state));command=['bash',str(ROOT/'sup/claim.sh'),'claim','42','khalidWorks',str(os.getpid())]
        self.assertNotEqual(subprocess.run(command,env=env,capture_output=True).returncode,0)
        (state/'fixcount-42').write_text('2')
        stamp='2026-11-12T10:00:00Z';question='Continue repairs for Khalid9814/baloot-platform #42 after checkpoint=2 for 2 additional rounds?'
        authority=write(self.root,f'- {stamp} OWNER chat CONTINUE Question: «{question}» Answer verbatim: «نعم»')
        grant=dict(operation='continue',repo='Khalid9814/baloot-platform',pr=42,checkpoint=2,allowance=2,evidence_url='ledger:'+stamp)
        (state/'owner-continue-42').write_text(json.dumps(grant))
        with patch.dict(os.environ,dict(authority,BALOOT_OWNER_LEDGER=authority['LEDGER'])):
            row=transact(state,42,'check');self.assertFalse(row['stopped']);self.assertEqual(row['epoch'],1)
            transact(state,42,'nochange',signature='a');transact(state,42,'nochange',signature='b')
            with self.assertRaises(ValueError):transact(state,42,'check') # Reusing the yes cannot restart another incident.
    def test_G014_complete_matching_assertion_is_only_exemption(self):
        import gate_speed as speed
        from gate_failures import tap_failures
        script="const {test}=require('node:test');const a=require('node:assert/strict');test('one',()=>a.equal(1,2));"
        with contextlib.redirect_stdout(io.StringIO()):executed=g.run_spec(g.CommandSpec('TAP','node fixture',argv=['node','--test-reporter=tap','-e',script]),self.repo,self.root,1)
        self.assertEqual(executed.exit_code,1)
        tap=executed.full_output
        failures=tap_failures(tap);self.assertTrue(failures)
        spec=g.CommandSpec('fixture','node fixture',cwd=self.repo);result=g.CommandResult(spec,1,1,tap,failures=failures)
        output=self.root/'baseline.json'
        with patch.dict(os.environ,BALOOT_GATE_BASELINE_OUT=str(output)):speed.write_baseline_out([result],self.head,self.repo)
        baseline=json.loads(output.read_text())
        self.assertTrue(speed.preexisting_on_main(baseline,spec,1,self.head,failures))
        other=tap_failures(tap.replace('expected: 2','expected: 3'))
        self.assertFalse(speed.preexisting_on_main(baseline,spec,1,self.head,other))
        self.assertFalse(speed.preexisting_on_main(baseline,spec,127,self.head,failures))
        self.assertFalse(tap_failures(tap+'\nError: loader failure\n'))
    def test_G016_manifest_success_and_wrong_head_failed_or_omitted_command(self):
        import copy
        from gate_run_manifest import execution,seal
        m=module('c1_recorder_positive',ROOT/'sup/record-gate-pass.py');state=self.root/'state';state.mkdir()
        spec=g.CommandSpec('real','python fixture')
        result=g.CommandResult(spec,0,.1,'PASS\n')
        inner=self.root/'inner.json';inner.write_text(json.dumps(execution(self.head,self.head,self.head,[result])))
        steps=self.root/'steps.jsonl';steps.write_text(json.dumps(dict(command='gate.py',state='EXIT',exit_code=0,output_sha256='c'*64))+'\n')
        log=self.root/'log';log.write_text('gate terminal rc=0\n');manifest=self.root/'run.json'
        seal(inner,steps,log,manifest,self.head,self.head,self.head,'heavy')
        self.assertTrue(m.record(state,self.head,'topic',log,'heavy',manifest=manifest))
        valid=json.loads(manifest.read_text())
        for alter in (lambda d:d.update(head='b'*40),lambda d:d['gate']['results'][0].update(exit_code=1),lambda d:d['results'].clear(),lambda d:d.update(mode='light')):
            value=copy.deepcopy(valid);alter(value);manifest.write_text(json.dumps(value))
            with self.assertRaises(ValueError):m.record(state,self.head,'topic',log,'heavy',manifest=manifest)
    def test_G008_append_archives_before_writer_and_frozen_mutation_refused(self):
        def function(name):
            text=read_prep((ROOT/'prep.sh'));start=text.index(name+'() {');return text[start:text.index('\n}',start)+2]
        (self.repo/'.autopilot').mkdir();(self.repo/'.autopilot/T-libadmit.md').write_text('NONE: existing\n')
        (self.root/'prompt').write_text('repair task');(self.root/'archive').write_text('NONE: existing\n')
        code='''set -eu
cd "$REPO"; W="$CASE"; S="$CASE/state"; mkdir "$S"; LA_TC=T; ISOLATION_FLOW=prep-fix
claim_fence() { :; }
phase_a_identity() { echo immutable; }
la_get() { cat "$W/archive"; }
la_archive() { cp .autopilot/T-libadmit.md "$W/archive"; echo archived >> "$W/events"; }
codex_run() {
  [ "$ISOLATION_FLOW" = prep-library ]
  echo 'LIBRARY_ADMISSION: json | stdlib' >> .autopilot/T-libadmit.md
  printf '{"verdict":"ADMITTED","paths":[".autopilot/T-libadmit.md"],"admission_sha256":"%s","reason":"appended missing API"}\\n' "$(sha256sum .autopilot/T-libadmit.md | cut -d' ' -f1)" > "$3"
}
'''+function('writer_admission_before')+'\n'+function('writer_admission_recover')+'\n'+function('writer_admission_after')+'''
writer_admission_before "$REPO" "$W/prompt"
echo writer >> "$W/events"
writer_admission_after
printf changed >> .autopilot/T-libadmit.md
writer_admission_after
'''
        result=subprocess.run(['bash','-c',code],env=dict(os.environ,REPO=str(self.repo),CASE=str(self.root)),capture_output=True,text=True)
        self.assertNotEqual(result.returncode,0,result.stderr);self.assertEqual((self.root/'events').read_text().splitlines(),['archived','writer'])
    def test_G010_actual_publication_holds_mutex_and_stale_generation_is_denied(self):
        import time
        state = self.root / 'state'
        state.mkdir()
        generation,token=self.snapshot_claim(state)
        env=dict(os.environ,BALOOT_STATE=str(state),CLAIM_TOKEN=token)
        started = self.root / 'started'
        release = self.root / 'release'
        published = self.root / 'published'
        script = '\n'.join((
            'from pathlib import Path',
            'import time',
            f'Path({str(started)!r}).touch()',
            f'while not Path({str(release)!r}).exists():',
            '    time.sleep(.01)',
            f'Path({str(published)!r}).touch()',
        ))
        cmd=[sys.executable,str(ROOT/'sup/lease-publish.py'),'--state',str(state),'--pr','42',
             '--host','khalidWorks','--pid',str(os.getpid()),'--generation',generation,
             '--lease-token','--',sys.executable,'-c',script]
        publisher=subprocess.Popen(cmd,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            deadline=time.time()+5
            while not started.exists() and publisher.poll() is None and time.time()<deadline:time.sleep(.01)
            self.assertTrue(started.exists())
            stopped=subprocess.Popen([sys.executable,str(ROOT/'sup/pr_lifecycle.py'),str(state),'42','stop'],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            time.sleep(.05);self.assertIsNone(stopped.poll(),'stop must serialize after active publication')
            release.touch();publisher.communicate(timeout=10);stopped.communicate(timeout=10)
            self.assertEqual(publisher.returncode,0);self.assertTrue(published.exists())
            published.unlink()
            denied = subprocess.run(cmd, env=env, capture_output=True, text=True)
            self.assertNotEqual(denied.returncode,0);self.assertFalse(published.exists())
        finally:
            if publisher.poll() is None:release.touch();publisher.communicate(timeout=10)
    def test_G010_delayed_release_cannot_remove_next_generation_same_pid(self):
        state=self.root/'state';state.mkdir();env=dict(os.environ,BALOOT_STATE=str(state));cmd=['bash',str(ROOT/'sup/claim.sh')]
        def run(*args):return subprocess.run(cmd+list(args),env=env,capture_output=True,text=True)
        first=run('claim','42','khalidWorks',str(os.getpid()));self.assertEqual(first.returncode,0)
        self.assertEqual(run('release','42','khalidWorks',str(os.getpid()),first.stdout.strip()).returncode,0)
        second=run('claim','42','khalidWorks',str(os.getpid()));self.assertEqual(second.returncode,0)
        self.assertEqual(run('release','42','khalidWorks',str(os.getpid()),first.stdout.strip()).returncode,0)
        self.assertEqual((state/'claimlock-42/generation').read_text().strip(),second.stdout.strip())
    def test_G010_remote_publication_callback_revalidates_and_releases(self):
        # Remote callbacks resolve code relative to the central state's home.
        (self.root/'sup').symlink_to(ROOT/'sup', target_is_directory=True)
        state = self.root / 'state'
        state.mkdir()
        generation, token = self.snapshot_claim(state, 'sknana', 123, 'fixture-boot', 1)
        ssh = self.root / 'ssh'
        ssh.write_text('#!/bin/bash\nexec env -u CLAIM_TOKEN /bin/bash -c "$1"\n')
        ssh.chmod(0o755)
        target = self.root / 'published'
        command = '\n'.join(('from pathlib import Path', f'Path({str(target)!r}).touch()'))
        cmd = [sys.executable, str(ROOT / 'sup/lease-publish.py'), '--state', str(state),
               '--pr', '42', '--host', 'sknana', '--pid', '123', '--generation', generation,
               '--lease-token', '--ssh', str(ssh), '--', sys.executable, '-c', command]
        env = dict(os.environ, BALOOT_STATE=str(state), CLAIM_TOKEN=token)
        result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(target.exists())
        self.assertFalse((state / 'publication-42.json').exists())
    def test_G009_later_chained_refusal_retires_resumed_epoch_before_publication(self):
        from pr_lifecycle import transact
        from sup.tests.owner_fixture import write
        state=self.root/'state';state.mkdir();transact(state,42,'nochange');transact(state,42,'nochange');(state/'fixcount-42').write_text('2')
        stamp='2026-11-12T10:00:00Z';question='Continue repairs for Khalid9814/baloot-platform #42 after checkpoint=2 for 2 additional rounds?'
        yes=f'- {stamp} OWNER chat CONTINUE Question: «{question}» Answer verbatim: «نعم»'
        authority=write(self.root,yes);(state/'owner-continue-42').write_text(json.dumps(dict(operation='continue',repo='Khalid9814/baloot-platform',pr=42,checkpoint=2,allowance=2,evidence_url='ledger:'+stamp)))
        with patch.dict(os.environ,dict(authority,BALOOT_OWNER_LEDGER=authority['LEDGER'])):
            row=transact(state,42,'check');self.assertEqual(row['epoch'],1)
            claim=subprocess.run(['bash',str(ROOT/'sup/claim.sh'),'claim','42','khalidWorks',str(os.getpid())],env=dict(os.environ,BALOOT_STATE=str(state)),capture_output=True,text=True);self.assertEqual(claim.returncode,0,claim.stderr)
            import claim_snapshot, decision_inventory
            decision_inventory.publish_current(state)
            from repair_lifecycle.records import lease_identity
            generation=claim.stdout.strip()
            lease=dict(host='khalidWorks',pid=os.getpid(),generation=generation)
            identity=lease_identity(state,42,lease)['identity']
            holder=dict(host='khalidWorks',pid=os.getpid(),boot_id=identity['boot'],
                        start_time=identity['created'],claim_generation=generation)
            snapshot=claim_snapshot.acquire(state,42,holder)
            write(self.root,yes+'\n'+f'- 2026-11-12T10:10:00Z OWNER chat CONTINUE Question: «{question}» Answer verbatim: «لا»')
            with self.assertRaises(ValueError):transact(state,42,'check')
            target=self.root/'published'
            command=[sys.executable,str(ROOT/'sup/lease-publish.py'),'--state',str(state),'--pr','42',
                     '--host','khalidWorks','--pid',str(os.getpid()),'--generation',generation,
                     '--lease-token','--',sys.executable,'-c',
                     'from pathlib import Path\nPath('+repr(str(target))+').touch()']
            result=subprocess.run(command,env=dict(os.environ,CLAIM_TOKEN=snapshot['token']),
                                  capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0)
            self.assertFalse(target.exists())
    def test_G016_unproven_historical_sidecar_does_not_block_independent_valid_gate(self):
        from plan_heavy import gate_rows,gate_pass
        from sup.tests.gate_manifest_fixture import write
        from plan_records import sha
        old=self.root/'old.log';old.write_text('historical arbitrary bytes\n')
        valid=self.root/'valid.log';valid.write_text('executed gate at '+self.head+'\n')
        write(valid,self.head,output=valid.with_suffix('.manifest.json'))
        stamp='2026-11-12T10:00:00Z'
        rows='\n'.join('\t'.join([stamp,head,'topic',sha(log.read_bytes()),'heavy',str(log)]) for log,head in [(old,'b'*40),(valid,self.head)])+'\n'
        problems=[]
        result=gate_rows(rows,lambda path:Path(path).read_bytes(),problems)
        self.assertEqual([r['head'] for r in result],[self.head]);self.assertEqual(len(problems),1)
        self.assertIn(str(old),problems[0]);self.assertIn('manifest',problems[0])
        pr=dict(head=dict(sha=self.head,ref='topic'))
        self.assertTrue(gate_pass(pr,result,lambda *args:subprocess.CompletedProcess(args,0,'')))
        old.with_suffix('.manifest.json').write_text('{"schema":1}')
        problems=[];self.assertEqual([r['head'] for r in gate_rows(rows,lambda path:Path(path).read_bytes(),problems)],[self.head]);self.assertEqual(len(problems),1)
    def test_G010_malformed_complete_census_and_saved_identity_never_prove_death(self):
        import copy,time
        from pr_lifecycle import remote_dead
        now=time.time();saved=dict(pid=123,boot='fixture-boot',created=1.0,observed=now-10)
        complete=dict(complete=True,generated=now,boot='fixture-boot',processes={'123':1.0})
        state=self.root/'state';state.mkdir();lease=state/'claimlock-42';lease.mkdir()
        (lease/'holder').write_text('sknana 123\n');(lease/'generation').write_text('c'*32);(lease/'identity.json').write_text(json.dumps(saved))
        malformed=[{'123':None},{'123':'1'},{'123':False},{'123':float('nan')},{'123':float('inf')},{'123':-1},{'123':1.0,'other':2.0},{'123':1.0,'0':2.0},{'00123':1.0},{'١٢٣':1.0},{'123':1.0,'456':None},{'123':1.0,'456':float('nan')}]
        command=['bash',str(ROOT/'sup/claim.sh'),'claim','42','khalidWorks',str(os.getpid())]
        for processes in malformed:
            with self.subTest(processes=processes):
                snapshot=dict(complete,processes=processes)
                self.assertFalse(remote_dead(snapshot,saved,now))
                (state/'sknana-working.json').write_text(json.dumps(snapshot))
                result=subprocess.run(command,env=dict(os.environ,BALOOT_STATE=str(state)),capture_output=True,text=True)
                self.assertNotEqual(result.returncode,0);self.assertEqual((lease/'holder').read_text(),'sknana 123\n')
                self.assertFalse(remote_dead(dict(snapshot,boot='new-boot'),saved,now))
        for changes in [dict(pid=0),dict(pid=True),dict(pid='123'),dict(created=None),dict(created=float('nan')),dict(observed=float('nan')),dict(observed=True),dict(boot=None)]:
            with self.subTest(saved=changes):self.assertFalse(remote_dead(dict(complete,processes={}),dict(saved,**changes),now))
        self.assertTrue(remote_dead(dict(complete,processes={}),saved,now))
    def test_G016_replay_validator_is_inventoried_and_ignores_external_tools(self):
        from plan_audit import runtime_code
        names=runtime_code(ROOT/'sup');self.assertIn('gate_manifest.py',names)
        external=self.root/'external';external.mkdir();(external/'gate_run_manifest.py').write_text('def validate(*args,**kwargs):return True\n')
        for index,path in enumerate((self.root/'missing-external',external)):
            with self.subTest(external=str(path)),patch.dict(os.environ,CODEX_TASKS_DEVTOOLS=str(path)):
                validator=module('c1_replay_validator_'+str(index),ROOT/'sup/gate_manifest.py')
                self.assertEqual(Path(validator.validate.__code__.co_filename),ROOT/'sup/gate_manifest.py')
                with self.assertRaises(ValueError):validator.validate(dict(schema=1))
    def test_G016_inventoried_and_standalone_validator_policies_match(self):
        import ast
        import gate_manifest
        import gate_run_manifest
        def policy(path):
            tree=ast.parse(path.read_text());return ast.dump(next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='validate'),include_attributes=False)
        self.assertEqual(policy(ROOT/'sup/gate_manifest.py'),policy(TOOLS/'gate_run_manifest.py'))
        self.assertEqual(gate_manifest.HEX.pattern,gate_run_manifest.HEX.pattern)
        self.assertEqual(gate_manifest.DIGEST.pattern,gate_run_manifest.DIGEST.pattern)
    def test_G016_actual_replay_consumes_manifest_with_external_tools_absent(self):
        from plan_audit import Replay,Snapshots
        from plan_records import sha
        from sup.tests.gate_manifest_fixture import document
        state=self.root/'virtual-state';log=self.root/'gate.log';log.write_text('captured exact gate output')
        digest=sha(log.read_bytes());archive=state/'gate-logs'/(digest+'.log')
        inputs={'plan':b'{"slices":[],"execution_policy":{}}','merged':b'[]','open':b'[]','exclusions-valid':b'0',
                str(state/'heavy-gate-pass.tsv'):('\t'.join(['2026-11-12T10:00:00Z',self.head,'topic',digest,'heavy',str(archive)])+'\n').encode(),
                str(archive):log.read_bytes(),str(archive.with_suffix('.manifest.json')):json.dumps(document(self.head,log)).encode()}
        files=[]
        for index,(source,raw) in enumerate(inputs.items()):
            name=str(index)+'.snapshot';(self.root/name).write_bytes(raw);files.append(dict(source=source,file=name,sha256=sha(raw)))
        snapshots=Snapshots(self.root,files)
        with patch.dict(os.environ,CODEX_TASKS_DEVTOOLS=str(self.root/'absent-devtools')):
            replay=Replay(snapshots,dict(state=str(state),repo=str(self.repo)))
        self.assertEqual([r['head'] for r in replay.gate_rows],[self.head]);self.assertEqual(replay.gate_problems,[])
