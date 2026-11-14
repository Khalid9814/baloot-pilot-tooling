"""Opened plan PRs retain the exact supervisor-admitted packet and agreement."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from plan_next_parts import pr_binding as binding


class PlanPrBinding(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)/'state'; self.state.mkdir()
        self.packet = self.state/'packet.md'
        self.packet.write_text('TASK_CODE: S1\nMEASURED_BASE: '+'a'*40+'\nbody\n')
        self.agreement = dict(packet_sha256=binding.digest(self.packet.read_bytes()),
                              agreement_sha256='b'*64, inputs_sha256='c'*64,
                              agreement_url='https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-123')
        self.admitted = dict(slice_id='S1', packet_hash='d'*64, agreement=self.agreement)
        self.receipt = binding.admission(self.admitted, self.packet.read_bytes())
        binding.atomic(binding.receipt_path(self.state, 'S1'), binding.encode(self.receipt))
        self.row = dict(number=42, state='OPEN', headRefOid='e'*40, headRefName='task/S1', baseRefName='main',body=binding.provenance(self.receipt))

    def bind(self, **updates):
        args = dict(state=self.state, sid='S1', packet=self.packet, pr=42,
                    row=self.row, head='e'*40, branch='task/S1', base='main')
        args.update(updates)
        return binding.bind(**args)

    def test_exact_binding_is_durable_and_retry_is_idempotent(self):
        first = self.bind(); self.assertEqual(self.bind(), first)
        self.assertEqual(json.loads((self.state/'plan-pr-agreements/42.json').read_bytes())['admission'], self.receipt)

    def test_changed_remote_identity_or_closed_pr_never_binds(self):
        for key, value in [('number',43),('state','CLOSED'),('state','MERGED'),('headRefOid','f'*40),
                           ('headRefName','other'),('baseRefName','other')]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                self.bind(row={**self.row, key:value})
        self.assertFalse((self.state/'plan-pr-agreements/42.json').exists())

    def test_changed_packet_or_forged_worker_receipt_cannot_bind(self):
        self.packet.write_text(self.packet.read_text()+'different scope\n')
        (self.state/'plan-admission.json').write_text(json.dumps(self.receipt))
        with self.assertRaises(ValueError): self.bind()
        binding.receipt_path(self.state, 'S1').unlink()
        with self.assertRaises(FileNotFoundError): self.bind()

    def test_existing_pr_binding_cannot_be_replaced_by_new_agreement(self):
        self.bind()
        changed = copy.deepcopy(self.receipt); changed['agreement']['agreement_sha256']='f'*64
        binding.atomic(binding.receipt_path(self.state, 'S1'), binding.encode(changed))
        with self.assertRaises(ValueError): self.bind()

    def test_recovery_records_a_new_head_without_replacing_initial_admission(self):
        first=self.bind()
        updated={**self.row,'headRefOid':'f'*40}
        second=self.bind(row=updated,head='f'*40)
        self.assertEqual(first['admission'],second['admission'])
        self.assertEqual(json.loads((self.state/'plan-pr-agreements/42.json').read_bytes()),first)
        observed=self.state/'plan-pr-agreement-observations/42'/('f'*40+'.json')
        self.assertEqual(json.loads(observed.read_bytes()),second)
        self.assertEqual(self.bind(row=updated,head='f'*40),second)

    def test_agreement_requires_verified_url_and_exact_packet_sha(self):
        for key,value in [('agreement_url','https://example.test/untrusted'),('packet_sha256','f'*64),('inputs_sha256','')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                binding.admission({**self.admitted, 'agreement':{**self.agreement,key:value}}, self.packet.read_bytes())

    def test_body_preparation_preserves_prose_and_repairs_missing_block_after_regeneration(self):
        path=self.state/'body.md'; original=b'Authored proposal.\nLiteral bytes.\n'
        path.write_bytes(original)
        binding.prepare_body(self.state,'S1',self.packet,path)
        first=path.read_bytes(); self.assertTrue(first.startswith(original))
        binding.prepare_body(self.state,'S1',self.packet,path); self.assertEqual(path.read_bytes(),first)
        path.write_bytes(b'Regenerated authored proposal.\n')
        binding.prepare_body(self.state,'S1',self.packet,path)
        binding.verify_body(path.read_text(),self.receipt)

    def test_missing_wrong_task_or_stale_remote_body_refuses_binding(self):
        for body in ['',binding.provenance({**self.receipt,'slice_id':'S2'}),
                     binding.provenance({**self.receipt,'packet_sha256':'f'*64})]:
            with self.subTest(body=body),self.assertRaises(ValueError):
                self.bind(row={**self.row,'body':body})
        self.assertFalse((self.state/'plan-pr-agreements/42.json').exists())

    def test_stale_or_duplicate_local_block_is_not_silently_replaced(self):
        path=self.state/'body.md'
        for body in [binding.provenance({**self.receipt,'slice_id':'S2'}),
                     binding.provenance(self.receipt)*2, binding.START]:
            path.write_text(body)
            with self.assertRaises(ValueError):binding.prepare_body(self.state,'S1',self.packet,path)
            self.assertEqual(path.read_text(),body)

    def test_recovery_uses_remote_prose_and_missing_block_only(self):
        output=self.state/'recovery.md'; remote='Different remote authored prose.\n'
        args=(self.state,'S1',self.packet,42,{**self.row,'body':remote},'e'*40,'task/S1','main',output)
        self.assertEqual(binding.recovery_body(*args),'repair')
        self.assertTrue(output.read_text().startswith(remote))
        binding.verify_body(output.read_text(),self.receipt)
        updated={**self.row,'body':output.read_text()}
        self.assertEqual(binding.recovery_body(self.state,'S1',self.packet,42,updated,'e'*40,'task/S1','main',output),'current')
        self.bind(row=updated)

    def test_recovery_refuses_stale_authority_wrong_task_and_moved_remote(self):
        output=self.state/'recovery.md'
        for changes in ({'body':binding.provenance({**self.receipt,'slice_id':'S2'})},
                        {'body':binding.provenance({**self.receipt,'packet_sha256':'f'*64})},
                        {'body':'Remote prose','headRefOid':'f'*40},
                        {'body':'Remote prose','state':'CLOSED'}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                binding.recovery_body(self.state,'S1',self.packet,42,{**self.row,**changes},'e'*40,'task/S1','main',output)
            self.assertFalse(output.exists())

    def test_pending_publication_cannot_be_consumed_or_bound(self):
        with binding.authority(self.state):
            with self.assertRaisesRegex(ValueError,'publication busy'):self.bind()
            with self.assertRaisesRegex(ValueError,'publication busy'):
                binding.trusted_admission(self.state,'S1',self.packet)
        self.assertFalse((self.state/'plan-pr-agreements/42.json').exists())
        self.bind()

    def test_symlink_records_are_refused(self):
        source=binding.receipt_path(self.state,'S1'); original=source.read_bytes(); source.unlink()
        other=self.state/'other.json'; other.write_bytes(original); source.symlink_to(other)
        with self.assertRaises(ValueError): self.bind()


class AdmissionRollback(unittest.TestCase):
    def test_failed_history_append_restores_trusted_receipt_and_handoff(self):
        from unittest.mock import patch
        from sup.tests.test_audit8_b3_plan import Publication
        from sup.tests.test_plan_enforcement import PN
        fixture=Publication(); fixture.setUp(); self.addCleanup(fixture.tearDown); fixture.fixture()
        fixture.environment.publication=lambda:binding.authority(fixture.state)
        target=binding.receipt_path(fixture.state,'S')
        binding.atomic(target,b'previous trusted admission\n')
        (fixture.directory/'plan-admission.json').write_bytes(b'previous handoff\n')
        original=Path.open
        def fail(path,*args,**kwargs):
            if path==fixture.state/'plan-admissions.jsonl' and args and args[0]=='a':
                with self.assertRaisesRegex(ValueError,'publication busy'):
                    binding.trusted_admission(fixture.state,'S',fixture.path)
                raise OSError('injected admission history failure')
            return original(path,*args,**kwargs)
        with patch.object(Path,'open',new=fail):
            self.assertEqual(fixture.call('--slice-id','--handoff-dir',str(fixture.directory)),2)
        self.assertEqual(target.read_bytes(),b'previous trusted admission\n')
        self.assertEqual((fixture.directory/'plan-admission.json').read_bytes(),b'previous handoff\n')
        self.assertEqual(fixture.environment.locks.records(),[])
