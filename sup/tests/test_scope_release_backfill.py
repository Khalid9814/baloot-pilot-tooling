"""Offline coverage for adoption of legacy answered scope receipts."""
import hashlib
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import owner_telegram as telegram
from owner_record import record
from owner_telegram_parts.scope_backfill import adopt
from sup.tests import test_owner_telegram as fixture


class ScopeReleaseBackfill(unittest.TestCase):
    def setUp(self):
        self.f = fixture.Telegram()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def seed_scope(self, *, question=None, answer='اعتمد'):
        f = self.f
        (f.state/'ESCALATE-1726').write_text('1726 SCOPE_UPDATE_REQUIRED scripts/a.py\n')
        text = question or 'Add to EXPECTED_FILES for Khalid9814/baloot-platform #1726: ["scripts/a.py"]?'
        block = record(f.root/'ledger', f.root/'chain.tsv', f.root/'plan.json',
                       'legacy-scope', text, answer)
        identity = hashlib.sha256(block['block'].encode()).hexdigest()
        grant = dict(evidence_url=block['reference'], operation='scope', paths=['scripts/a.py'],
                     pr=1726, repo=telegram.REPO)
        (f.state/'owner-scope-1726').write_text(json.dumps(grant, sort_keys=True))
        grants = f.state/'owner-grants'
        grants.mkdir(exist_ok=True)
        (grants/f'scope-1726-{identity}.json').write_text(json.dumps(grant, sort_keys=True))
        return block, identity

    def test_backfills_every_legacy_scope_receipt_once(self):
        f = self.f
        first, _ = self.seed_scope()
        f.bridge.connect()
        original = f.state/'ESCALATE-1726'
        digest = hashlib.sha256(original.read_bytes()).hexdigest()
        calls = []

        def defer(pr, binding):
            calls.append((pr, dict(binding)))

        with patch.object(f.bridge, 'unhold', side_effect=defer):
            with f.bridge._owner_api.locked(f.state/'.owner-telegram.lock'):
                data = f.bridge.load()
                adopt(f.bridge, data)
            f.bridge.dispatch_operations(wait=True)
            f.bridge.poll_once()

        saved = json.loads(f.bridge.store.read_text())
        adopted = saved['scope_backfills'][first['reference']]
        self.assertEqual(adopted['release_binding']['escalation_sha256'], digest, adopted)
        self.assertEqual(adopted['release_binding']['operation'], 'scope')
        self.assertEqual(adopted['pending']['update_id'], 'ledger-'+str(first['line']))
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(saved['scope_backfills']), 1)

    def test_legacy_scope_requires_all_authoritative_facts(self):
        f = self.f
        block, _ = self.seed_scope()
        (f.state/'owner-scope-1726').unlink()
        f.bridge.connect()
        with f.bridge._owner_api.locked(f.state/'.owner-telegram.lock'):
            data = f.bridge.load()
            adopt(f.bridge, data)
        saved = f.bridge.load()
        self.assertNotIn(block['reference'], saved.get('scope_backfills', {}))
        audit = (f.state/'owner-telegram.audit.jsonl').read_text()
        self.assertIn('legacy-scope-unbound', audit)

    def test_legacy_question_row_is_adopted_in_place(self):
        f = self.f
        receipt, _ = self.seed_scope()
        f.bridge.connect()
        f.bridge.save({'offset': 0, 'questions': {'legacy-row': {
            'question': 'old question', 'receipt': receipt, 'application': 'recorded-only',
            'pending': {'update_id': 88, 'answer': 'اعتمد'}, 'chat_id': 123,
        }}})
        with f.bridge._owner_api.locked(f.state/'.owner-telegram.lock'):
            data = f.bridge.load()
            adopt(f.bridge, data)
        saved = f.bridge.load()
        row = saved['questions']['legacy-row']
        self.assertEqual(row['release_binding']['operation'], 'scope')
        self.assertEqual(row['pending']['update_id'], 88)
        self.assertEqual(saved.get('scope_backfills', {}), {})

    def test_replacement_incident_is_never_released(self):
        f = self.f
        self.seed_scope()
        calls = []

        def defer(pr, binding):
            calls.append(dict(binding))
            raise telegram.ReleaseDeferred('fixture deferral')

        with patch.object(f.bridge, 'unhold', side_effect=defer):
            f.bridge.poll_once()
            original_binding = json.loads(f.bridge.store.read_text())['scope_backfills']
            row = next(iter(original_binding.values()))
            binding = row['release_binding']
            (f.state/'ESCALATE-1726').write_text('1726 SCOPE_UPDATE_REQUIRED scripts/a.py\nreplacement\n')
            f.bridge.poll_once()

        self.assertEqual(len(calls), 1)
        self.assertEqual(row['release_binding'], binding)
        self.assertTrue((f.state/'ESCALATE-1726').exists())

    def test_deferred_release_survives_bridge_restart(self):
        f = self.f
        receipt, _ = self.seed_scope()
        calls = []

        def defer(pr, binding):
            calls.append(dict(binding))
            if len(calls) == 1:
                raise telegram.ReleaseDeferred('fixture deferral')

        with patch.object(f.bridge, 'unhold', side_effect=defer):
            f.bridge.poll_once()
            before = json.loads(f.bridge.store.read_text())['scope_backfills'][receipt['reference']]
            restarted = f.make()
            with patch.object(restarted, 'unhold', side_effect=defer):
                restarted.poll_once()
            after = json.loads(restarted.store.read_text())['scope_backfills'][receipt['reference']]

        self.assertEqual(before['release_binding'], after['release_binding'])
        self.assertEqual(len(calls), 2, after)
        self.assertEqual(after['application'], 'applied')


if __name__ == '__main__':
    unittest.main()
