"""Ordered review history chains remain bound to the Baloot closure."""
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
from sup.checks.verify_baloot_extraction import verify


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class BalootRevisionChains(unittest.TestCase):
    setUp = CurrentBalootWiring.setUp
    _save_generic_and_repin = CurrentBalootWiring._save_generic_and_repin

    def review_record(self, ident, member, source, destination, parent, history):
        history_path = 'sup/baloot/history/revision-{}-{}.txt'.format(
            member.replace('/', '-'), source)
        path = self.root / history_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(history)
        return {
            'id': ident,
            'policy': 'review',
            'member': member,
            'source_sha256': source,
            'destination_sha256': destination,
            'reason': 'record ordered review transition',
            'parent': parent,
            'history_path': history_path,
            'history_sha256': sha(history),
            'declaration': {
                'schema': 'baloot-review-boundary/v1',
                'reason': 'record ordered review transition',
            },
        }

    def save_generic(self, row, closure=None):
        if closure is not None:
            path = self.root / 'sup/baloot/closure.json'
            path.write_text(json.dumps(closure, indent=2) + '\n')
        self._save_generic_and_repin(row)

    def generic(self):
        return json.loads(self.sidecar.read_bytes())

    def test_existing_single_revision_reconstructs_original_projection(self):
        self.assertEqual(verify(self.root)['reconstruction'], 'PASS')
        generic = self.generic()
        record = next(item for item in generic['revisions']
                      if item['id'] == 'review-active-slot.sh')
        snapshot = (self.root / record['history_path']).read_bytes()
        from sup.checks.baloot_wiring_revision import verify_current_wiring
        certificate = json.loads((self.root / 'sup/baloot/extraction.json').read_bytes())
        projection = verify_current_wiring(self.root, certificate)
        self.assertEqual(projection['sup/baloot/active-slot.sh'], snapshot)

    def test_chained_active_slot_keeps_first_snapshot_as_projection(self):
        generic = self.generic()
        parent = next(item for item in generic['revisions']
                      if item['id'] == 'review-active-slot.sh')
        original = (self.root / parent['history_path']).read_bytes()
        intermediate = original + b'\n# intermediate revision\n'
        intermediate_sha = sha(intermediate)
        parent['destination_sha256'] = intermediate_sha
        member_path = self.root / parent['member']
        member_path.write_bytes(intermediate)
        generic['revisions'].append(self.review_record(
            'active-slot-child', parent['member'], intermediate_sha, intermediate_sha,
            parent['id'], intermediate))
        closure_path = self.root / 'sup/baloot/closure.json'
        closure = json.loads(closure_path.read_bytes())
        closure['files'][parent['member']] = intermediate_sha
        self.save_generic(generic, closure)
        self.assertEqual(verify(self.root)['reconstruction'], 'PASS')
        from sup.checks.baloot_wiring_revision import verify_current_wiring
        certificate = json.loads((self.root / 'sup/baloot/extraction.json').read_bytes())
        projection = verify_current_wiring(self.root, certificate)
        self.assertEqual(projection[parent['member']], original)

    def test_source_link_gap_refuses(self):
        generic = self.generic()
        parent = next(item for item in generic['revisions']
                      if item['id'] == 'review-active-slot.sh')
        source_bytes = (self.root / parent['member']).read_bytes()
        record = self.review_record('gap', parent['member'], sha(source_bytes + b'x'),
                                    sha(source_bytes), parent['id'], source_bytes)
        generic['revisions'].append(record)
        self.save_generic(generic)
        with self.assertRaisesRegex(ValueError, '^declared revision hash mismatch$'):
            verify(self.root)

    def test_child_before_parent_refuses(self):
        generic = self.generic()
        parent = next(item for item in generic['revisions']
                      if item['id'] == 'review-active-slot.sh')
        raw = (self.root / parent['member']).read_bytes()
        child = self.review_record('child-first', parent['member'], sha(raw), sha(raw),
                                   parent['id'], raw)
        generic['revisions'].insert(generic['revisions'].index(parent), child)
        self.save_generic(generic)
        with self.assertRaisesRegex(ValueError, '^invalid declared revision chain$'):
            verify(self.root)

    def test_snapshot_bytes_are_bound_to_source(self):
        generic = self.generic()
        record = next(item for item in generic['revisions']
                      if item['id'] == 'review-active-slot.sh')
        history = self.root / record['history_path']
        altered = history.read_bytes() + b'altered'
        history.write_bytes(altered)
        record['history_sha256'] = sha(altered)
        self.save_generic(generic)
        with self.assertRaisesRegex(ValueError, '^declared revision history missing or changed$'):
            verify(self.root)

    def test_missing_snapshot_refuses(self):
        generic = self.generic()
        record = next(item for item in generic['revisions']
                      if item['id'] == 'review-active-slot.sh')
        (self.root / record['history_path']).unlink()
        with self.assertRaisesRegex(ValueError, '^declared revision history missing or changed$'):
            verify(self.root)

    def test_closure_tip_must_match_final_destination(self):
        generic = self.generic()
        record = next(item for item in generic['revisions']
                      if item['id'] == 'review-active-slot.sh')
        closure_path = self.root / 'sup/baloot/closure.json'
        closure = json.loads(closure_path.read_bytes())
        closure['files'][record['member']] = record['source_sha256']
        self.save_generic(generic, closure)
        with self.assertRaisesRegex(ValueError, '^changed baloot closure member:'):
            verify(self.root)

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

    def test_unknown_review_member_refuses(self):
        generic = self.generic()
        member = 'sup/baloot/mergegate.sh'
        raw = b'unknown member bytes'
        generic['revisions'].append(self.review_record(
            'unknown-review', member, sha(raw), sha(raw), None, raw))
        self.save_generic(generic)
        with self.assertRaisesRegex(ValueError, '^unknown declared revision member$'):
            verify(self.root)

    def test_legacy_and_keyed_history_forms_cannot_be_mixed(self):
        generic = self.generic()
        record = next(item for item in generic['revisions']
                      if item['id'] == 'review-active-slot.sh')
        record['history_path'] = 'sup/baloot/history/revision-sup-baloot-active-slot.sh-{}.txt'.format(
            record['source_sha256'])
        self.save_generic(generic)
        with self.assertRaisesRegex(ValueError, '^invalid declared revision history reference$'):
            verify(self.root)


if __name__ == '__main__':
    unittest.main()
