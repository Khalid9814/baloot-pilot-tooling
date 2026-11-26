"""Original S2 proof plus one exact, closed product repo/PR callsite revision."""
import hashlib
import json
from pathlib import Path
import unittest
from sup.tests import test_baloot_current_wiring as original
from sup.checks.baloot_wiring_revision import CLOSURE_HISTORY,ROLLOUT_HISTORY
from sup.checks.verify_baloot_extraction import verify

sha=lambda raw:hashlib.sha256(raw).hexdigest()


class EnforcementWiring(unittest.TestCase):
    setUp=original.CurrentBalootWiring.setUp
    restore_chained_baseline=original.CurrentBalootWiring.restore_chained_baseline
    _save_generic_and_repin=original.CurrentBalootWiring._save_generic_and_repin
    row=original.CurrentBalootWiring.row
    save_row=original.CurrentBalootWiring.save_row
    repin_current=original.CurrentBalootWiring.repin_current

    def repin_member(self):
        current=sha((self.root/'mergegate.sh').read_bytes())
        row=self.row();row['enforcement_rollout']['member']['current_sha256']=current;self.save_row(row)
        path=self.root/'sup/baloot/closure.json';closure=json.loads(path.read_bytes())
        closure['files']['mergegate.sh']=current;path.write_text(json.dumps(closure,indent=2)+'\n')
        self.repin_current()

    def test_full_original_reconstruction_accepts_only_declared_exact_context(self):
        result=verify(self.root);row=self.row();member=row['enforcement_rollout']['member']
        historical=json.loads((self.root/CLOSURE_HISTORY).read_bytes())
        self.assertEqual(result['reconstruction'],'PASS');self.assertEqual(result['modules'],12)
        self.assertEqual(member['path'],'mergegate.sh')
        self.assertEqual(member['historical_sha256'],historical['files']['mergegate.sh'])
        self.assertEqual(sha((self.root/ROLLOUT_HISTORY).read_bytes()),member['historical_sha256'])
        self.assertEqual(sha((self.root/'mergegate.sh').read_bytes()),member['current_sha256'])

    def test_missing_declaration_cannot_authorize_new_member_even_with_current_pins(self):
        row=self.row();del row['enforcement_rollout'];self.save_row(row)
        with self.assertRaisesRegex(ValueError,'beyond the external gate revision'):verify(self.root)

    def test_arbitrary_mergegate_edit_cannot_be_resealed(self):
        path=self.root/'mergegate.sh';path.write_bytes(path.read_bytes()+b'\n# unrelated edit\n')
        self.repin_member()
        with self.assertRaisesRegex(ValueError,'beyond exact PR-context wiring'):verify(self.root)

    def test_dropped_pr_or_repo_binding_cannot_be_resealed(self):
        path=self.root/'mergegate.sh'
        path.write_bytes(path.read_bytes().replace(
            b'completion_enforced(sys.argv[2],sys.argv[3],int(sys.argv[4]))',
            b'completion_enforced(sys.argv[2])',1))
        self.repin_member()
        with self.assertRaisesRegex(ValueError,'beyond exact PR-context wiring'):verify(self.root)

    def test_fabricated_history_still_has_to_match_original_closure(self):
        path=self.root/ROLLOUT_HISTORY;path.write_bytes(path.read_bytes()+b'\n# fabricated\n')
        row=self.row();row['enforcement_rollout']['member']['historical_sha256']=sha(path.read_bytes());self.save_row(row)
        with self.assertRaisesRegex(ValueError,'^declared revision hash mismatch$'):verify(self.root)

    def test_missing_or_symlinked_history_is_rejected(self):
        path=self.root/ROLLOUT_HISTORY;raw=path.read_bytes();path.unlink()
        with self.assertRaisesRegex(ValueError,'invalid baloot enforcement rollout history'):verify(self.root)
        other=self.root/'other';other.write_bytes(raw);path.symlink_to(other)
        with self.assertRaisesRegex(ValueError,'invalid baloot enforcement rollout history'):verify(self.root)

    def test_other_member_or_unknown_fields_cannot_expand_the_revision(self):
        raw=self.sidecar.read_bytes()
        for change in ('path','extra','schema'):
            with self.subTest(change=change):
                self.sidecar.write_bytes(raw)
                row=self.row();boundary=row['enforcement_rollout']
                if change=='path':boundary['member']['path']='threads.sh'
                elif change=='extra':boundary['history_path']='outside'
                else:boundary['schema']='unrecognized'
                self.save_row(row)
                expected='^unknown declared revision member$' if change=='path' else '^invalid baloot enforcement rollout schema$'
                with self.assertRaisesRegex(ValueError,expected):verify(self.root)
        self.sidecar.write_bytes(raw)

    def test_current_symlink_is_not_authority_even_when_bytes_match(self):
        path=self.root/'mergegate.sh';raw=path.read_bytes();path.unlink()
        other=self.root/'same-bytes';other.write_bytes(raw);path.symlink_to(other)
        with self.assertRaises(ValueError):verify(self.root)

    def test_actual_pre_rollout_layout_remains_valid(self):
        row=self.row();member=row.pop('enforcement_rollout')['member']
        (self.root/'mergegate.sh').write_bytes((self.root/ROLLOUT_HISTORY).read_bytes())
        self.save_row(row)
        path=self.root/'sup/baloot/closure.json';closure=json.loads(path.read_bytes())
        closure['files']['mergegate.sh']=member['historical_sha256'];path.write_text(json.dumps(closure,indent=2)+'\n')
        self.repin_current()
        self.assertEqual(verify(self.root)['reconstruction'],'PASS')
