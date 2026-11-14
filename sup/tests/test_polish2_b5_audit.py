"""Audit identity and sealed lazy-import closure regressions."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from sup.tests import test_enforce_0c_audit as fixture
from sup import plan_audit as audit


class Audit(unittest.TestCase):
    def fixture(self):
        f = fixture.CaseI(); f.setUp(); self.addCleanup(f.tearDown); return f

    def test_g046_unrelated_early_slice_cannot_certify_empty_scope(self):
        f = self.fixture(); f.a['slice_id'] = 'S'
        with self.assertRaisesRegex(ValueError, 'audit.*identity|audit.*scope'):
            output = audit.mechanical(f.root, f.a).decode()
            f.a['mechanical'] = dict(output=output, sha256=audit.sha(output.encode()))
            f.receipt(); f.verify()

    def test_g046_recompute_cannot_substitute_missing_mechanical_keys(self):
        f = self.fixture(); f.a['mechanical'] = dict(output='{}', sha256=audit.sha(b'{}')); f.receipt()
        with self.assertRaisesRegex(ValueError, 'mechanical.*scope|mechanical.*key'):
            f.verify(recompute=lambda root, a: b'{}')

    def test_g046_caller_expected_reaudit_identity_is_required(self):
        f = self.fixture()
        with self.assertRaisesRegex(ValueError, 'audit.*identity'):
            audit.verify_artifact(f.a, f.r, f.root, f.scope, lambda c,h: True,
                code_check=lambda r,a: True, recompute=audit.mechanical,
                trusted_plan_sha256=next(x['sha256'] for x in f.a['inputs'] if x['source']=='plan'),
                expected_audit='LR130-REAUDIT')

    def test_g046_explicit_initial_audit_is_valid_before_final_reaudit(self):
        f=self.fixture(); item=next(x for x in f.a['inputs'] if x['source']=='plan')
        plan=json.loads((f.root/item['file']).read_bytes())
        plan['slices'].append(dict(plan['slices'][-1],slice_id='LR130-REAUDIT',order=3))
        raw=json.dumps(plan).encode();(f.root/item['file']).write_bytes(raw);item['sha256']=audit.sha(raw)
        output=audit.mechanical(f.root,f.a).decode();f.a['mechanical']=dict(output=output,sha256=audit.sha(output.encode()));f.receipt()
        self.assertTrue(audit.verify_artifact(f.a,f.r,f.root,f.scope,lambda c,h:True,code_check=lambda r,a:True,
            recompute=audit.mechanical,trusted_plan_sha256=item['sha256'],expected_audit='LR130-AUDIT'))
        with self.assertRaisesRegex(ValueError,'audit.*identity'):f.verify()

    def test_g141_snapshot_replays_actual_translated_review_validation(self):
        f = self.fixture()
        with tempfile.TemporaryDirectory() as td:
            code = Path(td)
            for name in audit.CODE:
                (code/name).parent.mkdir(parents=True,exist_ok=True)
                (code/name).write_bytes((f.root/'code'/name).read_bytes())
            script = '''import sys,json
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from plan_evidence import Provider
from plan_records import sha
head='a'*40
url='https://github.com/Khalid9814/baloot-platform/issues/7#issuecomment-1'
original=dict(id=1,html_url=url,issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/7',created_at='2026-11-11T00:00:00Z',updated_at='2026-11-11T00:00:00Z',user=dict(login='reviewer'),body='Codex autopilot pre-review (APPROVE) on head `'+head+'`\\nVERDICT: APPROVE')
decision=dict(kind='pilot-review-decision',pr=7,head=head,model='Codex',verdict='PASS',source={'original':True})
p=Provider.__new__(Provider)
p.state=Path(sys.argv[1])/'state';p.state.mkdir();p.inputs={}
p.source_comment=lambda ref: original if ref.get('original') else dict(body=json.dumps(decision))
p.api=lambda *a,**kw:[original]
assert p.published({})==decision
'''
            r = subprocess.run([sys.executable, '-I', '-S', '-B', '-c', script, str(code)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
