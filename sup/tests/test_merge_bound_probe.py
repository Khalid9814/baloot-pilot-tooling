"""Hosted private Task→real producer/DryRun/full completion; no live services."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
from health_parts import merge_probe_transport as transport,merge_probe_snapshot as snapshots
from sup.tests import test_enforce_fix5 as captured,test_enforce_fix1_runtime as runtime,test_landing as landed
from sup.tests.merge_probe_diagnostics import archive as failure_diagnostics
import landing


ENTRY='''import json,os,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from health_parts import merge_probe_task as tasks,merge_probe_run as runner,merge_probe_transport as transport
from health_parts import merge_probe_capture as capture,merge_probe_receipt as receipts,merge_probe_get as broker
broker.REAL_GH=os.environ['FIXTURE_GH']
mode=sys.argv[1]
if mode in ('model','owner-race'):
 original=capture.execute
 def execute(*args,**kwargs):
  if mode=='model':
   original_produce=__import__('merge_producer').produce
   def reject(*a,**k):
    __import__('subprocess').run(['codex','exec','--','must-not-start'],check=True)
   __import__('merge_producer').produce=reject
  result=original(*args,**kwargs)
  if mode=='owner-race':
   context=tasks.entry_context()
   path=context.tasks/'owner-answers.chain.tsv'
   path.write_bytes(path.read_bytes()+b'invalid late owner chain\\n')
  return result
 capture.execute=execute
with tasks.publish_task() as task:
 directory=runner.run(task)
 value=json.loads((directory/'receipt.json').read_bytes())
 refused=False;refusals={}
 if value['status']=='completed' and mode.startswith('receipt-'):
  from health_parts.merge_rollout_contract import encoded
  modes=('receipt-delete','receipt-omit','receipt-digest','receipt-tamper') if mode=='receipt-negatives' else (mode,)
  original={name:(directory/name).read_bytes() for name in ('receipt.json','execution.json','transport.jsonl')}
  permissions={name:(directory/name).stat().st_mode & 0o777 for name in original}
  def restore():
   for name,raw in original.items():
    (directory/name).write_bytes(raw);(directory/name).chmod(permissions[name])
  for case in modes:
   # Restore only this genuine completed probe's exact bytes. Each mutation
   # independently reaches the real reader; no verifier result is substituted.
   restore()
   changed=json.loads(original['receipt.json'])
   if case=='receipt-tamper':(directory/'execution.json').write_bytes(b'{}')
   elif case=='receipt-delete':(directory/'transport.jsonl').unlink()
   elif case=='receipt-omit':
    changed['artifacts'].pop('execution.json');(directory/'receipt.json').write_bytes(encoded(changed))
   elif case=='receipt-digest':
    changed['artifacts']['transport.jsonl']='x'*64;(directory/'receipt.json').write_bytes(encoded(changed))
   else:raise ValueError('unknown receipt negative fixture')
   refused=False
   try:receipts.read_observation(task,directory.name)
   except (ValueError,OSError):refused=True
   assert refused,'actual receipt reader accepted missing/unbound/tampered evidence'
   refusals[case]=refused
  restore()
  observed=receipts.read_observation(task,directory.name)
  assert observed['observation']['status']=='completed'
  assert not observed['activation_authorized']
 elif value['status']=='completed':
  observed=receipts.read_observation(task,directory.name)
  assert observed['activation_authorized'] is False
  assert observed['current_completion_authority_verified'] is False
  assert observed['observation']['status']=='completed'
 print(json.dumps(dict(directory=str(directory),status=value['status'],receipt_refused=refused,receipt_refusals=refusals)))
'''


class BoundProbe(unittest.TestCase):
    fixture_path=captured.CapturedCompletion.fixture_path
    task_code=captured.CapturedCompletion.task_code
    git=captured.CapturedCompletion.git
    publish=captured.CapturedCompletion.publish
    publish_comment=captured.CapturedCompletion.publish_comment
    reference=captured.CapturedCompletion.reference
    refresh_authored_sources=captured.CapturedCompletion.refresh_authored_sources

    def setUp(self):
        captured.CapturedCompletion.setUp(self)
        stage=self.root/'deployment/generations/stage';pilot=stage/'baloot-autopilot3'
        shutil.copytree(SUP,pilot/'sup',ignore=shutil.ignore_patterns('__pycache__'))
        for name in ('rules/standing-lessons.md','autoreview/cloud/system.md'):
            path=pilot/name;path.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(SUP.parent/name,path)
        (pilot/'sup/probe_fixture_entry.py').write_text(getattr(self,'entry_source',ENTRY))
        if hasattr(self,'prepare_stage'):self.prepare_stage(stage,pilot)
        receipt=landed.receipt(stage)
        identity=landing.digest(landing.encoded(dict(commit=self.head,manifest=receipt['manifest_sha256'])))
        self.generation=stage.with_name(identity);stage.rename(self.generation)
        receipt.update(commit=self.head,generation=identity)
        self.deployment=self.root/'deployment';(self.deployment/'receipts').mkdir()
        (self.deployment/'receipts'/(identity+'.json')).write_text(json.dumps(receipt))
        (self.deployment/'current').symlink_to(self.generation)
        work=self.deployment/'runtime';work.mkdir()
        shutil.copytree(self.state,work/'baloot-state');self.state=work/'baloot-state'
        self.tasks=work/'codex-tasks';shutil.copytree(self.env['PILOT_EVIDENCE_TASKS'],self.tasks)
        if hasattr(self,'prepare_runtime'):self.prepare_runtime()
        base=self.git('rev-parse','origin/main').strip()
        script=runtime.GH_STUB.replace('os.environ["FIXTURE_DATA"]',repr(str(self.root/'data.json')))
        script=script.replace('os.environ["PUT_MARKER"]',repr(str(self.root/'put')))
        script=script.replace('if "/actions/runs?" in path:',
            'if path=="repos/Khalid9814/baloot-platform/branches/main":print('+repr(base)+' if "--jq" in a else json.dumps({"name":"main","commit":{"sha":'+repr(base)+'}}))\nelif "/pulls?state=closed" in path:print("[]")\nelif "/actions/runs?" in path:')
        self.fake_gh=self.bin/'gh';self.fake_gh.write_text('#!'+sys.executable+'\n'+script);self.fake_gh.chmod(0o700)
        self.env.update(AP3_DEPLOYMENT=str(self.deployment),TRUSTED_PR_BASE=base,CANDIDATE_SHA=self.head,
            PILOT_SIZE_GIT_ROOT=str(self.repo),MERGE_PROBE_PR='7',MERGE_PROBE_REPO=str(self.repo),
            FIXTURE_GH=str(self.fake_gh),PYTHONDONTWRITEBYTECODE='1')

    def invoke(self,mode='good'):
        before=(self.root/'data.json').read_bytes()
        result=subprocess.run([sys.executable,'-B',str(self.generation/'baloot-autopilot3/sup/probe_fixture_entry.py'),
            mode,*getattr(self,'fixture_args',())],env=self.env,capture_output=True,text=True,timeout=330)
        diagnostics=failure_diagnostics(self.state)
        if result.returncode or any(row.get('execution_status')=='refused' or
                'failure.json' in row or 'worker-failure.json' in row for row in diagnostics):
            print('PROBE_DIAGNOSTIC '+json.dumps(diagnostics,sort_keys=True),file=sys.stderr)
        self.assertEqual(result.returncode,0,result.stderr)
        value=json.loads(result.stdout.splitlines()[-1]);directory=Path(value['directory'])
        self.assertEqual((self.root/'data.json').read_bytes(),before)
        self.assertFalse((self.root/'put').exists())
        self.assertFalse(Path(json.loads((directory/'workspace.json').read_bytes())['path']).exists())
        return value,directory

    def test_actual_task_producer_writer_full_completion_get_transport_and_protected_receipt(self):
        secret=self.state/'owner-channel-private-key';secret.write_text('NEVER-EXPORT-THIS-PRIVATE-KEY');secret.chmod(0o600)
        value,directory=self.invoke();self.assertEqual(value['status'],'completed')
        receipt=json.loads((directory/'receipt.json').read_bytes())
        self.assertEqual(receipt['before'],receipt['after'])
        events=json.loads((directory/'execution.json').read_bytes())['events']
        self.assertTrue(any(e['kind']=='completion' and e['accepted'] is True for e in events))
        self.assertTrue(any(e['kind']=='dry-run' and e['method']!='GET' for e in events))
        commands=[json.loads(line) for line in (directory/'transport.jsonl').read_text().splitlines()]
        self.assertTrue(any(e['kind']=='GET' for e in commands))
        self.assertTrue(any(e['kind']=='local-object-fetch' for e in commands))
        self.assertFalse(any(e['kind'].startswith('refused') for e in commands))
        for path in directory.iterdir():
            if path.is_file():self.assertNotIn(secret.read_bytes(),path.read_bytes())
        self.assertEqual(secret.read_text(),'NEVER-EXPORT-THIS-PRIVATE-KEY')

    def test_actual_red_ci_never_publishes_a_successful_probe(self):
        data=json.loads((self.root/'data.json').read_bytes());data['ci_conclusion']='failure'
        (self.root/'data.json').write_text(json.dumps(data))
        value,directory=self.invoke();self.assertEqual(value['status'],'refused')
        self.assertTrue((directory/'stderr.txt.sha256').read_bytes())

    def test_private_service_distinguishes_branch_identity_from_required_rules(self):
        prefix='repos/Khalid9814/baloot-platform/'
        def read(path,*flags):
            result=subprocess.run([str(self.fake_gh),'api',prefix+path,*flags],env=self.env,
                capture_output=True,text=True,check=True)
            return result.stdout
        before=(self.root/'data.json').read_bytes()
        main=json.loads(read('branches/main'))
        self.assertEqual(main,dict(name='main',commit=dict(sha=self.env['TRUSTED_PR_BASE'])))
        self.assertEqual(read('branches/main','--jq','.commit.sha').strip(),self.env['TRUSTED_PR_BASE'])
        rules=json.loads(read('rules/branches/main'))
        self.assertEqual(rules,[dict(type='required_status_checks',
            parameters=dict(required_status_checks=[dict(context='quality')]))])
        self.assertEqual((self.root/'data.json').read_bytes(),before)
        self.assertFalse((self.root/'put').exists())

    def test_model_attempt_refuses_before_process_or_authority_and_retains_diagnostic(self):
        value,directory=self.invoke('model');self.assertEqual(value['status'],'refused')
        events=[json.loads(line) for line in (directory/'transport.jsonl').read_text().splitlines()]
        self.assertTrue(any(e['kind']=='refused-process' and e.get('program')=='codex' for e in events))
        failure=json.loads((directory/'execution.json').read_bytes())['failure']
        self.assertEqual(failure['type'],'ValueError')
        self.assertTrue(any(row['function']=='launch' for row in failure['frames']))

    def test_owner_changes_after_real_full_verification_revoke_the_probe(self):
        value,directory=self.invoke('owner-race');self.assertEqual(value['status'],'refused')
        execution=json.loads((directory/'execution.json').read_bytes())
        self.assertEqual(execution['status'],'completed','the negative must reach the real verifier before the race')
        self.assertTrue((directory/'worker-failure.json').exists())

    def test_actual_reader_refuses_deleted_omitted_invalid_digest_and_tampered_required_artifacts(self):
        # One actual completed producer/Completion supplies all four independent
        # mutations. Restore exact genuine evidence, never a cached verdict.
        observed,_=self.invoke('receipt-negatives')
        for mode in ('receipt-delete','receipt-omit','receipt-digest','receipt-tamper'):
            with self.subTest(mode=mode):
                value=dict(observed,receipt_refused=observed['receipt_refusals'][mode])
                self.assertEqual(value['status'],'completed')
                self.assertTrue(value['receipt_refused'])


class ProbeBoundaryContracts(unittest.TestCase):
    def test_get_parser_refuses_mutation_aliases_auth_other_repositories_and_graphql(self):
        route='repos/Khalid9814/baloot-platform/pulls/7'
        self.assertIn('GET',transport.gh_arguments(['api',route,'--include']))
        for argv in (['api',route,'-X','POST'],['api',route,'--method=GET'],['api',route,'-F','body=x'],
            ['api',route,'--input','-'],['api',route,'--hostname','other'],['auth','token'],
            ['api','graphql'],['api','repos/other/repo/pulls/7'],['api',route+'/../hooks'],
            ['api',route+'%2f..'],['api',route,'--header','Authorization: example']):
            with self.subTest(argv=argv),self.assertRaises(ValueError):transport.gh_arguments(argv)
        for argv in (['push'],['fetch'],['config','--add','alias.x','!bad'],['diff','--output=/tmp/out'],['show','--textconv']):
            self.assertFalse(transport.read_git(argv))

    def test_dispatch_refuses_models_scripts_network_git_and_descriptor_escape_before_popen(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);repo=root/'repo';repo.mkdir();tools=root/'tools';tools.mkdir()
            binding=dict(pr=7,head='a'*40,product_base='b'*40)
            with patch.object(subprocess,'Popen') as launched,transport.guarded(root,tools,repo,binding):
                for argv,options in ((['codex','exec'],{}),(['claude','-p'],{}),
                    (['bash','-c','curl elsewhere'],{}),(['bash',str(tools/'checks-judge.sh'),'a'*40],{}),
                    (['git','-C',str(repo),'push'],{}),(['gh','api','repos/Khalid9814/baloot-platform/pulls/7'],{'pass_fds':(9,)}),
                    (['gh','api','repos/Khalid9814/baloot-platform/pulls/7'],{'start_new_session':True})):
                    with self.subTest(argv=argv),self.assertRaises(ValueError):subprocess.Popen(argv,**options)
                launched.assert_not_called()
            records=[json.loads(line) for line in (root/'transport.jsonl').read_text().splitlines()]
            self.assertEqual(len(records),7)
            self.assertTrue(all(e['kind']=='refused-process' for e in records))

    def test_admitted_child_environment_cannot_redirect_helpers_auth_debug_or_caches(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);repo=root/'repo';repo.mkdir();tools=root/'tools';tools.mkdir()
            binding=dict(pr=7,head='a'*40,product_base='b'*40)
            with patch.object(subprocess,'Popen') as launched,patch.object(transport,'bounded') as invoked,transport.guarded(root,tools,repo,binding):
                subprocess.run(['gh','api','repos/Khalid9814/baloot-platform/pulls/7'],capture_output=True,env=dict(
                    PATH='/foreign',HOME='/foreign',GH_HOST='foreign',R='foreign',BASH_ENV='/foreign/start',
                    PYTHONPATH='/foreign',GIT_EXTERNAL_DIFF='/foreign/exec',BALOOT_CHECKS_CACHE='/foreign',GH_DEBUG='api'))
                env=invoked.call_args.kwargs['env']
                self.assertEqual(env['HOME'],str(root/'home'));self.assertEqual(env['R'],transport.REPOSITORY)
                self.assertEqual(env['GH_HOST'],'github.com');self.assertEqual(env['BALOOT_CHECKS_CACHE'],str(root/'checks-cache'))
                self.assertIs(invoked.call_args.kwargs['popen'],launched)
                launched.assert_not_called()
                for key in ('BASH_ENV','PYTHONPATH','GIT_EXTERNAL_DIFF','GH_DEBUG'):self.assertNotIn(key,env)

    def test_complete_snapshot_includes_authority_and_scope_stores_refuses_nonregular_without_erasure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)/'state';root.mkdir();copy=Path(temporary)/'copy'
            names=('pr-lifecycle-7.json','.owner-consume-7.json','owner-continue-7','owner-approval-mode',
                   'owner-telegram/1.json','plan-scope-artifacts/a.json','plan-scope-proof-files/b')
            for name in names:
                path=root/name;path.parent.mkdir(exist_ok=True);path.write_bytes(b'private evidence');path.chmod(0o600)
            result=snapshots.inventory(root,copy,state=True)
            self.assertTrue(set(names)<=set(result))
            self.assertEqual(snapshots.inventory(root,state=True),result)
            for name in names:self.assertEqual((copy/name).read_bytes(),(root/name).read_bytes())
            fifo=root/'pr-lifecycle-8.json';os.mkfifo(fifo)
            with self.assertRaises(ValueError):snapshots.inventory(root,state=True)
            self.assertTrue(fifo.exists());fifo.unlink();fifo.symlink_to(root/'owner-continue-7')
            with self.assertRaises(ValueError):snapshots.inventory(root,state=True)
            self.assertTrue(fifo.is_symlink())


if __name__=='__main__':unittest.main()
