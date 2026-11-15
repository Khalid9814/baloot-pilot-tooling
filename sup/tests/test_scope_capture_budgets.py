"""Hosted capture budgets precede content reads/copies/full verification.

Positive boundary fixtures exercise the full synthetic verifier; these are not
physical isolation or product qualification and never call a live model.
"""
from contextlib import ExitStack
import os
import unittest
from unittest.mock import patch
from isolate_parts import scope_contract as sc
from scope_production import proofs
from sup.tests import test_scope_proof_capture_safety as capture_fixture
from sup.tests.scope_proof_records_fixture import sealed


class ScopeCaptureBudgets(unittest.TestCase):
    def fixture(self):
        fixture=capture_fixture.ScopeProofCaptureSafety();fixture.setUp();self.addCleanup(fixture.doCleanups)
        raw,directory,config=sealed(fixture.p,'discover',fixture.subject,dict(inspect=['docs/source.md']))
        return fixture.p,raw,directory,config

    def refused_before_read(self,p,raw,directory,message,**limits):
        with ExitStack() as stack:
            for name,value in limits.items():stack.enter_context(patch.object(proofs,name,value))
            copy=stack.enter_context(patch.object(sc.tempfile,'TemporaryDirectory',side_effect=AssertionError('copy before budgets')))
            stream=stack.enter_context(patch.object(sc.os,'fdopen',side_effect=AssertionError('content stream before budgets')))
            verify=stack.enter_context(patch.object(proofs,'verify_reply',side_effect=AssertionError('verification before budgets')))
            hashed=stack.enter_context(patch.object(proofs,'sha',side_effect=AssertionError('hash before budgets')))
            with self.assertRaisesRegex(ValueError,message):proofs.capture(p.state,directory,raw)
            for call in (copy,stream,verify,hashed):call.assert_not_called()
        self.assertFalse((p.state/'plan-scope-proof-files').exists())
        self.assertFalse((p.state/'plan-scope-artifacts').exists())

    def test_regular_sparse_oversized_trace_refused_before_any_content_read(self):
        p,raw,directory,_=self.fixture()
        # The real default 32MiB cap must precede copying this sparse trace.
        with (directory/'trace.123').open('r+b') as trace:trace.truncate(proofs.MEMBER_LIMIT+1)
        self.refused_before_read(p,raw,directory,'member exceeds byte budget')

    def test_aggregate_metadata_budget_refused_before_any_content_read(self):
        p,raw,directory,_=self.fixture()
        sizes=[path.stat().st_size for path in directory.iterdir()]
        self.assertLess(max(sizes),sum(sizes)-1)
        self.refused_before_read(p,raw,directory,'total byte budget',TOTAL_LIMIT=sum(sizes)-1)

    def test_count_overflow_stops_before_stat_or_open_of_extra_member(self):
        p,raw,directory,_=self.fixture();stat=sc.os.stat;opened=sc.os.open;stats=[];files=[]
        def counted_stat(path,*args,**kwargs):
            if kwargs.get('dir_fd') is not None and kwargs.get('follow_symlinks') is False:stats.append(path)
            return stat(path,*args,**kwargs)
        def counted_open(path,flags,*args,**kwargs):
            if kwargs.get('dir_fd') is not None and not flags & os.O_DIRECTORY:files.append(path)
            return opened(path,flags,*args,**kwargs)
        with patch.object(sc.os,'stat',side_effect=counted_stat),patch.object(sc.os,'open',side_effect=counted_open):
            self.refused_before_read(p,raw,directory,'member count budget',COUNT_LIMIT=2)
        self.assertEqual(len(stats),2);self.assertEqual(len(files),0)

    def test_exact_limits_capture_and_replay_complete_synthetic_proof(self):
        p,raw,directory,_=self.fixture();sizes=[path.stat().st_size for path in directory.iterdir()]
        with patch.object(proofs,'MEMBER_LIMIT',max(sizes)),patch.object(proofs,'TOTAL_LIMIT',sum(sizes)), \
             patch.object(proofs,'COUNT_LIMIT',len(sizes)),patch.object(proofs,'proof_snapshot',wraps=sc.proof_snapshot) as snapshot:
            ref=proofs.capture(p.state,directory,raw)
            snapshot.assert_called_once_with(directory,member_limit=max(sizes),total_limit=sum(sizes),count_limit=len(sizes))
            reply=proofs.consume(p,ref,raw=raw,stage='discover')
        self.assertEqual(reply['answer'],dict(inspect=['docs/source.md']))
        self.assertEqual(len(proofs.manifest(p,ref)['files']),len(sizes))

    def test_mutation_after_pinned_budget_check_is_rejected_before_verification(self):
        p,raw,directory,_=self.fixture();victim=next(directory.iterdir())
        original=victim.read_bytes();temporary=sc.tempfile.TemporaryDirectory
        def mutated(*args,**kwargs):
            victim.write_bytes(original+b'changed-after-pinned-inventory')
            return temporary(*args,**kwargs)
        with patch.object(sc.tempfile,'TemporaryDirectory',side_effect=mutated), \
             patch.object(proofs,'verify_reply',side_effect=AssertionError('verify after mutation')) as verify:
            with self.assertRaisesRegex(ValueError,'changed before capture'):proofs.capture(p.state,directory,raw)
            verify.assert_not_called()
        self.assertFalse((p.state/'plan-scope-proof-files').exists())

    def test_legacy_snapshot_has_no_new_default_cap_and_invalid_limits_refuse(self):
        _,_,directory,_=self.fixture()
        with sc.proof_snapshot(directory) as saved:
            self.assertEqual({p.name for p in saved.iterdir()},{p.name for p in directory.iterdir()})
        for name in ('member_limit','total_limit','count_limit'):
            for value in (-1,True,'10'):
                with self.subTest(name=name,value=value),self.assertRaisesRegex(ValueError,'invalid scoped-analysis capture budget'):
                    with sc.proof_snapshot(directory,**{name:value}):self.fail('invalid budget accepted')


if __name__=='__main__':unittest.main()
