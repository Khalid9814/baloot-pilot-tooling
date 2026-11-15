"""Hosted regressions: new open incidents and exact historical grant inventory.

The chained-grant case uses the existing private Owner fixture and fake
Telegram transport. It never contacts an owner, Telegram, GitHub or a model.
"""
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
import owner_continuation as continuation
import owner_telegram as telegram
import pr_lifecycle as lifecycle
from repair_lifecycle import checkpoints
from sup.tests import test_owner_telegram as fixture


def inventory_hash(paths):
    hashes=sorted(hashlib.sha256(path.read_bytes()).hexdigest() for path in paths)
    return hashlib.sha256('\n'.join(hashes).encode()).hexdigest() if hashes else ''


class OwnerIncidentInventory(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.state=Path(temporary.name);self.open=self.state/'ESCALATE-7'
        self.handled=self.state/'ESCALATE-7.handled-telegram-10'

    def legacy_row(self):
        self.open.write_text('7 nochange-owner current incident\n')
        self.handled.write_text('7 nochange-owner older handled incident\n')
        incident=inventory_hash([self.open,self.handled])
        return dict(epoch=1,count=0,signature='',regate='',stopped=False,grant='a'*64,
                    incident_sha256=incident)

    def chained_legacy_grant(self):
        f=fixture.Telegram();f.setUp();self.addCleanup(f.doCleanups)
        f.continuation_request()  # Declared legacy counter/incident fixture only.
        archive=f.state/'ESCALATE-1726.handled-telegram-9'
        archive.write_text('1726 nochange-owner older already handled incident\n')
        primary=f.state/'ESCALATE-1726'
        compound=inventory_hash([primary,archive])
        row=lifecycle.load(f.state,1726);row['incident_sha256']=compound
        lifecycle.save(f.state/'pr-lifecycle-1726.json',row)
        f.question=continuation.question(telegram.REPO,1726,10,3,compound)
        request=f.bridge.ask('EXACT-HISTORICAL-COMPOUND-INVENTORY',f.question)
        # The old signed compound incident is real chained authority. Defer the
        # external release before mutation so its original open bytes remain.
        with patch.object(f.bridge,'unhold',side_effect=telegram.ReleaseDeferred('private pre-mutation deferral')):
            f.deliver(f.update(request,n=20))
        self.assertEqual(f.stored_question(request)['application'],'release-deferred')
        row=lifecycle.load(f.state,1726)
        self.assertEqual(row['epoch'],1);self.assertFalse(row['stopped'])
        self.assertEqual(row['incident_sha256'],compound)
        marker=f.state/'owner-continue-1726'
        receipt=next((f.state/'owner-grants').glob('continue-1726-*.json'))
        return f,row,marker,receipt

    def test_new_stop_inventory_excludes_handled_archives_in_both_producers(self):
        self.open.write_text('7 nochange-owner new current stop\n')
        self.handled.write_text('7 nochange-owner already disposed\n')
        expected=inventory_hash([self.open])
        self.assertEqual(continuation.incident_digest(self.state,7),expected)
        row=lifecycle.load(self.state,7)
        self.assertTrue(row['stopped']);self.assertEqual(row['incident_sha256'],expected)
        self.assertNotEqual(expected,inventory_hash([self.open,self.handled]))

    def test_handled_archive_alone_is_neither_new_stop_nor_new_incident(self):
        self.handled.write_text('7 nochange-owner already disposed\n')
        row=lifecycle.load(self.state,7)
        self.assertFalse(row['stopped']);self.assertNotIn('incident_sha256',row)
        self.assertEqual(continuation.incident_digest(self.state,7),'')

    def test_persisted_compound_incident_and_grant_are_not_rewritten_by_load(self):
        row=self.legacy_row();path=self.state/'pr-lifecycle-7.json';lifecycle.save(path,row)
        before=path.read_bytes()
        self.assertEqual(lifecycle.load(self.state,7),row)
        self.assertEqual(path.read_bytes(),before)
        self.assertIsNone(checkpoints.check_current(self.state,7,row))
        self.assertFalse(checkpoints.supersede_open_policy(self.state,7,row))
        self.assertEqual(lifecycle.load(self.state,7),row)
        self.assertEqual(path.read_bytes(),before)

    def test_chained_compound_grant_verifies_without_rewriting_original_authority(self):
        f,row,marker,receipt=self.chained_legacy_grant()
        before={p:p.read_bytes() for p in (marker,receipt,f.state/'pr-lifecycle-1726.json')}
        verified,ceiling=continuation.verify_grant(f.state,1726,10,3,row['incident_sha256'],
                                                 ledger=f.root/'ledger',
                                                 chain=f.root/'chain.tsv')
        self.assertEqual(verified,row['grant']);self.assertEqual(ceiling,13)
        with patch.dict(os.environ,BALOOT_OWNER_LEDGER=str(f.root/'ledger'),OWNER_CHAIN=str(f.root/'chain.tsv')):
            checked=lifecycle.transact(f.state,1726,'check')
        self.assertEqual(checked['grant'],row['grant'])
        self.assertEqual(checked['incident_sha256'],row['incident_sha256']);self.assertFalse(checked['stopped'])
        self.assertEqual({p:p.read_bytes() for p in before},before)

    def test_new_open_content_cannot_reuse_old_compound_grant_despite_old_mtime(self):
        f,row,marker,receipt=self.chained_legacy_grant()
        before={p:p.read_bytes() for p in (marker,receipt,f.state/'pr-lifecycle-1726.json')}
        primary=f.state/'ESCALATE-1726';primary.write_text('1726 nochange-owner different current incident\n')
        os.utime(primary,(1,1))
        with self.assertRaisesRegex(ValueError,'new incident content'):
            continuation.verify_grant(f.state,1726,10,3,row['incident_sha256'],ledger=f.root/'ledger',chain=f.root/'chain.tsv')
        self.assertEqual({p:p.read_bytes() for p in before},before)

    def test_compound_compatibility_requires_the_entire_exact_historical_inventory(self):
        row=self.legacy_row();original=dict(row)
        self.assertTrue(checkpoints.legacy_incident_matches(self.state,7,row['incident_sha256']))
        self.handled.write_text('7 nochange-owner changed historical bytes\n')
        with self.assertRaisesRegex(ValueError,'new incident content'):
            checkpoints.check_current(self.state,7,row)
        self.assertEqual(row,original)

    def test_new_policy_checkpoint_retains_old_compound_identity_as_predecessor(self):
        row=self.legacy_row();incident=row['incident_sha256'];grant=row['grant']
        self.open.write_text('7 nochange-owner distinct new policy\n')
        self.assertTrue(checkpoints.supersede_open_policy(self.state,7,row))
        self.assertEqual(row['checkpoints'][-1]['supersedes'],incident)
        self.assertEqual(row['checkpoints'][-1]['prior_grant'],grant)
        self.assertEqual(row['grant'],grant);self.assertTrue(row['stopped'])
        self.assertNotEqual(row['incident_sha256'],incident)

    def test_typed_checkpoint_never_uses_legacy_compound_fallback(self):
        row=self.legacy_row();self.assertFalse(checkpoints.supersede_open_policy(self.state,7,row))
        # Exact unchanged legacy inventory was accepted, so install a genuine
        # typed policy checkpoint using changed open content first.
        self.open.write_text('7 nochange-owner typed policy\n')
        self.assertTrue(checkpoints.supersede_open_policy(self.state,7,row))
        self.open.write_text('7 nochange-owner replacement after typed checkpoint\n')
        with self.assertRaisesRegex(ValueError,'new policy incident'):
            checkpoints.check_current(self.state,7,row)


if __name__=='__main__':unittest.main()
