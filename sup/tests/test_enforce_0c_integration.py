"""Actual pilot writer/open boundary and strict chooser integration; no network."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from plan_records import sha
from plan_completion import Completion
from sup.tests import test_enforce_0c as fixtures
from sup.tests.test_enforce_0c import Provider,slice_,rec
from sup.tests.test_plan_enforcement import Base,PN
SUP=Path(__file__).resolve().parents[1]


def load(name,file):
    spec=importlib.util.spec_from_file_location(name,SUP/file);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m


class ActualWriters(unittest.TestCase):
    def test_y_actual_cli_archives_bytes_and_record_reverifies(self):
        from plan_heavy import gate_rows
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);log=root/'gate.log';log.write_bytes(b'full gate command\nPASS\n')
            from sup.tests.gate_manifest_fixture import write as gate_manifest
            gate_manifest(log,'a'*40)
            state=root/'state';head='a'*40
            r=subprocess.run([sys.executable,str(SUP/'record-gate-pass.py'),'--state',str(state),'--head',head,'--branch','topic','--mode','heavy','--log',str(log)],capture_output=True,text=True)
            self.assertEqual(r.returncode,0,r.stderr)
            rows=gate_rows((state/'heavy-gate-pass.tsv').read_text(),lambda p:Path(p).read_bytes())
            self.assertEqual((rows[0]['head'],rows[0]['branch'],rows[0]['mode']),(head,'topic','heavy'))
            archive=Path(rows[0]['path']);self.assertEqual(archive.read_bytes(),log.read_bytes())
            archive.write_bytes(b'corrupt');r=subprocess.run([sys.executable,str(SUP/'record-gate-pass.py'),'--state',str(state),'--head',head,'--branch','topic','--mode','heavy','--log',str(log)],capture_output=True)
            self.assertNotEqual(r.returncode,0)
            with self.assertRaises(ValueError):gate_rows((state/'heavy-gate-pass.tsv').read_text(),lambda p:Path(p).read_bytes())
    def test_y_actual_gate_shell_function_records_only_success_and_propagates_record_failure(self):
        script=(SUP.parent/'gate.sh').read_text();start=script.index('record_gate_pass() {');end=script.index('\ngate_and_fix()',start)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'gate.log').write_text('gate PASS\n')
            from sup.tests.gate_manifest_fixture import write as gate_manifest
            gate_manifest(root/'gate.log','a'*40,output=root/'gate-run.json')
            # Execute the real shell function with temporary-path substitutes; no pilot state write.
            body=script[start:end]
            stub='git() { case "$*" in *--abbrev-ref*) echo topic;; *) echo aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa;; esac; }\n'
            r=subprocess.run(['bash','-c',stub+body+'\nD="$2"; S="$1/state"; W="$1"; record_gate_pass','_',d,str(SUP.parent)],capture_output=True,text=True)
            self.assertEqual(r.returncode,0,r.stderr);self.assertTrue((root/'state/heavy-gate-pass.tsv').exists())
            (root/'gate.log').unlink();r=subprocess.run(['bash','-c',stub+body+'\nD="$2"; S="$1/state"; W="$1"; record_gate_pass','_',d,str(SUP.parent)],capture_output=True)
            self.assertNotEqual(r.returncode,0)
    def test_y_failed_postmerge_attempt_does_not_append_a_pass(self):
        with tempfile.TemporaryDirectory() as d:
            log=Path(d)/'failed.log';log.write_text('install exited 1\n')
            r=subprocess.run([sys.executable,str(SUP/'record-gate-pass.py'),'--state',d,'--head','a'*40,'--branch','main','--mode','post-merge-main','--log',str(log),'--attempt-pr','7','--exit-code','1'],capture_output=True)
            self.assertEqual(r.returncode,0);self.assertFalse((Path(d)/'heavy-gate-pass.tsv').exists())
            attempt=json.loads((Path(d)/'postmerge-heavy-7.attempt.json').read_text())
            self.assertEqual(attempt['exit_code'],1);self.assertEqual(sha(Path(attempt['archive']).read_bytes()),attempt['sha256'])
    def test_j_actual_open_boundary_corrects_body_and_refuses_wrong_task(self):
        ensure=load('ensure_token','ensure-plan-token.py').ensure
        with tempfile.TemporaryDirectory() as d:
            title,body=Path(d)/'title',Path(d)/'body';title.write_text('fix (S)');body.write_text('assessment')
            ensure('S',title,body,{'S','OTHER'});self.assertIn('(S)',body.read_text())
            for t,b in [('fix (OTHER)','assessment'),('fix (S)','(OTHER)')]:
                title.write_text(t);body.write_text(b)
                with self.assertRaises(ValueError):ensure('S',title,body,{'S','OTHER'})


class StrictChooser(Base):
    def test_c_v53_never_uses_legacy_url_only_completion(self):
        from sup.tests.test_plan_enforcement import sl
        owner=slice_('OWN',kind='OWNER');s=sl('S',2,depends_on=['OWN'])
        self.packet(s);plan=dict(slices=[owner,s],execution_policy={'completion_records':'v53'})
        p=Provider();env=self.env();env.completion=Completion(plan,[],p)
        out=PN.evaluate(plan,[],env);self.assertNotEqual(out['result'],'ADMIT')
        p.owner.answers['OWN']=dict(**{'class':'a'},answer='نعم')
        env.completion=Completion(plan,[rec('OWN',kind='OWNER')],p)
        self.assertEqual(PN.evaluate(plan,[],env)['result'],'ADMIT')
    def test_h_census_parent_stays_open_until_generated_children_done(self):
        helper=fixtures.Core();helper.setUp();p=helper.p
        parent=slice_('P',closure='every generated child done');child=slice_('CHILD',order=2,generated_by='P')
        pr=helper.command(parent);raw=p.raw['finding'];p.raw['parent']=raw;pr['evidence_url']='parent'
        e=Completion({'slices':[parent,child]},[pr],p);self.assertFalse(e.done('P'))
        cr=helper.command(child);e=Completion({'slices':[parent,child]},[pr,cr],p);self.assertTrue(e.done('P'))
    def test_m_post_plan_merged_token_without_exact_review_never_completes_ext(self):
        h=fixtures.Core();h.setUp();s=slice_('EXT',kind='PR');pr,record=h.pr_fixture(s)
        record['objective']='EXT';record['independent_review']['objective']='EXT';h.publish(pr,record)
        e=Completion({'slices':[],'ext_sources':{'EXT':'queue'}},[],h.p)
        self.assertTrue(e.ext_done('EXT'))
        record.pop('independent_review');h.publish(pr,record)
        self.assertFalse(e.ext_done('EXT'))


class ApprovedBytesGate(unittest.TestCase):
    def test_g_approved_pending_plan_derives_execution_only_from_complete_receipt(self):
        import plan_receipt
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'receipt.json';path.write_text(json.dumps({'plan_approval':'ledger:2026-11-11T08:05:41Z#L2328'}))
            plan=dict(_source_sha256=plan_receipt.APPROVED,enforcement_status='PENDING_PILOT_CHANGE',authority={'status':'PENDING'})
            owner=type('Owner',(),{'block':lambda self,ref:'- 2026-11-11T08:05:41Z OWNER chat PLAN-APPROVAL v53 '+plan_receipt.APPROVED+' Answer verbatim: «اعتمد الخطة»',
                'current':lambda self,*args:None})()
            with patch.object(plan_receipt,'verify',return_value=[]):
                self.assertEqual(plan_receipt.executable(plan,path,[],owner,None,None),[])
                self.assertTrue(plan_receipt.executable(dict(plan,_source_sha256='f'*64),path,[],owner,None,None))
            with patch.object(plan_receipt,'verify',return_value=['missing non-author review']):
                self.assertTrue(plan_receipt.executable(plan,path,[],owner,None,None))


if __name__=='__main__':unittest.main()
