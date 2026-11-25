"""Current review stages retain original S2 reconstruction and closed identities."""
import hashlib
import json
from pathlib import Path
from sup.checks.baloot_wiring_revision import (
    CLOSURE_HISTORY,
    LEDGER_HISTORY,
    REVIEW_MEMBERS,
    verify_current_wiring,
)
from sup.checks.verify_baloot_extraction import verify
from sup.tests.test_baloot_current_wiring import CurrentBalootWiring

sha=lambda raw:hashlib.sha256(raw).hexdigest()


class BalootReviewProjection(CurrentBalootWiring):
    def save(self, row):
        self.save_row(row)


    def test_full_reconstruction_uses_verified_history_with_original_mutation_reversal(self):
        result=verify(self.root)
        row=self.row()
        historical=json.loads((self.root/CLOSURE_HISTORY).read_bytes())
        self.assertEqual(result['reconstruction'],'PASS')
        self.assertEqual(result['modules'],12)
        self.assertEqual(set(row['review_boundary']['members']),set(REVIEW_MEMBERS))
        records = json.loads(self.sidecar.read_bytes())['revisions']
        for name,member in row['review_boundary']['members'].items():
            member_records = [
                record for record in records
                if record['policy'] == 'review' and record['member'] == name
            ]
            if len(member_records) == 1:
                self.assertEqual(member['historical_sha256'],historical['files'][name])
            else:
                self.assertEqual(member['historical_sha256'],historical['files'][name])
                self.assertEqual(member_records[0]['source_sha256'],member['historical_sha256'])
                previous = member_records[0]
                for record in member_records[1:]:
                    self.assertEqual(record['source_sha256'],previous['destination_sha256'])
                    self.assertEqual(record['parent'],previous['id'])
                    previous = record
            self.assertEqual(member['current_sha256'],sha((self.root/name).read_bytes()))
        cert=json.loads((self.root/'sup/baloot/extraction.json').read_bytes())
        self.assertEqual(result['parent_blob'],cert['parent_blob'])

    def test_review_projection_keeps_first_chain_snapshot(self):
        original, generic = self.install_active_slot_chain()
        certificate = json.loads(
            (self.root / 'sup/baloot/extraction.json').read_bytes()
        )
        projection = verify_current_wiring(self.root, certificate)
        self.assertEqual(projection['sup/baloot/active-slot.sh'], original)
        child = generic['revisions'][-1]
        self.assertNotEqual(child['history_sha256'], sha(original))

    def test_single_record_projection_keeps_original_digest_assertion(self):
        row = self.row()
        historical = json.loads((self.root / CLOSURE_HISTORY).read_bytes())
        records = json.loads(self.sidecar.read_bytes())['revisions']
        for name, member in row['review_boundary']['members'].items():
            member_records = [
                record for record in records
                if record['policy'] == 'review' and record['member'] == name
            ]
            if len(member_records) == 1:
                self.assertEqual(member['historical_sha256'],historical['files'][name])

    def test_old_gate_only_layout_is_still_accepted(self):
        row=self.row()
        # Reconstruct the actual older layout, including its original external
        # mergegate bytes rather than retaining the later PR-context delta.
        if 'enforcement_rollout' in row:
            from sup.checks.baloot_wiring_revision import ROLLOUT_HISTORY
            (self.root/'mergegate.sh').write_bytes((self.root/ROLLOUT_HISTORY).read_bytes())
            del row['enforcement_rollout']
        if 'review_batch_ledger' in row:
            # The ledger stacks after source retention and adds one worker helper.
            (self.root/'sup/review-batch.sh').write_bytes((self.root/LEDGER_HISTORY).read_bytes())
            del row['review_batch_ledger']
            (self.root/'sup/review_batch/findings.py').unlink()
        if 'review_batch_sources' in row:
            # The later source-retention revision is also absent from the older layout.
            from sup.checks.baloot_wiring_revision import SOURCES_HISTORY
            (self.root/'sup/review-batch.sh').write_bytes((self.root/SOURCES_HISTORY).read_bytes())
            del row['review_batch_sources']
        for name in REVIEW_MEMBERS:
            history=self.root/'sup/baloot/history'/('before-review-boundary-'+Path(name).name+'.txt')
            (self.root/name).write_bytes(history.read_bytes())
        closure=self.root/'sup/baloot/closure.json'
        c=json.loads((self.root/CLOSURE_HISTORY).read_bytes())
        c['files']['gate-summary.sh']=row['external_revision']['after_sha256']
        c['files'].pop('sup/review_batch/findings.py',None)
        closure.write_text(json.dumps(c,indent=2)+'\n')
        old=row['current_closure_sha256']
        row['current_closure_sha256']=sha(closure.read_bytes())
        entry=self.root/'baloot.sh'
        entry.write_bytes(entry.read_bytes().replace(old.encode(),row['current_closure_sha256'].encode(),1))
        row['current_entry_sha256']=sha(entry.read_bytes())
        del row['review_boundary']
        self.save(row)
        self.assertEqual(verify(self.root)['reconstruction'],'PASS')

    def test_undeclared_or_incomplete_stage_set_cannot_authorize_projection(self):
        original=self.sidecar.read_bytes()
        for kind in ('missing','extra','traversal','unknownfield'):
            with self.subTest(kind=kind):
                self.sidecar.write_bytes(original)
                row=self.row()
                members=row['review_boundary']['members']
                if kind=='missing':del members['threads.sh']
                elif kind=='extra':members['sup/baloot/startup.sh']=members['threads.sh']
                elif kind=='traversal':members['../threads.sh']=members.pop('threads.sh')
                else:row['review_boundary']['history_path']='elsewhere'
                self.save(row)
                expected={'missing':'^baloot closure changed beyond the external gate revision$',
                          'extra':'^unknown declared revision member$',
                          'traversal':'^unknown declared revision member$',
                          'unknownfield':'^invalid declared revision record$'}[kind]
                with self.assertRaisesRegex(ValueError,expected):verify(self.root)
        self.sidecar.write_bytes(original)

    def test_repinning_history_cannot_replace_the_original_closure_anchor(self):
        name='sup/baloot/active-slot.sh'
        row=self.row()
        history=self.root/'sup/baloot/history/before-review-boundary-active-slot.sh.txt'
        history.write_bytes(history.read_bytes()+b'\n# fabricated history\n')
        row['review_boundary']['members'][name]['historical_sha256']=sha(history.read_bytes())
        self.save(row)
        generic = json.loads(self.sidecar.read_bytes())
        parent = next(
            record for record in generic['revisions']
            if record['policy'] == 'review' and record['member'] == name
        )
        parent['source_sha256'] = sha(history.read_bytes())
        parent['history_sha256'] = sha(history.read_bytes())
        self._save_generic_and_repin(generic)
        with self.assertRaisesRegex(ValueError,'^declared revision hash mismatch$'):verify(self.root)

    def test_symlink_or_missing_historical_stage_is_rejected(self):
        history=self.root/'sup/baloot/history/before-review-boundary-repair.sh.txt'
        raw=history.read_bytes()
        history.unlink()
        with self.assertRaisesRegex(ValueError,'^declared revision history missing or changed$'):verify(self.root)
        target=self.root/'other'
        target.write_bytes(raw)
        history.symlink_to(target)
        with self.assertRaisesRegex(ValueError,'^declared revision history missing or changed$'):verify(self.root)

    def test_current_whole_closure_is_verified_before_projection(self):
        path=self.root/'sup/baloot/review-runtime.sh'
        path.write_bytes(path.read_bytes()+b'\n# unreviewed\n')
        with self.assertRaisesRegex(ValueError,'changed baloot closure member'):verify(self.root)

    def test_bad_current_digest_cannot_make_historical_projection_authority(self):
        row=self.row()
        row['review_boundary']['members']['sup/baloot/repair.sh']['current_sha256']='0'*64
        self.save(row)
        with self.assertRaisesRegex(ValueError,'^declared revision hash mismatch$'):verify(self.root)

    def test_original_mutation_history_remains_mandatory_after_projection(self):
        path=self.root/'sup/baloot/mutation-revision.json'
        path.write_bytes(path.read_bytes()+b'\n')
        with self.assertRaisesRegex(ValueError,'unreviewed baloot behavior revision'):verify(self.root)
