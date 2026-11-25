"""Focused refusal and projection checks for generic declared revisions."""
import hashlib
import json
from pathlib import Path
import unittest
from sup.checks.baloot_wiring_revision import verify_current_wiring, verify_nested_revision_binding
from sup.tests.test_baloot_current_wiring import CurrentBalootWiring

sha=lambda raw:hashlib.sha256(raw).hexdigest()


class DeclaredRevisions(CurrentBalootWiring):
    def records(self):return json.loads(self.sidecar.read_bytes())['revisions']

    def save_records(self,records):
        row=json.loads(self.sidecar.read_bytes());row['revisions']=records
        self.sidecar.write_text(json.dumps(row,indent=2)+'\n')

    def test_current_records_preserve_projection_bytes(self):
        cert=json.loads((self.root/'sup/baloot/extraction.json').read_bytes())
        projection=verify_current_wiring(self.root,cert)
        expected={}
        first_records={}
        for record in self.records():
            if record['policy']=='review' and record['member'].startswith('sup/baloot/'):
                if record['member'] not in first_records:
                    first_records[record['member']]=record
                    expected[record['member']]=(self.root/record['history_path']).read_bytes()
        self.assertEqual(projection,expected)
        for name,raw in projection.items():
            self.assertEqual(sha(raw),first_records[name]['source_sha256'])
        previous={}
        for record in self.records():
            if record['policy']!='review' or record['member'] not in projection:
                continue
            if record['member'] in previous:
                self.assertEqual(record['source_sha256'],previous[record['member']]['destination_sha256'])
                self.assertEqual(record['parent'],previous[record['member']]['id'])
            previous[record['member']]=record

    def test_chained_source_is_parent_destination(self):
        self.install_active_slot_chain()
        records = self.records()
        chain = [
            record for record in records
            if record['policy'] == 'review'
            and record['member'] == 'sup/baloot/active-slot.sh'
        ]
        self.assertEqual(len(chain), 2)
        self.assertEqual(chain[1]['parent'], chain[0]['id'])
        self.assertEqual(chain[1]['source_sha256'], chain[0]['destination_sha256'])
        self.assertNotEqual(chain[1]['source_sha256'], chain[0]['source_sha256'])

    def test_unknown_member_has_named_refusal(self):
        rows=self.records();rows[0]['member']='mergegate.sh';self.save_records(rows)
        with self.assertRaisesRegex(ValueError,'^unknown declared revision member$'):
            verify_current_wiring(self.root,json.loads((self.root/'sup/baloot/extraction.json').read_bytes()))

    def test_source_and_destination_pin_mismatches_have_named_refusal(self):
        original=self.sidecar.read_bytes()
        for field in ('source_sha256','destination_sha256'):
            with self.subTest(field=field):
                self.sidecar.write_bytes(original)
                rows=self.records();rows[0][field]='0'*64;self.save_records(rows)
                with self.assertRaisesRegex(ValueError,'^declared revision hash mismatch$'):
                    verify_current_wiring(self.root,json.loads((self.root/'sup/baloot/extraction.json').read_bytes()))
        self.sidecar.write_bytes(original)

    def test_nested_revision_destinations_are_bound_to_generic_records(self):
        original=self.sidecar.read_bytes()
        try:
            for policy in ('rollout','sources','ledger','review_batch_ledger_complete'):
                with self.subTest(policy=policy):
                    self.with_ledger_complete()
                    rows=self.records();record=next(r for r in rows if r['policy']==policy)
                    record['destination_sha256']='0'*64;self.save_records(rows)
                    with self.assertRaisesRegex(ValueError,'^declared revision hash mismatch$'):
                        verify_nested_revision_binding(self.root,record,record['declaration'])
                    with self.assertRaisesRegex(ValueError,'^declared revision hash mismatch$'):
                        verify_current_wiring(self.root,json.loads((self.root/'sup/baloot/extraction.json').read_bytes()))
                    self.sidecar.write_bytes(original)
        finally:self.sidecar.write_bytes(original)

    def test_rollout_sources_and_ledger_missing_generic_history_is_named(self):
        original=self.sidecar.read_bytes()
        try:
            for policy in ('rollout','sources','ledger','review_batch_ledger_complete'):
                with self.subTest(policy=policy):
                    self.with_ledger_complete()
                    rows=self.records();record=next(r for r in rows if r['policy']==policy)
                    record['history_sha256']=None;self.save_records(rows)
                    with self.assertRaisesRegex(ValueError,'^declared revision history missing or changed$'):
                        verify_nested_revision_binding(self.root,record,record['declaration'])
                    with self.assertRaisesRegex(ValueError,'^declared revision history missing or changed$'):
                        verify_current_wiring(self.root,json.loads((self.root/'sup/baloot/extraction.json').read_bytes()))
                    self.sidecar.write_bytes(original)
        finally:self.sidecar.write_bytes(original)

    def test_rollout_sources_and_ledger_changed_generic_history_is_named(self):
        original=self.sidecar.read_bytes()
        try:
            for policy in ('rollout','sources','ledger','review_batch_ledger_complete'):
                with self.subTest(policy=policy):
                    if policy=='review_batch_ledger_complete':
                        self.with_ledger_complete()
                    rows=self.records();record=next(r for r in rows if r['policy']==policy)
                    record['history_sha256']='0'*64;self.save_records(rows)
                    with self.assertRaisesRegex(ValueError,'^declared revision history missing or changed$'):
                        verify_nested_revision_binding(self.root,record,record['declaration'])
                    with self.assertRaisesRegex(ValueError,'^declared revision history missing or changed$'):
                        verify_current_wiring(self.root,json.loads((self.root/'sup/baloot/extraction.json').read_bytes()))
                    self.sidecar.write_bytes(original)
        finally:self.sidecar.write_bytes(original)

    def test_missing_and_changed_history_have_named_refusal(self):
        rows=self.records();record=next(r for r in rows if r['policy']=='review')
        history=self.root/record['history_path'];raw=history.read_bytes()
        history.unlink()
        with self.assertRaisesRegex(ValueError,'^declared revision history missing or changed$'):
            verify_current_wiring(self.root,json.loads((self.root/'sup/baloot/extraction.json').read_bytes()))
        history.write_bytes(raw+b'changed')
        with self.assertRaisesRegex(ValueError,'^declared revision history missing or changed$'):
            verify_current_wiring(self.root,json.loads((self.root/'sup/baloot/extraction.json').read_bytes()))

    def test_out_of_table_policy_member_is_refused(self):
        rows=self.records();record=next(r for r in rows if r['policy']=='sources')
        record['member']='mergegate.sh';self.save_records(rows)
        with self.assertRaisesRegex(ValueError,'^unknown declared revision member$'):
            verify_current_wiring(self.root,json.loads((self.root/'sup/baloot/extraction.json').read_bytes()))

    def test_missing_empty_wrong_type_duplicate_and_unchained_records_refuse(self):
        original=json.loads(self.sidecar.read_bytes())
        cases=([],None,[dict(original['revisions'][0],id='review-active-slot.sh'),*original['revisions'][1:]],
               [dict(original['revisions'][0],parent='missing'),*original['revisions'][1:]])
        for records in cases:
            with self.subTest(records_type=type(records).__name__,length=len(records) if isinstance(records,list) else None):
                row=dict(original);row['revisions']=records
                self.sidecar.write_text(json.dumps(row))
                with self.assertRaises(ValueError):verify_current_wiring(self.root,json.loads((self.root/'sup/baloot/extraction.json').read_bytes()))
        row=dict(original);row.pop('revisions');self.sidecar.write_text(json.dumps(row))
        with self.assertRaises(ValueError):verify_current_wiring(self.root,json.loads((self.root/'sup/baloot/extraction.json').read_bytes()))
        self.sidecar.write_bytes(json.dumps(original).encode())


if __name__=='__main__':unittest.main()
