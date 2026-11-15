"""Hosted product-base and governor freshness at real publication/effect seams."""
import json
import unittest
from unittest.mock import patch
from scope_production import admission,producer,contract
from scope_production.adapters import Models,AdmissionWait
from sup.tests.scope_transaction_fixture import TransactionFixture
from sup.tests.scope_authority_fixture import AuthorityFixture
from agreement_producer_parts.task_context import measurement_source


class ScopeLiveFreshness(unittest.TestCase):
    def fixture(self,cls=TransactionFixture):
        f=cls();f.setUp();self.addCleanup(f.doCleanups);return f

    def subject(self,f):
        from scope_production.source_context import canonical,digest
        return dict(slice_id=f.row['slice_id'],base=f.authority.f.base,objective=f.row['objective'],
            source_sha256=f.plan['_source_sha256'],source_context=canonical(f.plan,f.row),
            source_context_sha256=digest(f.plan,f.row),original_expected_files=f.row['expected_files'],
            open_entries=contract.open_entries(f.row),owner_scope=None,primary_sources={})

    def observation(self,f,level):
        slots,workers=(5,4) if level=='green' else (2,2)
        (f.root/'load-level').write_text(f'LEVEL={level}\nSLOTS={slots}\nVITEST_WORKERS={workers}\nUPDATED=1000\nSINCE=1\nGENERATION='+('a'*32)+'\nREASON=fixture\n')

    def test_prepare_green_execute_red_refuses_before_real_launch_seam(self):
        f=self.fixture();subject=self.subject(f)
        with patch.dict('os.environ',BALOOT_HOST='khalidWorks'),patch('time.time',return_value=1000), \
                admission.lease(f.root,f.row['slice_id']) as fd,patch('isolate_parts.scope_runner.invoke') as launch:
            effect=Models(state=f.root,provider=f.p,reservation_fd=fd,admission_root=f.root)
            self.observation(f,'green');raw=effect.prepare('Codex','discover',subject)
            self.observation(f,'red')
            with self.assertRaises(AdmissionWait):effect.execute(raw,fd)
            launch.assert_not_called()

    def test_current_base_advance_after_prepare_refuses_execute_and_recovery(self):
        f=self.fixture();subject=self.subject(f)
        with patch.dict('os.environ',BALOOT_HOST='khalidWorks'),patch('time.time',return_value=1000), \
                admission.lease(f.root,f.row['slice_id']) as fd,patch('isolate_parts.scope_runner.invoke') as launch:
            effect=Models(state=f.root,provider=f.p,reservation_fd=fd,admission_root=f.root)
            self.observation(f,'green');raw=effect.prepare('Codex','discover',subject)
            f.authority.f.base='c'*40;f.authority.bases.add(f.authority.f.base)
            for consume in (lambda:effect.execute(raw,fd),lambda:effect.recover(raw)):
                with self.assertRaisesRegex(ValueError,'trusted current base changed'):consume()
            launch.assert_not_called()

    def publication(self,replacement):
        f=self.fixture(AuthorityFixture);plan=f.measure();p=f.provider(plan)
        path=f.state/'plan-scopes/CHILD.json';old=path.read_bytes();record=json.loads(old)
        previous=contract.sha(old) if replacement else None
        if not replacement:path.unlink()
        source,_,_,_=measurement_source(p,'CHILD',f.f.base)
        if replacement:
            # Retain a byte-different, independently verified record for the same
            # current base so the intended final verifier is reached before CAS.
            record=dict(record);record['reviews']=list(reversed(record['reviews']))
        original=producer.verify_payload;seen=[]
        def advance(*args,**kwargs):
            result=original(*args,**kwargs);seen.append(True)
            f.f.base='c'*40;f.bases.add(f.f.base);return result
        with patch.object(producer,'verify_payload',side_effect=advance),self.assertRaisesRegex(ValueError,'trusted current base changed'):
            producer.install(plan,source,record,p,previous)
        self.assertEqual(seen,[True])
        if replacement:self.assertEqual(path.read_bytes(),old)
        else:self.assertFalse(path.exists())

    def test_base_moves_after_final_real_payload_verifier_leaves_initial_wrapper_absent(self):self.publication(False)
    def test_base_moves_after_final_real_payload_verifier_preserves_existing_wrapper(self):self.publication(True)
