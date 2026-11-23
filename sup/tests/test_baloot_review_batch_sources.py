"""Exact review-batch source-retention delta is the only declared extension."""
import hashlib
import json
from pathlib import Path
import unittest
from sup.tests import test_baloot_current_wiring as original
from sup.checks.baloot_wiring_revision import (
    CLOSURE_HISTORY,
    LEDGER_HISTORY,
    SOURCES_HISTORY,
    verify_current_wiring,
    verify_review_batch_ledger,
    verify_review_batch_sources,
    verify_review_batch_ledger_complete,
)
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
    def setUp(self):
        super().setUp()
        # Keep these cases focused on the already-existing source-retention
        # revision by projecting the fixture back one stacked revision.
        row=self.row()
        row.pop('review_batch_ledger',None)
        self.save_row(row)
        closure_path=self.root/'sup/baloot/closure.json'
        closure=json.loads(closure_path.read_bytes())
        closure['files'].pop('sup/review_batch/findings.py',None)
        closure_path.write_text(json.dumps(closure,indent=2)+'\n')
        (self.root/'sup/review_batch/findings.py').unlink()
        self.repin_current()

    def rebuilt(self):
        raw=(self.root/SOURCES_HISTORY).read_bytes()
        for old,new in PAIRS:
            self.assertEqual(raw.count(old),1)
            raw=raw.replace(old,new,1)
        return raw

    def declare(self):
        row=self.row()
        historical=sha((self.root/SOURCES_HISTORY).read_bytes())
        rebuilt=self.rebuilt()
        source=self.root/'sup/review-batch.sh'
        source.write_bytes(rebuilt)
        helper=self.root/'sup/review_batch/sources.py'
        helper.parent.mkdir(parents=True,exist_ok=True)
        helper.write_bytes(b'def retain(): return None\n')
        row['review_batch_sources']={'schema':'baloot-review-batch-sources/v1','reason':'retain source text locally',
            'member':{'path':'sup/review-batch.sh','historical_sha256':historical,'current_sha256':sha(rebuilt)},
            'helper':{'path':'sup/review_batch/sources.py','sha256':sha(helper.read_bytes())}}
        self.save_row(row)
        closure_path=self.root/'sup/baloot/closure.json'
        closure=json.loads(closure_path.read_bytes())
        closure['files']['sup/review-batch.sh']=sha(rebuilt)
        closure['files']['sup/review_batch/sources.py']=sha(helper.read_bytes())
        closure_path.write_text(json.dumps(closure,indent=2)+'\n')
        self.repin_current()

    def repin_delta(self):
        row=self.row()
        closure_path=self.root/'sup/baloot/closure.json'
        closure=json.loads(closure_path.read_bytes())
        closure['files']['sup/review-batch.sh']=sha((self.root/'sup/review-batch.sh').read_bytes())
        closure['files']['sup/review_batch/sources.py']=sha((self.root/'sup/review_batch/sources.py').read_bytes())
        closure_path.write_text(json.dumps(closure,indent=2)+'\n')
        self.repin_current()

    def test_valid_declared_delta_passes(self):
        self.declare()
        self.assertEqual(verify(self.root)['reconstruction'],'PASS')

    def test_extra_byte_or_dropped_failure_guard_is_rejected(self):
        self.declare()
        path=self.root/'sup/review-batch.sh'
        raw=path.read_bytes()
        for changed in (raw+b'X',raw.replace(b' || return 1',b'',1)):
            with self.subTest(changed=changed[-30:]):
                path.write_bytes(changed)
                self.repin_delta()
                with self.assertRaisesRegex(ValueError,'changed beyond exact review source retention'):verify(self.root)
        path.write_bytes(raw)
        self.repin_delta()

    def test_history_must_be_original_regular_file(self):
        self.declare()
        path=self.root/SOURCES_HISTORY
        raw=path.read_bytes()
        path.unlink()
        with self.assertRaisesRegex(ValueError,'invalid baloot review batch sources history'):verify(self.root)
        other=self.root/'history-copy'
        other.write_bytes(raw)
        path.symlink_to(other)
        with self.assertRaisesRegex(ValueError,'invalid baloot review batch sources history'):verify(self.root)
        path.unlink()
        path.write_bytes(raw+b'X')
        row=self.row()
        row['review_batch_sources']['member']['historical_sha256']=sha(path.read_bytes())
        self.save_row(row)
        with self.assertRaisesRegex(ValueError,'^declared revision hash mismatch$'):verify(self.root)

    def test_source_and_helper_symlinks_are_rejected(self):
        self.declare()
        source=self.root/'sup/review-batch.sh'
        raw=source.read_bytes()
        source.unlink()
        target=self.root/'source-copy'
        target.write_bytes(raw)
        source.symlink_to(target)
        with self.assertRaisesRegex(ValueError,'changed beyond exact review source retention'):verify(self.root)
        source.unlink()
        source.write_bytes(raw)
        helper=self.root/'sup/review_batch/sources.py'
        data=helper.read_bytes()
        helper.unlink()
        target=self.root/'helper-copy'
        target.write_bytes(data)
        helper.symlink_to(target)
        with self.assertRaisesRegex(ValueError,'invalid review batch sources helper'):verify(self.root)

    def test_current_and_helper_digests_are_checked(self):
        self.declare()
        row=self.row()
        row['review_batch_sources']['member']['current_sha256']='0'*64
        self.save_row(row)
        with self.assertRaisesRegex(ValueError,'current digest differs'):verify(self.root)
        self.declare()
        row=self.row()
        row['review_batch_sources']['helper']['sha256']='0'*64
        self.save_row(row)
        with self.assertRaisesRegex(ValueError,'invalid review batch sources helper'):verify(self.root)

    def test_unknown_fields_and_paths_are_rejected(self):
        self.declare()
        base=self.row()
        for mutate,error in ((lambda b:b.update(extra=True),'^invalid baloot review batch sources schema$'),
          (lambda b:b['member'].update(path='other'),'^unknown declared revision member$'),
          (lambda b:b['helper'].update(path='other'),'^invalid baloot review batch sources member$')):
            row=json.loads(json.dumps(base))
            mutate(row['review_batch_sources'])
            self.save_row(row)
            with self.assertRaisesRegex(ValueError,error):verify(self.root)

    def test_absent_declaration_keeps_existing_rules(self):
        self.assertEqual(verify(self.root)['reconstruction'],'PASS')
        # The live row may now carry the declaration; this case is about its absence.
        row=self.row()
        row.pop('review_batch_sources',None)
        self.save_row(row)
        path=self.root/'sup/review-batch.sh'
        path.write_bytes(path.read_bytes()+b'X')
        closure_path=self.root/'sup/baloot/closure.json'
        closure=json.loads(closure_path.read_bytes())
        closure['files']['sup/review-batch.sh']=sha(path.read_bytes())
        closure_path.write_text(json.dumps(closure,indent=2)+'\n')
        self.repin_current()
        with self.assertRaisesRegex(ValueError,'beyond the external gate revision'):verify(self.root)

    def test_helper_already_in_original_closure_is_rejected(self):
        # The declaration may add exactly one new member; it must never
        # re-authorise a helper the original closure already pins.
        self.declare()
        boundary=self.row()['review_batch_sources']
        before=json.loads((self.root/CLOSURE_HISTORY).read_bytes())
        verify_review_batch_sources(self.root,boundary,json.loads(json.dumps(before)))
        before['files']['sup/review_batch/sources.py']=boundary['helper']['sha256']
        with self.assertRaisesRegex(ValueError,'invalid review batch sources helper'):
            verify_review_batch_sources(self.root,boundary,before)

    def test_history_digest_matches_original_closure_member(self):
        closure=json.loads((self.root/CLOSURE_HISTORY).read_bytes())
        self.assertEqual(sha((self.root/SOURCES_HISTORY).read_bytes()),closure['files']['sup/review-batch.sh'])

    def test_sources_parent_chain_allows_later_shell_revision(self):
        self.declare()
        boundary=self.row()['review_batch_sources']
        source=self.root/'sup/review-batch.sh'
        source.write_bytes(source.read_bytes()+b'child')
        verify_review_batch_sources(self.root,boundary,json.loads((self.root/CLOSURE_HISTORY).read_bytes()),False)
        with self.assertRaisesRegex(ValueError,'changed beyond exact review source retention'):
            verify_review_batch_sources(self.root,boundary,json.loads((self.root/CLOSURE_HISTORY).read_bytes()),True)

    def test_sources_helper_live_bytes_skipped_when_child_follows(self):
        self.declare()
        row=self.row()
        generic=original.generic_row(row)
        parent=next(record for record in generic['revisions'] if record['id']=='sources-helper')
        helper=self.root/'sup/review_batch/sources.py'
        helper.write_bytes(helper.read_bytes()+b'child')
        child_sha=sha(helper.read_bytes())
        generic['revisions'].append({'id':'sources-helper-child','policy':'helper',
            'member':'sup/review_batch/sources.py','source_sha256':parent['destination_sha256'],
            'destination_sha256':child_sha,'reason':'later helper revision','parent':'sources-helper',
            'history_path':None,'history_sha256':None,'declaration':{}})
        closure_path=self.root/'sup/baloot/closure.json'
        closure=json.loads(closure_path.read_bytes())
        closure['files']['sup/review_batch/sources.py']=child_sha
        closure_path.write_text(json.dumps(closure,indent=2)+'\n')
        self._save_generic_and_repin(generic)
        cert=json.loads((self.root/'sup/baloot/extraction.json').read_bytes())
        verify_current_wiring(self.root,cert)


class ReviewBatchLedger(original.CurrentBalootWiring):
    def _before_ledger(self):
        row=self.row()
        before=json.loads((self.root/CLOSURE_HISTORY).read_bytes())
        before['files']['gate-summary.sh']=row['external_revision']['after_sha256']
        for name,member in row['review_boundary']['members'].items():
            before['files'][name]=member['current_sha256']
        before['files']['mergegate.sh']=row['enforcement_rollout']['member']['current_sha256']
        before['files']['sup/review-batch.sh']=row['review_batch_sources']['member']['current_sha256']
        before['files']['sup/review_batch/sources.py']=row['review_batch_sources']['helper']['sha256']
        return row,before

    def repin_ledger(self):
        row=self.row()
        closure_path=self.root/'sup/baloot/closure.json'
        closure=json.loads(closure_path.read_bytes())
        closure['files']['sup/review_batch/findings.py']=sha((self.root/'sup/review_batch/findings.py').read_bytes())
        closure_path.write_text(json.dumps(closure,indent=2)+'\n')
        self.repin_current()

    def test_schema_exact_delta_and_helper_digest_are_enforced(self):
        row,before=self._before_ledger()
        verify_review_batch_ledger(self.root,row['review_batch_ledger'],before)
        self.assertEqual(verify(self.root)['reconstruction'],'PASS')
        row,before=self._before_ledger()
        row['review_batch_ledger']['helper']['sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'invalid review batch ledger helper'):
            verify_review_batch_ledger(self.root,row['review_batch_ledger'],before)

    def test_ledger_complete_child_accepts_existing_findings_pin(self):
        row,before=self._before_ledger()
        raw=(self.root/'sup/review-batch.sh').read_bytes()
        history=self.root/'sup/baloot/history/before-review-findings-ledger-review-batch.sh.txt'
        history.write_bytes(raw)
        ledger=self.root/'sup/review_batch/ledger.py'
        ledger.write_bytes(b'ledger child\n')
        boundary={'schema':'baloot-review-batch-ledger-complete/v1','reason':'dormant test',
            'member':{'path':'sup/review-batch.sh','historical_sha256':sha(raw),'current_sha256':sha(raw)},
            'helpers':[row['review_batch_ledger']['helper'],
                       {'path':'sup/review_batch/ledger.py','sha256':sha(ledger.read_bytes())}]}
        verify_review_batch_ledger_complete(self.root,boundary,before)
        self.assertEqual(before['files']['sup/review_batch/findings.py'],boundary['helpers'][0]['sha256'])

    def test_ledger_complete_child_rejects_findings_pin_mismatch(self):
        row,before=self._before_ledger()
        raw=(self.root/'sup/review-batch.sh').read_bytes()
        history=self.root/'sup/baloot/history/before-review-findings-ledger-review-batch.sh.txt'
        history.write_bytes(raw)
        ledger=self.root/'sup/review_batch/ledger.py'
        ledger.write_bytes(b'ledger child\n')
        boundary={'schema':'baloot-review-batch-ledger-complete/v1','reason':'dormant test',
            'member':{'path':'sup/review-batch.sh','historical_sha256':sha(raw),'current_sha256':sha(raw)},
            'helpers':[{'path':'sup/review_batch/findings.py','sha256':'0'*64},
                       {'path':'sup/review_batch/ledger.py','sha256':sha(ledger.read_bytes())}]}
        with self.assertRaisesRegex(ValueError,'invalid review batch ledger complete helper'):
            verify_review_batch_ledger_complete(self.root,boundary,before)

    def test_ledger_complete_helper_live_check_uses_each_path_tip(self):
        row,before=self._before_ledger()
        raw=(self.root/'sup/review-batch.sh').read_bytes()
        (self.root/'sup/baloot/history/before-review-findings-ledger-review-batch.sh.txt').write_bytes(raw)
        ledger=self.root/'sup/review_batch/ledger.py'
        ledger.write_bytes(b'ledger child\n')
        boundary={'schema':'baloot-review-batch-ledger-complete/v1','reason':'dormant test',
            'member':{'path':'sup/review-batch.sh','historical_sha256':sha(raw),'current_sha256':sha(raw)},
            'helpers':[row['review_batch_ledger']['helper'],
                       {'path':'sup/review_batch/ledger.py','sha256':sha(ledger.read_bytes())}]}
        findings=self.root/'sup/review_batch/findings.py'
        findings.write_bytes(findings.read_bytes()+b'child')
        verify_review_batch_ledger_complete(
            self.root,boundary,before,True,{'sup/review_batch/findings.py':False})

    def test_ledger_complete_child_refuses_duplicate_ledger_pin(self):
        row,before=self._before_ledger()
        raw=(self.root/'sup/review-batch.sh').read_bytes()
        history=self.root/'sup/baloot/history/before-review-findings-ledger-review-batch.sh.txt'
        history.write_bytes(raw)
        ledger=self.root/'sup/review_batch/ledger.py'
        ledger.write_bytes(b'ledger child\n')
        boundary={'schema':'baloot-review-batch-ledger-complete/v1','reason':'dormant test',
            'member':{'path':'sup/review-batch.sh','historical_sha256':sha(raw),'current_sha256':sha(raw)},
            'helpers':[row['review_batch_ledger']['helper'],
                       {'path':'sup/review_batch/ledger.py','sha256':sha(ledger.read_bytes())}]}
        before['files']['sup/review_batch/ledger.py']=sha(ledger.read_bytes())
        with self.assertRaisesRegex(ValueError,'invalid review batch ledger complete helper'):
            verify_review_batch_ledger_complete(self.root,boundary,before)

    def test_verify_review_batch_ledger_runs_on_the_declared_tree(self):
        row,before=self._before_ledger()
        verify_review_batch_ledger(self.root,row['review_batch_ledger'],before)
        self.assertEqual(before['files']['sup/review_batch/findings.py'],
                         row['review_batch_ledger']['helper']['sha256'])

    def test_ledger_parent_chain_allows_later_shell_revision(self):
        row,before=self._before_ledger()
        boundary=row['review_batch_ledger']
        (self.root/'sup/review-batch.sh').write_bytes(
            (self.root/'sup/review-batch.sh').read_bytes()+b'child')
        verify_review_batch_ledger(self.root,boundary,before,False)
        with self.assertRaisesRegex(ValueError,'changed beyond exact review batch ledger delta'):
            verify_review_batch_ledger(self.root,boundary,self._before_ledger()[1],True)

    def test_ledger_helper_live_bytes_skipped_when_child_follows(self):
        row=self.with_ledger_complete()
        helper=self.root/'sup/review_batch/findings.py'
        helper.write_bytes(helper.read_bytes()+b'child')
        child_sha=sha(helper.read_bytes())
        findings=next(item for item in row['review_batch_ledger_complete']['helpers']
                      if item['path']=='sup/review_batch/findings.py')
        findings['sha256']=child_sha
        closure_path=self.root/'sup/baloot/closure.json'
        closure=json.loads(closure_path.read_bytes())
        closure['files']['sup/review_batch/findings.py']=child_sha
        closure_path.write_text(json.dumps(closure,indent=2)+'\n')
        self._save_generic_and_repin(original.generic_row(row))
        cert=json.loads((self.root/'sup/baloot/extraction.json').read_bytes())
        verify_current_wiring(self.root,cert)

    def test_exact_delta_rejects_tampered_review_batch_script(self):
        path=self.root/'sup/review-batch.sh'
        raw=path.read_bytes()
        path.write_bytes(raw+b'X')
        with self.assertRaisesRegex(ValueError,'changed baloot closure member|review-batch.sh changed beyond exact review batch ledger delta'):
            row,before=self._before_ledger()
            verify_review_batch_ledger(self.root,row['review_batch_ledger'],before)

    def test_history_snapshot_is_immutable(self):
        path=self.root/LEDGER_HISTORY
        raw=path.read_bytes()
        path.write_bytes(raw+b'X')
        row,before=self._before_ledger()
        with self.assertRaisesRegex(ValueError,'history differs from source revision'):
            verify_review_batch_ledger(self.root,row['review_batch_ledger'],before)

    def test_tampered_helper_and_wrong_helper_digest_are_rejected(self):
        helper=self.root/'sup/review_batch/findings.py'; raw=helper.read_bytes(); helper.write_bytes(raw+b'\n'); row,before=self._before_ledger()
        with self.assertRaisesRegex(ValueError,'changed baloot closure member|invalid review batch ledger helper'):verify_review_batch_ledger(self.root,row['review_batch_ledger'],before)
        helper.write_bytes(raw); row,before=self._before_ledger(); row['review_batch_ledger']['helper']['sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'invalid review batch ledger helper'):verify_review_batch_ledger(self.root,row['review_batch_ledger'],before)

    def test_ledger_boundary_rejects_helper_history_and_metadata_mutations(self):
        bad=((lambda b:b.update(schema='wrong'),'ledger schema'),(lambda b:b.pop('reason'),'ledger schema'),(lambda b:b.update(reason=''),'ledger schema'),(lambda b:b['member'].update(path='other'),'ledger member'))
        for change,error in bad:
            row,before=self._before_ledger(); change(row['review_batch_ledger'])
            with self.subTest(error=error),self.assertRaisesRegex(ValueError,error):verify_review_batch_ledger(self.root,row['review_batch_ledger'],before)
        row,before=self._before_ledger(); helper=self.root/'sup/review_batch/findings.py'; raw=helper.read_bytes(); helper.unlink(); target=self.root/'helper-copy'; target.write_bytes(raw); helper.symlink_to(target)
        with self.assertRaisesRegex(ValueError,'invalid review batch ledger helper'):verify_review_batch_ledger(self.root,row['review_batch_ledger'],before)
        helper.unlink(); helper.write_bytes(raw); row,before=self._before_ledger()
        before['files'][row['review_batch_ledger']['helper']['path']]=row['review_batch_ledger']['helper']['sha256']
        with self.assertRaisesRegex(ValueError,'invalid review batch ledger helper'):verify_review_batch_ledger(self.root,row['review_batch_ledger'],before)
        history=self.root/LEDGER_HISTORY; raw=history.read_bytes(); history.unlink(); target=self.root/'history-copy'; target.write_bytes(raw); history.symlink_to(target); row,before=self._before_ledger()
        with self.assertRaisesRegex(ValueError,'invalid review batch ledger history'):verify_review_batch_ledger(self.root,row['review_batch_ledger'],before)

    def test_unknown_ledger_fields_and_paths_are_rejected(self):
        row=self.row(); row['review_batch_ledger']['extra']=True
        with self.assertRaisesRegex(ValueError,'review batch ledger schema'):verify_review_batch_ledger(self.root,row['review_batch_ledger'],self._before_ledger()[1])
        row,before=self._before_ledger(); row['review_batch_ledger']['helper']['path']='other.py'
        with self.assertRaisesRegex(ValueError,'invalid review batch ledger helper'):verify_review_batch_ledger(self.root,row['review_batch_ledger'],before)

    def test_absent_optional_ledger_key_keeps_legacy_verification(self):
        row=self.row()
        row.pop('review_batch_ledger')
        self.save_row(row)
        closure_path=self.root/'sup/baloot/closure.json'
        closure=json.loads(closure_path.read_bytes())
        closure['files'].pop('sup/review_batch/findings.py')
        closure_path.write_text(json.dumps(closure,indent=2)+'\n')
        (self.root/'sup/review_batch/findings.py').unlink()
        self.repin_current()
        self.assertEqual(verify(self.root)['reconstruction'],'PASS')
