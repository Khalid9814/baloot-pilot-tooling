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
import pr_lifecycle
import plan_owner
from owner_record import record
from plan_owner import CHAIN, PAIR
from owner_telegram_parts.scope_backfill import adopt
from sup.tests import test_owner_telegram as fixture


class ScopeReleaseBackfill(unittest.TestCase):
    def setUp(self):
        self.f = fixture.Telegram()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def seed_scope(self, *, pr=1726, question=None, answer='اعتمد', paths=None):
        f = self.f
        paths = paths or ['scripts/a.py']
        (f.state/f'ESCALATE-{pr}').write_text(
            f'{pr} SCOPE_UPDATE_REQUIRED {paths[0]}\n')
        text = question or (
            f'Add to EXPECTED_FILES for Khalid9814/baloot-platform #{pr}: '
            f'{json.dumps(paths)}?')
        block = record(f.root/'ledger', f.root/'chain.tsv', f.root/'plan.json',
                       'legacy-scope', text, answer)
        identity = hashlib.sha256(block['block'].encode()).hexdigest()
        grant = dict(evidence_url=block['reference'], operation='scope', paths=paths,
                     pr=pr, repo=telegram.REPO)
        (f.state/f'owner-scope-{pr}').write_text(json.dumps(grant, sort_keys=True))
        grants = f.state/'owner-grants'
        grants.mkdir(exist_ok=True)
        (grants/f'scope-{pr}-{identity}.json').write_text(json.dumps(grant, sort_keys=True))
        return block, identity

    def test_backfills_every_legacy_scope_receipt_once(self):
        f = self.f
        first, _ = self.seed_scope()
        second, _ = self.seed_scope(pr=1727, paths=['scripts/b.py'])
        f.bridge.connect()
        digests = {
            pr: hashlib.sha256((f.state/f'ESCALATE-{pr}').read_bytes()).hexdigest()
            for pr in (1726, 1727)
        }
        calls = []

        def defer(pr, binding):
            calls.append((pr, dict(binding)))

        def once(row):
            pr = 1726 if row['release_binding']['paths'] == ['scripts/a.py'] else 1727
            self.assertEqual(row['release_binding']['escalation_sha256'], digests[pr])
            self.assertEqual(row['release_binding']['operation'], 'scope')
            self.assertEqual(row['pending']['update_id'], 'ledger-'+str(row['receipt']['line']))

        def scan(data):
            inventory = CHAIN.inventory((f.root/'ledger').read_text(), json.loads((f.root/'plan.json').read_text()))
            qualifying = []
            for item in inventory:
                pair = PAIR.fullmatch(json.loads(item[4]))
                if pair and telegram.pr_scope(pair[2]) and pair[3] == 'اعتمد':
                    qualifying.append(item)
            represented = set(data.get('scope_backfills', {}))
            self.assertEqual(represented, {first['reference'], second['reference']})
            self.assertEqual(len(represented), len(qualifying))
            for ref in represented:
                once(data['scope_backfills'][ref])

        with patch.object(f.bridge, 'unhold', side_effect=defer):
            f.bridge.poll_once()
            f.bridge.poll_once()

        saved = json.loads(f.bridge.store.read_text())
        scan(saved)
        self.assertEqual(len(calls), 2)
        self.assertEqual({call[0] for call in calls}, {1726, 1727})

    def test_legacy_scope_requires_all_authoritative_facts(self):
        f = self.f
        variants = ('marker absent', 'grant receipt absent', 'changed paths', 'replaced escalation')
        for variant in variants:
            with self.subTest(fact=variant):
                f = fixture.Telegram()
                f.setUp()
                self.addCleanup(f.doCleanups)
                self.f = f
                block, identity = self.seed_scope()
                if variant == 'marker absent':
                    (f.state/'owner-scope-1726').unlink()
                elif variant == 'grant receipt absent':
                    (f.state/'owner-grants'/f'scope-1726-{identity}.json').unlink()
                elif variant == 'changed paths':
                    marker = f.state/'owner-scope-1726'
                    grant = json.loads(marker.read_text())
                    grant['paths'] = ['scripts/other.py']
                    marker.write_text(json.dumps(grant))
                else:
                    (f.state/'ESCALATE-1726').write_text(
                        '1726 SCOPE_UPDATE_REQUIRED scripts/other.py\n')
                f.bridge.poll_once()
                saved = f.bridge.load()
                self.assertNotIn(block['reference'], saved.get('scope_backfills', {}))
                audits = [json.loads(line) for line in
                          (f.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
                self.assertIn('legacy-scope-unbound', [row.get('reason') for row in audits])

    def test_no_legacy_scope_receipts_produce_no_audit_line(self):
        f = self.f
        f.bridge.chain.unlink()
        f.bridge.ledger.unlink()
        with patch.object(f.bridge, 'backfill_continuations'), patch.object(
                f.bridge, 'dispatch_operations'), patch.object(
                f.bridge, 'ask_stopped_continuations'):
            f.bridge.poll_once(wait=False)
        audit = f.state/'owner-telegram.audit.jsonl'
        self.assertFalse(audit.exists() and audit.read_text().strip())

    def test_legacy_question_row_is_adopted_in_place(self):
        f = self.f
        receipt, _ = self.seed_scope()
        incident = (f.state/'ESCALATE-1726').read_bytes()
        f.bridge.connect()
        f.bridge.save({'offset': 0, 'questions': {'legacy-row': {
            'question': 'Add to EXPECTED_FILES for Khalid9814/baloot-platform #1726: '
                        '["scripts/a.py"]?',
            'receipt': receipt, 'application': 'recorded-only',
            'pending': {'update_id': 88, 'answer': 'اعتمد', 'raw': 'saved update'}, 'chat_id': 123,
            'scope_incident_sha256': hashlib.sha256(incident).hexdigest(),
        }}})
        calls = []

        def defer(pr, binding):
            calls.append((pr, dict(binding)))
            raise telegram.ReleaseDeferred('fixture deferral')

        with patch.object(f.bridge, 'unhold', side_effect=defer):
            f.bridge.poll_once()
        saved = f.bridge.load()
        row = saved['questions']['legacy-row']
        self.assertEqual(row['release_binding']['operation'], 'scope')
        self.assertEqual(row['pending']['update_id'], 88)
        self.assertEqual(saved.get('scope_backfills', {}), {})
        self.assertEqual(len(calls), 1)
        self.assertEqual(row['release_binding']['escalation_sha256'], hashlib.sha256(incident).hexdigest())
        self.assertEqual(row['pending']['raw'], 'saved update')
        self.assertEqual(row['chat_id'], 123)

    def test_recorded_scope_row_with_replaced_incident_is_not_adopted(self):
        f = self.f
        receipt, _ = self.seed_scope()
        original = (f.state/'ESCALATE-1726').read_bytes()
        saved_digest = hashlib.sha256(original).hexdigest()
        (f.state/'ESCALATE-1726').write_bytes(b'1726 SCOPE_UPDATE_REQUIRED scripts/a.py')
        row = {
            'question': 'Add to EXPECTED_FILES for Khalid9814/baloot-platform #1726: '
                        '["scripts/a.py"]?',
            'receipt': receipt,
            'application': 'recorded-only',
            'pending': {'update_id': 88, 'answer': 'اعتمد'},
            'chat_id': 123,
            'scope_incident_sha256': saved_digest,
        }
        f.bridge.save({'offset': 0, 'questions': {'legacy-row': row}})

        with patch.object(f.bridge, 'unhold', side_effect=AssertionError('replacement incident released')):
            f.bridge.poll_once()

        saved = f.bridge.load()
        self.assertEqual(saved['questions']['legacy-row'], row)
        self.assertEqual(saved.get('scope_backfills', {}), {})
        audits = [json.loads(line) for line in
                  (f.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
        self.assertIn('legacy-scope-incident-changed', [item.get('reason') for item in audits])

    def test_existing_scope_backfill_row_is_not_replaced(self):
        f = self.f
        receipt, _ = self.seed_scope()
        original = (f.state/'ESCALATE-1726').read_bytes()
        row = {
            'question': 'Add to EXPECTED_FILES for Khalid9814/baloot-platform #1726: '
                        '["scripts/a.py"]?',
            'receipt': receipt,
            'application': 'recorded-only',
            'pending': {'update_id': 88, 'answer': 'اعتمد'},
            'chat_id': 123,
            'scope_incident_sha256': hashlib.sha256(original).hexdigest(),
            'preserve_me': 'saved backfill data',
        }
        f.bridge.save({'offset': 0, 'scope_backfills': {receipt['reference']: row}})
        (f.state/'ESCALATE-1726').write_bytes(b'1726 SCOPE_UPDATE_REQUIRED scripts/a.py')

        with patch.object(f.bridge, 'unhold', side_effect=AssertionError('replacement incident released')):
            f.bridge.poll_once()

        saved = f.bridge.load()
        self.assertEqual(saved['scope_backfills'][receipt['reference']], row)

    def test_class_oracle_skips_controls_and_continues_after_malformed(self):
        f = self.f
        receipt, _ = self.seed_scope()
        represented, _ = self.seed_scope(pr=1730, paths=['scripts/c.py'])
        record(f.root/'ledger', f.root/'chain.tsv', f.root/'plan.json',
               'ordinary', 'ordinary question?', 'اعتمد')
        record(f.root/'ledger', f.root/'chain.tsv', f.root/'plan.json',
               'scope-no', 'Add to EXPECTED_FILES for Khalid9814/baloot-platform #1728: '
               '["scripts/no.py"]?', 'لا')
        from owner_continuation import question as continuation_question
        continuation = continuation_question(telegram.REPO, 1729, 2, 3)
        record(f.root/'ledger', f.root/'chain.tsv', f.root/'plan.json',
               'continuation', continuation, 'اعتمد')
        f.bridge.save({'offset': 0, 'questions': {
            'already': {'receipt': represented, 'release_binding': {'operation': 'scope'}}}})
        f.bridge.connect()
        original_inventory = plan_owner.CHAIN.inventory
        with patch.object(plan_owner.CHAIN, 'inventory',
                          side_effect=lambda *args: [('malformed',), *original_inventory(*args)]), \
                patch.object(plan_owner.CHAIN, 'verify'):
            with f.bridge._owner_api.locked(f.state/'.owner-telegram.lock'):
                adopt(f.bridge, f.bridge.load())
        saved = f.bridge.load()
        self.assertIn(receipt['reference'], saved.get('scope_backfills', {}))
        self.assertEqual(saved['questions']['already']['receipt'], represented)
        self.assertNotIn(represented['reference'], saved.get('scope_backfills', {}))
        inventory = CHAIN.inventory((f.root/'ledger').read_text(),
                                    json.loads((f.root/'plan.json').read_text()))
        qualifying = []
        for item in inventory:
            pair = PAIR.fullmatch(json.loads(item[4]))
            if pair and telegram.pr_scope(pair[2]) and pair[3] == 'اعتمد':
                qualifying.append(item)
        represented_refs = set(saved.get('scope_backfills', {}))
        represented_refs.update(row['receipt']['reference'] for row in saved['questions'].values()
                                if row.get('release_binding'))
        self.assertEqual(represented_refs, {receipt['reference'], represented['reference']})
        self.assertEqual(len(qualifying), len(represented_refs))
        audits = [json.loads(line) for line in
                  (f.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
        self.assertIn('legacy-scope-malformed', [row.get('reason') for row in audits])
        self.assertNotIn('legacy-scope-unbound', [row.get('reason') for row in audits])

    def test_completed_legacy_release_is_reconciled_without_unhold(self):
        f = self.f
        receipt, _ = self.seed_scope()
        calls = []

        def defer(pr, binding):
            calls.append((pr, dict(binding)))
            raise telegram.ReleaseDeferred('safe fixture deferral')

        with patch.object(f.bridge, 'unhold', side_effect=defer):
            f.bridge.poll_once()
        data = f.bridge.load()
        row = data['scope_backfills'][receipt['reference']]
        journal = pr_lifecycle.release_record(f.state, 1726)
        journal['phase'] = 'verified'
        pr_lifecycle.save_release(f.state, 1726, journal)
        pr_lifecycle.finish_release_locked(f.state, 1726, journal)
        with patch.object(f.bridge, 'unhold', side_effect=AssertionError('completed release replay')):
            f.bridge.poll_once()
        saved = f.bridge.load()['scope_backfills'][receipt['reference']]
        self.assertEqual(saved['application'], 'applied')
        self.assertEqual(pr_lifecycle.release_record(f.state, 1726)['phase'], 'completed')
        self.assertEqual(len(calls), 1)

    def test_uncertain_release_uses_read_only_reconciliation(self):
        f = self.f
        receipt, _ = self.seed_scope()
        calls = []

        def defer(pr, binding):
            calls.append((pr, dict(binding)))
            raise telegram.ReleaseDeferred('safe fixture deferral')

        with patch.object(f.bridge, 'unhold', side_effect=defer):
            f.bridge.poll_once()
        journal = pr_lifecycle.release_record(f.state, 1726)
        journal['phase'] = 'mutating'
        pr_lifecycle.save_release(f.state, 1726, journal)
        data = f.bridge.load()
        data['scope_backfills'][receipt['reference']].update(
            application='release-unconfirmed', completion_pending=True)
        f.bridge.save(data)
        reads = []

        def read_labels(args, **kwargs):
            reads.append(args)
            return json.dumps({'state': 'OPEN', 'labels': [{'name': 'autopilot:needs-fix'}]})

        with patch.object(f.bridge, 'unhold', side_effect=AssertionError('uncertain release replay')), \
                patch.object(f.bridge, 'command', side_effect=read_labels):
            f.bridge.poll_once()
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(reads), 1)
        self.assertIn('--json', reads[0])
        self.assertIn('state,labels', reads[0])
        self.assertEqual(pr_lifecycle.release_record(f.state, 1726)['phase'], 'completed')

    def test_replacement_incident_is_never_released(self):
        f = self.f
        self.seed_scope()
        calls = []

        def defer(pr, binding):
            calls.append(dict(binding))
            raise telegram.ReleaseDeferred('fixture deferral')

        with patch.object(f.bridge, 'unhold', side_effect=defer):
            f.bridge.poll_once()
            before = json.loads(f.bridge.store.read_text())['scope_backfills']
            key = next(iter(before))
            binding = before[key]['release_binding']
            (f.state/'ESCALATE-1726').write_text('1726 SCOPE_UPDATE_REQUIRED scripts/a.py\nreplacement\n')
            f.bridge.poll_once()

        self.assertEqual(len(calls), 1)
        after = json.loads(f.bridge.store.read_text())['scope_backfills'][key]
        self.assertEqual(after['release_binding'], binding)
        self.assertEqual(after['application'], 'release-unrelated')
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
