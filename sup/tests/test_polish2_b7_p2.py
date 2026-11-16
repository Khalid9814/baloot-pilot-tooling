"""Batch 7 focused lifecycle and evidence regressions; no live state."""
import copy
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'sup'))
from sup.tests.test_polish2_b7_p1 import executable, relocated
from sup.tests.packet_receipt_fixture import install_helpers
from plan_locks import Locks
import plan_receipt


def load(name):
    spec=importlib.util.spec_from_file_location(name.replace('-','_'),ROOT/'sup'/name)
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod


class P2(unittest.TestCase):
    def test_G133_PR_open_accepts_verified_effective_split_child(self):
        from plan_evidence import Provider
        guard=load('ensure-plan-token.py')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);state=root/'state';(state/'plan-splits').mkdir(parents=True)
            from sup.tests import owner_fixture
            owners=root/'owners';owners.mkdir();owner_env=owner_fixture.write(owners)
            tasks=root/'tasks';tasks.mkdir()
            (tasks/'claude-ledger.md').write_bytes((owners/'ledger').read_bytes())
            (tasks/'owner-answers.chain.tsv').write_bytes((owners/'chain.tsv').read_bytes())
            owner_env['PILOT_EVIDENCE_TASKS']=str(tasks)
            parent=dict(slice_id='P',kind='PR',order=1,objective='same',expected_files=['a','b'],status='TODO')
            children=[dict(parent,slice_id='A',order=1.001,expected_files=['a']),dict(parent,slice_id='B',order=1.002,expected_files=['b'])]
            receipt=dict(kind='PURE_SPLIT',author={'role':'supervisor'},parent='P',objective='same',children=children,
                assents=[dict(agent=a,assent='AGREE') for a in ('Claude','Codex')])
            raw=json.dumps(receipt).encode()
            proposal=dict(parent='P',objective='same',children=children,supervisor_receipt=dict(
                url='https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-1',sha256=hashlib.sha256(raw).hexdigest()))
            (state/'plan-splits/A.json').write_text(json.dumps(proposal))
            (state/'plan-splits/B.json').write_text(json.dumps(proposal))
            plan=root/'plan.json';plan.write_text(json.dumps(dict(slices=[parent],execution_policy={'completion_records':True})))
            title=root/'title';title.write_text('(A)');body=root/'body';body.write_text('Description')
            args=argparse.Namespace(code='A',title=str(title),body=str(body),plan=str(plan),state=str(state),repo=str(root),completions=str(root/'completions'))
            with patch.dict(os.environ,owner_env),patch('argparse.ArgumentParser.parse_args',return_value=args),patch.object(Provider,'read',return_value=raw):guard.main()
            self.assertIn('TASK_CODE: (A)',body.read_text())
            # An edited child cannot acquire identity from the proposal alone.
            proposal['children'][0]['objective']='unapproved';(state/'plan-splits/A.json').write_text(json.dumps(proposal))
            with patch.dict(os.environ,owner_env),patch('argparse.ArgumentParser.parse_args',return_value=args),patch.object(Provider,'read',return_value=raw),self.assertRaises(ValueError):guard.main()

    def test_G081_mutation_during_override_cannot_mint_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'sup').mkdir();(root/'baloot-state').mkdir()
            install_helpers(root/'sup')
            pk=root/'packet';pk.write_text('# PRIORITY TASK\nTASK_CODE: A\nEXPECTED_FILES: ["docs/a.md"]\n')
            (root/'sup/verifier-slice-check.py').write_text('from pathlib import Path\nPath('+repr(str(pk))+').write_text("# PRIORITY TASK\\nTASK_CODE: B\\n")\nprint("OK")\n')
            executable(root/'sup/packet-hash.sh','sha256sum "$1" | cut -d" " -f1')
            script=root/'accept';script.write_text(relocated('sup/accept-packet.sh',root))
            r=subprocess.run(['bash',str(script),str(pk),'Resolved gaps in recorded #1527 decision'],capture_output=True,text=True)
            self.assertNotEqual(r.returncode,0,r.stdout+r.stderr)
            self.assertIn('packet changed during acceptance',r.stderr)
            self.assertFalse(list((root/'baloot-state/packet-ok').glob('[0-9a-f]*')))

    def test_G084_final_shadow_wrapper_bounds_live_call_and_preserves_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'sup').mkdir();(root/'bin').mkdir()
            (root/'sup/ghwrap.sh').write_text('_gh_call() { command gh "$@"; }; export -f _gh_call\n')
            executable(root/'bin/gh','case "$1" in hang) exec sleep 20;; *) exit 23;; esac')
            script=root/'shadow';script.write_text(relocated('sup/shadow.sh',root))
            env=dict(os.environ,PATH=str(root/'bin')+':'+os.environ['PATH'],BALOOT2_SHADOW='0',GH_TIMEOUT_SECONDS='0.1')
            r=subprocess.run(['bash','-c','source "$1"; gh hang','_',str(script)],env=env,capture_output=True,timeout=2)
            self.assertEqual(r.returncode,124)
            r=subprocess.run(['bash','-c','source "$1"; gh fail','_',str(script)],env=env,capture_output=True,timeout=2)
            self.assertEqual(r.returncode,23)

    def test_G095_effective_gate_failed_escalates_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'gate.log').write_text('### pr-size\nSPLIT required\n### FAILED: pr-size\n### took 1s\n')
            from sup.tests.gate_checkpoint_fixture import checkpoint_setup
            setup=checkpoint_setup(root,state=root)
            script=setup+'source "$1"; gate_failed 7'
            r=subprocess.run(['bash','-c',script,'_',str(ROOT/'gate-summary.sh'),str(root)],
                             env=dict(os.environ,CASE=str(root),PILOT=str(ROOT)),capture_output=True,text=True)
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertIn('split-checkpoint',(root/'ESCALATE-7').read_text())
            calls=(root/'calls').read_text();self.assertIn('--add-label autopilot:escalated',calls);self.assertNotIn('--add-label autopilot:needs-fix',calls)
            row=json.loads((root/'pr-lifecycle-7.json').read_bytes())
            checkpoint=next(item for item in row['checkpoints'] if item['id']==row['checkpoint'])
            self.assertEqual(checkpoint['source']['kind'],'size')
            self.assertTrue(row['stopped'])
            self.assertEqual(row['rounds']['attempts'],[])

    def test_G144_refused_acquisition_rolls_back_after_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            locks=Locks(tmp,1800000000,[],lambda _:None,lambda _:False)
            save=locks._save
            def fail_third(path,row):
                if row.get('path')=='C': raise PermissionError('injected third-record failure')
                return save(path,row)
            with patch.object(locks,'_save',side_effect=fail_third):
                with self.assertRaises(PermissionError):locks.acquire('REFUSED',['A','B','C'])
            restarted=Locks(tmp,1800000000,[],lambda _:None,lambda _:False)
            self.assertEqual(restarted.records(),[])
            self.assertEqual(len(restarted.acquire('OTHER',['A','B','C'])),3)

    def test_G148_old_reviews_cannot_certify_new_inventory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);tool=root/'tool.py';tool.write_text('qualified bytes')
            receipt=dict(status='FINAL',plan_sha256=plan_receipt.APPROVED,
                files={str(tool):plan_receipt.sha(tool.read_bytes())},parts=[],
                cases={c:{phase:dict(exit_code=0,evidence='log',sha256='a'*64) for phase in ('positive','negative')} for c in 'abcdefghijklmnopqrstuvwxyz'})
            for part in plan_receipt.PARTS:
                receipt['parts'].append(dict(id=part,commit='a'*40,
                    author=dict(agent='Codex',model='sol',instance='writer'),
                    assessment=dict(commit='a'*40,instance='writer',complete=True),
                    reviews=[dict(commit='a'*40,outcome='PASS',evidence=dict(url='review',sha256='a'*64),
                        reviewer=dict(agent=a,model=a,instance=a+' reader')) for a in ('Claude','Codex')]))
            path=root/'receipt';path.write_text(json.dumps(receipt))
            self.assertTrue(plan_receipt.verify(path,[tool]))
            identity=plan_receipt.sha(json.dumps(receipt['files'],sort_keys=True,separators=(',',':')).encode())
            for part in receipt['parts']:
                for review in part['reviews']:review['files_sha256']=identity
            path.write_text(json.dumps(receipt))
            self.assertEqual(plan_receipt.verify(path,[tool]),[])

    def test_G156_execve_and_descriptor_exec_are_accounted(self):
        audit=load('isolation_audit.py')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            config={'mounts':[]}
            for call,path in [('execve("/outside/helper", ["helper"], 0x1)', '/outside/helper'),
                              ('execveat(5</outside/helper>, "", ["helper"], 0x1, AT_EMPTY_PATH)', '/outside/helper')]:
                (root/'trace.7').write_text('3.100 '+call+' = 0\n4.000 +++ exited with 0 +++\n')
                with patch.object(audit,'visible',return_value=False):
                    events,complete=audit.access_events(root,config,'shadow')
                self.assertTrue(complete)
                self.assertEqual(len(events),1)
                self.assertEqual(events[0]['path'],path)
                self.assertTrue(events[0]['would_deny']);self.assertTrue(events[0]['executed'])
            (root/'trace.7').write_text('3.100 execveat(5, "", ["helper"], 0x1, AT_EMPTY_PATH) = 0\n4.000 +++ exited with 0 +++\n')
            self.assertFalse(audit.access_events(root,config,'shadow')[1])

    def test_G156_sealed_outside_exec_refuses_and_signals_withhold_completeness(self):
        from sup.tests.test_isolation import EvidenceTests, verify, access_events
        fixture=EvidenceTests();fixture.setUp()
        try:
            fixture.add_trace_line('3.100 execve("/outside/helper", ["helper"], 0x1) = 0')
            fixture.reseal()
            with self.assertRaisesRegex(ValueError,'escaped'):verify(fixture.root)
            fixture.add_trace_line('3.200 kill(123, SIGTERM) = 0')
            self.assertFalse(access_events(fixture.root,fixture.config,'prove')[1])
        finally:fixture.tearDown()

    def test_G144_crashed_unpublished_reservation_is_recovered(self):
        with tempfile.TemporaryDirectory() as tmp:
            program='''import os,sys
from plan_locks import Locks
locks=Locks(sys.argv[1],1800000000,[],lambda _:None,lambda _:False)
save=locks._save
def crash(path,row):
    save(path,row)
    if row.get('path')=='B':os._exit(91)
locks._save=crash
locks.acquire('CRASHED',['A','B','C'])
'''
            env=dict(os.environ,PYTHONPATH=str(ROOT/'sup'))
            result=subprocess.run([sys.executable,'-c',program,tmp],env=env,capture_output=True)
            self.assertEqual(result.returncode,91)
            self.assertTrue((Path(tmp)/'.pending').is_file())
            locks=Locks(tmp,1800000000,[],lambda _:None,lambda _:False)
            self.assertEqual(locks.records(),[])
            self.assertEqual(len(locks.acquire('SURVIVOR',['A','B','C'])),3)


if __name__=='__main__':unittest.main()
