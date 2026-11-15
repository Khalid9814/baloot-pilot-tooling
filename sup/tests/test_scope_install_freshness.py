"""Hosted final install guards after real full-proof verification; no live effects."""
import json
from unittest.mock import patch
from sup.tests import scope_authority_fixture as fixture
from scope_production import producer
from agreement_producer_parts.task_context import measurement_source


class ScopeInstallFreshness(fixture.AuthorityFixture):
    def refused_after_full_validation(self,change):
        plan=self.measure();provider=self.provider(plan)
        path=self.state/'plan-scopes/CHILD.json'
        record=json.loads(path.read_bytes());path.unlink()
        row,_,_,replacement=measurement_source(provider,'CHILD',self.f.base)
        self.assertIsNone(replacement)
        original=producer.validate_record;verified=[]
        def race(*args,**kwargs):
            result=original(*args,**kwargs)
            verified.append(result)
            if len(verified)==2:change()
            return result
        with patch.object(producer,'validate_record',side_effect=race),self.assertRaises(ValueError):
            producer.install(plan,row,record,provider)
        self.assertEqual(len(verified),2)
        self.assertFalse(path.exists())
        self.assertEqual(self.calls,['discover','measure','review-codex','review-claude'])

    def test_mini_revoked_during_full_install_verification_does_not_publish(self):
        self.refused_after_full_validation(lambda:self.e.seal(later='no'))

    def test_root_revoked_during_full_install_verification_does_not_publish(self):
        def revoke():
            block=self.f.approval.replace('2026-11-11T08:05:41Z','2026-11-13T08:05:41Z').replace('اعتمد الخطة','لا')
            self.e.ledger(self.e.extra+[block])
        self.refused_after_full_validation(revoke)

    def test_primary_bytes_changed_during_full_install_verification_do_not_publish(self):
        self.e.child['notes']='Read tasks:source-context.md before measuring.'
        path=self.f.root/'source-context.md';path.write_text('Original approved source context.\n')
        self.e.seal()
        self.refused_after_full_validation(lambda:path.write_text('Changed after full proof validation.\n'))
