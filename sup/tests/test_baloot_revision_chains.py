"""Ordered review history chains remain bound to the Baloot closure."""
# LIBRARY_ADMISSION: fixture hashing | Python 3.12 stdlib hashlib | hashlib.sha256(raw).hexdigest() |
#   Python 3.12 Library Reference, hashlib, checked 2026-11-24 | sup/tests/test_baloot_revision_chains.py
# LIBRARY_ADMISSION: fixture JSON parsing | Python 3.12 stdlib json | json.loads(raw) |
#   Python 3.12 Library Reference, json, checked 2026-11-24 | sup/tests/test_baloot_revision_chains.py
# LIBRARY_ADMISSION: fixture paths | Python 3.12 stdlib pathlib | Path |
#   Python 3.12 Library Reference, pathlib, checked 2026-11-24 | sup/tests/test_baloot_revision_chains.py
import hashlib
import json
import sys
import unittest
from pathlib import Path

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))

from sup.tests.test_baloot_current_wiring import CurrentBalootWiring
from sup.tests.test_baloot_current_wiring import ROOT
from sup.tests.test_baloot_current_wiring import generic_row
from sup.tests.test_baloot_current_wiring import legacy_row
from sup.tests.test_baloot_current_wiring import review_record
from sup.checks.verify_baloot_extraction import verify


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class BalootRevisionChains(unittest.TestCase):
    setUp = CurrentBalootWiring.setUp
    restore_chained_baseline = CurrentBalootWiring.restore_chained_baseline
    install_active_slot_chain = CurrentBalootWiring.install_active_slot_chain
    _save_generic_and_repin = CurrentBalootWiring._save_generic_and_repin

    def review_record(self, ident, member, source, destination, parent, history):
        return review_record(
            self.root, ident, member, source, destination, parent, history
        )

    def save_generic(self, row, closure=None):
        if closure is not None:
            path = self.root / 'sup/baloot/closure.json'
            path.write_text(json.dumps(closure, indent=2) + '\n')
        self._save_generic_and_repin(row)

    def generic(self):
        return json.loads(self.sidecar.read_bytes())

    def assert_refusal(self, message):
        try:
            verify(self.root)
        except Exception as exc:
            self.assertIsInstance(exc, ValueError)
            self.assertEqual(str(exc), message)
        else:
            self.fail('expected refusal: ' + message)

    def test_existing_single_revision_reconstructs_original_projection(self):
        try:
            result = verify(self.root)
        except Exception as exc:
            self.fail('valid single revision was refused: {}'.format(exc))
        self.assertEqual(result['reconstruction'], 'PASS')
        generic = self.generic()
        record = next(item for item in generic['revisions']
                      if item['id'] == 'review-active-slot.sh')
        snapshot = (self.root / record['history_path']).read_bytes()
        from sup.checks.baloot_wiring_revision import verify_current_wiring
        certificate = json.loads((self.root / 'sup/baloot/extraction.json').read_bytes())
        projection = verify_current_wiring(self.root, certificate)
        self.assertEqual(projection['sup/baloot/active-slot.sh'], snapshot)

    def test_chained_active_slot_keeps_first_snapshot_as_projection(self):
        original, generic = self.install_active_slot_chain()
        parent = next(
            record for record in generic['revisions']
            if record['id'] == 'review-active-slot.sh'
        )
        legacy = legacy_row(self.sidecar)
        round_trip = generic_row(legacy)
        self.assertEqual(
            [record for record in round_trip['revisions'] if record['policy'] == 'review'],
            [record for record in generic['revisions'] if record['policy'] == 'review'],
        )
        self.sidecar.write_text(json.dumps(round_trip, indent=2) + '\n')
        self._save_generic_and_repin(round_trip)
        self.assertEqual(verify(self.root)['reconstruction'], 'PASS')
        from sup.checks.baloot_wiring_revision import verify_current_wiring
        certificate = json.loads((self.root / 'sup/baloot/extraction.json').read_bytes())
        projection = verify_current_wiring(self.root, certificate)
        self.assertEqual(projection[parent['member']], original)
        self.assertEqual(generic['revisions'][-1]['source_sha256'], parent['destination_sha256'])

    def test_round_trip_preserves_ordered_review_records_for_one_member(self):
        original, generic = self.install_active_slot_chain()
        parent = next(
            record for record in generic['revisions']
            if record['id'] == 'review-active-slot.sh'
        )
        legacy = legacy_row(self.sidecar)
        round_trip = generic_row(legacy)
        self.assertEqual(
            [record for record in round_trip['revisions'] if record['policy'] == 'review'],
            [record for record in generic['revisions'] if record['policy'] == 'review'],
        )
        self.sidecar.write_text(json.dumps(round_trip, indent=2) + '\n')
        self._save_generic_and_repin(round_trip)
        self.assertEqual(verify(self.root)['reconstruction'], 'PASS')

    def test_drop_review_parent_is_refused_with_history_reference_message(self):
        self.install_active_slot_chain()
        legacy = legacy_row(self.sidecar)
        round_trip = generic_row(legacy)
        parent = next(
            record for record in round_trip['revisions']
            if record['id'] == 'review-active-slot.sh'
        )
        child = next(
            record for record in round_trip['revisions']
            if record['policy'] == 'review'
            and record['member'] == parent['member']
            and record['id'] != parent['id']
        )
        child['parent'] = None
        self.sidecar.write_text(json.dumps(round_trip, indent=2) + '\n')
        self._save_generic_and_repin(round_trip)
        self.assert_refusal('invalid declared revision history reference')

    def test_source_link_gap_refuses(self):
        generic = self.generic()
        member = 'gate.sh'
        source_bytes = b'valid but unpinned source snapshot\n'
        destination_bytes = (self.root / member).read_bytes() + b'\nroot revision\n'
        record = self.review_record('gap', member, sha(source_bytes),
                                    sha(destination_bytes), None, source_bytes)
        (self.root / member).write_bytes(destination_bytes)
        closure_path = self.root / 'sup/baloot/closure.json'
        closure = json.loads(closure_path.read_bytes())
        closure['files'][member] = sha(destination_bytes)
        generic['revisions'].append(record)
        self.save_generic(generic, closure)
        self.assert_refusal('declared revision hash mismatch')

    def test_stale_parent_fork_refuses(self):
        generic = self.generic()
        member = 'gate.sh'
        original = (self.root / member).read_bytes()
        original_sha = sha(original)
        middle = original + b'\nfirst child\n'
        middle_sha = sha(middle)
        final = original + b'\nsecond child\n'
        final_sha = sha(final)
        parent = self.review_record('fork-parent', member, original_sha,
                                    original_sha, None, original)
        first = self.review_record('fork-first-child', member, original_sha,
                                   middle_sha, 'fork-parent', original)
        second = self.review_record('fork-second-child', member, original_sha,
                                    final_sha, 'fork-parent', original)
        generic['revisions'].extend((parent, first, second))
        (self.root / member).write_bytes(final)
        closure_path = self.root / 'sup/baloot/closure.json'
        closure = json.loads(closure_path.read_bytes())
        closure['files'][member] = final_sha
        self.save_generic(generic, closure)
        self.assert_refusal('invalid declared revision chain')

    def test_child_before_parent_refuses(self):
        generic = self.generic()
        parent = next(item for item in generic['revisions']
                      if item['id'] == 'review-active-slot.sh')
        raw = (self.root / parent['member']).read_bytes()
        child = self.review_record('child-first', parent['member'], sha(raw), sha(raw),
                                   parent['id'], raw)
        generic['revisions'].insert(generic['revisions'].index(parent), child)
        self.save_generic(generic)
        self.assert_refusal('invalid declared revision chain')

    def test_snapshot_bytes_are_bound_to_source(self):
        generic = self.generic()
        record = next(item for item in generic['revisions']
                      if item['id'] == 'review-active-slot.sh')
        history = self.root / record['history_path']
        altered = history.read_bytes() + b'altered'
        history.write_bytes(altered)
        record['history_sha256'] = sha(altered)
        self.save_generic(generic)
        self.assert_refusal('declared revision history missing or changed')

    def test_missing_snapshot_refuses(self):
        generic = self.generic()
        record = next(item for item in generic['revisions']
                      if item['id'] == 'review-active-slot.sh')
        (self.root / record['history_path']).unlink()
        self.assert_refusal('declared revision history missing or changed')

    def test_new_review_members_and_review_batch_child_are_allowed(self):
        generic = self.generic()
        closure_path = self.root / 'sup/baloot/closure.json'
        closure = json.loads(closure_path.read_bytes())
        for ident, member in (('gate-chain', 'gate.sh'),
                              ('primary-chain', 'sup/primary-evidence.sh')):
            raw = (self.root / member).read_bytes()
            digest = sha(raw)
            generic['revisions'].append(
                self.review_record(ident, member, digest, digest, None, raw))
        record = next(item for item in generic['revisions'] if item['id'] == 'ledger')
        member = 'sup/review-batch.sh'
        raw = (self.root / member).read_bytes()
        source = record['destination_sha256']
        self.assertEqual(source, sha(raw))
        generic['revisions'].append(self.review_record(
            'review-batch-child', member, source, source, 'ledger', raw))
        self.save_generic(generic, closure)
        self.assertEqual(verify(self.root)['reconstruction'], 'PASS')

    def test_three_member_review_chain_fixture_is_accepted(self):
        generic = self.generic()
        closure_path = self.root / 'sup/baloot/closure.json'
        closure = json.loads(closure_path.read_bytes())
        for ident, member in (
            ('gate-chain', 'gate.sh'),
            ('primary-chain', 'sup/primary-evidence.sh'),
        ):
            raw = (self.root / member).read_bytes()
            digest = sha(raw)
            generic['revisions'].append(
                self.review_record(ident, member, digest, digest, None, raw)
            )
        ledger = next(record for record in generic['revisions'] if record['id'] == 'ledger')
        member = 'sup/review-batch.sh'
        raw = (self.root / member).read_bytes()
        self.assertEqual(ledger['destination_sha256'], sha(raw))
        generic['revisions'].append(
            self.review_record(
                'review-batch-child',
                member,
                ledger['destination_sha256'],
                ledger['destination_sha256'],
                'ledger',
                raw,
            )
        )
        self.save_generic(generic, closure)
        chained = [
            record for record in generic['revisions']
            if record['id'] in {'gate-chain', 'primary-chain', 'review-batch-child'}
        ]
        self.assertEqual(
            {record['member'] for record in chained},
            {'gate.sh', 'sup/primary-evidence.sh', 'sup/review-batch.sh'},
        )
        review_batch = next(
            record for record in chained if record['member'] == 'sup/review-batch.sh'
        )
        self.assertEqual(review_batch['parent'], 'ledger')
        self.assertEqual(verify(self.root)['reconstruction'], 'PASS')

    def test_unrecorded_gate_change_is_refused(self):
        member = 'gate.sh'
        path = self.root / member
        path.write_bytes(path.read_bytes() + b'\n# unrecorded gate transition\n')
        closure_path = self.root / 'sup/baloot/closure.json'
        closure = json.loads(closure_path.read_bytes())
        closure['files'][member] = sha(path.read_bytes())
        generic = self.generic()
        self.save_generic(generic, closure)
        self.assert_refusal('baloot closure changed beyond the external gate revision')

    def test_unknown_review_member_refuses(self):
        generic = self.generic()
        member = 'gate-summary.sh'
        raw = (self.root / member).read_bytes()
        digest = sha(raw)
        generic['revisions'].append(self.review_record(
            'unknown-review', member, digest, digest, None, raw))
        self.save_generic(generic)
        self.assert_refusal('unknown declared revision member')

    def test_legacy_and_keyed_history_forms_cannot_be_mixed(self):
        generic = self.generic()
        record = next(item for item in generic['revisions']
                      if item['id'] == 'review-active-slot.sh')
        record['history_path'] = 'sup/baloot/history/revision-sup-baloot-active-slot.sh-{}.txt'.format(
            record['source_sha256'])
        self.save_generic(generic)
        self.assert_refusal('invalid declared revision history reference')

    def test_keyed_only_member_cannot_use_legacy_history_path(self):
        generic = self.generic()
        raw = (self.root / 'gate.sh').read_bytes()
        digest = sha(raw)
        record = self.review_record('gate-keyed', 'gate.sh', digest, digest, None, raw)
        record['history_path'] = 'sup/baloot/history/before-review-boundary-gate.sh.txt'
        generic['revisions'].append(record)
        self.save_generic(generic)
        self.assert_refusal('invalid declared revision history reference')

    def test_child_record_cannot_use_legacy_history_path(self):
        self.install_active_slot_chain()
        generic = self.generic()
        parent = generic['revisions'][-1]
        raw = (self.root / parent['member']).read_bytes()
        digest = sha(raw)
        child = self.review_record(
            'active-slot-legacy-child',
            parent['member'],
            parent['destination_sha256'],
            digest,
            parent['id'],
            raw,
        )
        child['history_path'] = 'sup/baloot/history/before-review-boundary-active-slot.sh.txt'
        generic['revisions'].append(child)
        self.save_generic(generic)
        self.assert_refusal('invalid declared revision history reference')

    def test_closure_tip_must_match_final_destination(self):
        generic = self.generic()
        closure_path = self.root / 'sup/baloot/closure.json'
        closure = json.loads(closure_path.read_bytes())
        extra = 'gate.sh'
        extra_path = self.root / extra
        extra_path.write_bytes(extra_path.read_bytes() + b'\n# unrecorded closure transition\n')
        closure['files'][extra] = sha(extra_path.read_bytes())
        self.save_generic(generic, closure)
        self.assert_refusal('baloot closure changed beyond the external gate revision')


if __name__ == '__main__':
    unittest.main()
