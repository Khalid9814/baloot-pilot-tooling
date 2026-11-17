"""Exact review-batch source-retention delta is the only declared extension."""
import hashlib
import json
from pathlib import Path
import unittest
from sup.tests import test_baloot_current_wiring as original
from sup.checks.baloot_wiring_revision import CLOSURE_HISTORY, SOURCES_HISTORY, verify_review_batch_sources
from sup.checks.verify_baloot_extraction import verify

sha=lambda raw:hashlib.sha256(raw).hexdigest()

PAIRS=(
    (b'  touch "$S/rbchk-$pr-$h"; return 0\n}\nrb_combine() {',
     b'  touch "$S/rbchk-$pr-$h"; return 0\n}\nrb_source() { # pr head source cap < complete text; retain locally beside evidence\n  python3 "$(dirname "${BASH_SOURCE[0]}")/review_batch/sources.py" "$S" "$1" "$2" "$3" "$4"\n}\nrb_combine() {'),
    (b"sed 's/!\\[P\\([0-9]\\) Badge\\]([^)]*)/P\\1/g' | head -c 12000)",
     b"sed 's/!\\[P\\([0-9]\\) Badge\\]([^)]*)/P\\1/g' | rb_source \"$pr\" \"$h\" bot 12000) || return 1"),
    (b'printf \'%s\\n\' "${pre:-(pre-review output unavailable)}" | head -c 12000',
     b'printf \'%s\\n\' "${pre:-(pre-review output unavailable)}" | rb_source "$pr" "$h" pre 12000 || return 1'),
    (b'printf \'%s\\n\' "${luna:-(not run for this diff, or no output)}" | head -c 6000',
     b'printf \'%s\\n\' "${luna:-(not run for this diff, or no output)}" | rb_source "$pr" "$h" luna 6000 || return 1'),
)

class ReviewBatchSources(original.CurrentBalootWiring):
    def rebuilt(self):
        raw=(self.root/SOURCES_HISTORY).read_bytes()
        for old,new in PAIRS:
            self.assertEqual(raw.count(old),1)
            raw=raw.replace(old,new,1)
        return raw

    def declare(self):
        row=self.row();historical=sha((self.root/SOURCES_HISTORY).read_bytes())
        rebuilt=self.rebuilt();source=self.root/'sup/review-batch.sh';source.write_bytes(rebuilt)
        helper=self.root/'sup/review_batch/sources.py';helper.parent.mkdir(parents=True,exist_ok=True)
        helper.write_bytes(b'def retain(): return None\n')
        row['review_batch_sources']={'schema':'baloot-review-batch-sources/v1','reason':'retain source text locally',
            'member':{'path':'sup/review-batch.sh','historical_sha256':historical,'current_sha256':sha(rebuilt)},
            'helper':{'path':'sup/review_batch/sources.py','sha256':sha(helper.read_bytes())}}
        self.save_row(row)
        closure_path=self.root/'sup/baloot/closure.json';closure=json.loads(closure_path.read_bytes())
        closure['files']['sup/review-batch.sh']=sha(rebuilt)
        closure['files']['sup/review_batch/sources.py']=sha(helper.read_bytes())
        closure_path.write_text(json.dumps(closure,indent=2)+'\n')
        self.repin_current()

    def repin_delta(self):
        row=self.row();closure_path=self.root/'sup/baloot/closure.json';closure=json.loads(closure_path.read_bytes())
        closure['files']['sup/review-batch.sh']=sha((self.root/'sup/review-batch.sh').read_bytes())
        closure['files']['sup/review_batch/sources.py']=sha((self.root/'sup/review_batch/sources.py').read_bytes())
        closure_path.write_text(json.dumps(closure,indent=2)+'\n');self.repin_current()

    def test_valid_declared_delta_passes(self):
        self.declare();self.assertEqual(verify(self.root)['reconstruction'],'PASS')

    def test_extra_byte_or_dropped_failure_guard_is_rejected(self):
        self.declare();path=self.root/'sup/review-batch.sh';raw=path.read_bytes()
        for changed in (raw+b'X',raw.replace(b' || return 1',b'',1)):
            with self.subTest(changed=changed[-30:]):
                path.write_bytes(changed);self.repin_delta()
                with self.assertRaisesRegex(ValueError,'changed beyond exact review source retention'):verify(self.root)
        path.write_bytes(raw);self.repin_delta()

    def test_history_must_be_original_regular_file(self):
        self.declare();path=self.root/SOURCES_HISTORY;raw=path.read_bytes();path.unlink()
        with self.assertRaisesRegex(ValueError,'invalid baloot review batch sources history'):verify(self.root)
        other=self.root/'history-copy';other.write_bytes(raw);path.symlink_to(other)
        with self.assertRaisesRegex(ValueError,'invalid baloot review batch sources history'):verify(self.root)
        path.unlink();path.write_bytes(raw+b'X')
        row=self.row();row['review_batch_sources']['member']['historical_sha256']=sha(path.read_bytes());self.save_row(row)
        with self.assertRaisesRegex(ValueError,'differs from original closure'):verify(self.root)

    def test_source_and_helper_symlinks_are_rejected(self):
        self.declare();source=self.root/'sup/review-batch.sh';raw=source.read_bytes();source.unlink()
        target=self.root/'source-copy';target.write_bytes(raw);source.symlink_to(target)
        with self.assertRaisesRegex(ValueError,'changed beyond exact review source retention'):verify(self.root)
        source.unlink();source.write_bytes(raw)
        helper=self.root/'sup/review_batch/sources.py';data=helper.read_bytes();helper.unlink()
        target=self.root/'helper-copy';target.write_bytes(data);helper.symlink_to(target)
        with self.assertRaisesRegex(ValueError,'invalid review batch sources helper'):verify(self.root)

    def test_current_and_helper_digests_are_checked(self):
        self.declare();row=self.row();row['review_batch_sources']['member']['current_sha256']='0'*64;self.save_row(row)
        with self.assertRaisesRegex(ValueError,'current digest differs'):verify(self.root)
        self.declare();row=self.row();row['review_batch_sources']['helper']['sha256']='0'*64;self.save_row(row)
        with self.assertRaisesRegex(ValueError,'invalid review batch sources helper'):verify(self.root)

    def test_unknown_fields_and_paths_are_rejected(self):
        self.declare();base=self.row()
        for mutate,error in ((lambda b:b.update(extra=True),'schema'),
          (lambda b:b['member'].update(path='other'),'member'),
          (lambda b:b['helper'].update(path='other'),'member')):
            row=json.loads(json.dumps(base));mutate(row['review_batch_sources']);self.save_row(row)
            with self.assertRaisesRegex(ValueError,'review batch sources '+error):verify(self.root)

    def test_absent_declaration_keeps_existing_rules(self):
        self.assertEqual(verify(self.root)['reconstruction'],'PASS')
        # The live row may now carry the declaration; this case is about its absence.
        row=self.row();row.pop('review_batch_sources',None);self.save_row(row)
        path=self.root/'sup/review-batch.sh';path.write_bytes(path.read_bytes()+b'X')
        closure_path=self.root/'sup/baloot/closure.json';closure=json.loads(closure_path.read_bytes())
        closure['files']['sup/review-batch.sh']=sha(path.read_bytes())
        closure_path.write_text(json.dumps(closure,indent=2)+'\n');self.repin_current()
        with self.assertRaisesRegex(ValueError,'beyond the external gate revision'):verify(self.root)

    def test_helper_already_in_original_closure_is_rejected(self):
        # The declaration may add exactly one new member; it must never
        # re-authorise a helper the original closure already pins.
        self.declare();boundary=self.row()['review_batch_sources']
        before=json.loads((self.root/CLOSURE_HISTORY).read_bytes())
        verify_review_batch_sources(self.root,boundary,json.loads(json.dumps(before)))
        before['files']['sup/review_batch/sources.py']=boundary['helper']['sha256']
        with self.assertRaisesRegex(ValueError,'invalid review batch sources helper'):
            verify_review_batch_sources(self.root,boundary,before)

    def test_history_digest_matches_original_closure_member(self):
        closure=json.loads((self.root/CLOSURE_HISTORY).read_bytes())
        self.assertEqual(sha((self.root/SOURCES_HISTORY).read_bytes()),closure['files']['sup/review-batch.sh'])
