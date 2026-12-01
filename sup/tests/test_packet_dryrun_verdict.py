"""Mechanical scope classification and the real dry-run publication boundary."""
from sup.tests.packet_receipt_fixture import write_receipt, install_helpers
import json
import os
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup'))
import packet_dryrun_verdict as verdict

RULE = 'Changes to src/a.ts must also update scripts/check.py.'
PACKET = 'TASK_CODE: TEST\nEXPECTED_FILES: ["src/a.ts"]\nWORK_BRANCH: codex/old\n'


def finding(path='scripts/check.py', **changes):
    row = dict(path=path, action='CHANGE', required_change=True,
               rule=dict(path='AGENTS.md', line=2, quote=RULE), reason='Required consumer update')
    row.update(changes)
    return row


def response(*findings, notes=None):
    return json.dumps(dict(version=2, complete=True, blockers=[], findings=list(findings), notes=notes or []))


class Classification(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / 'repo'
        self.repo.mkdir()
        (self.repo / 'AGENTS.md').write_text('# Rules\n' + RULE + '\n')

    def classify(self, raw, packet=PACKET):
        return verdict.classify(raw, packet, self.repo)

    def test_only_mandatory_out_of_scope_repository_change_is_a_gap(self):
        required = finding()
        result = self.classify(response(required, finding('src/a.ts'), finding('README.md', required_change=False)))
        self.assertEqual(result['verdict'], 'SCOPE_GAPS')
        self.assertEqual(result['gaps'], [required])
        self.assertEqual(len(result['notes']), 2)

    def test_owner_index_external_ledger_and_lr123_prose_are_notes_across_branch_change(self):
        raw = response(finding('/home/khalid/work/codex-tasks/claude-ledger.md'),
                       finding('undetermined root-fix path'), finding('WORK_BRANCH metadata'),
                       finding('docs/input.md', action='READ'),
                       notes=['Root fix has not yet been determined', 'Branch metadata concern'])
        before = self.classify(raw)
        after = self.classify(raw, PACKET.replace('codex/old', 'codex/new'))
        self.assertEqual(before, after)
        self.assertEqual(before['verdict'], 'SCOPE_OK')
        self.assertEqual(before['gaps'], [])
        self.assertEqual(len(before['notes']), 6)

    def test_read_and_unchanged_inputs_are_notes_even_with_cited_rule(self):
        result = self.classify(response(finding(action='READ'), finding(action='NONE')))
        self.assertEqual(result['gaps'], [])
        self.assertEqual(len(result['notes']), 2)

    def test_path_boundaries_directories_globs_and_external_symlinks(self):
        external = Path(self.tmp.name) / 'external'
        external.write_text('outside')
        (self.repo / 'escape').symlink_to(external)
        (self.repo / 'docs').mkdir()
        paths = ('/tmp/file', '../outside', './file', 'src/../file', 'src//file',
                 'C:\\outside', 'https://example.com/a', 'src/*.py', '.git/config',
                 'escape', 'docs', 'docs/', 'an unresolved path')
        for path in paths:
            with self.subTest(path=path):
                result = self.classify(response(finding(path)))
                self.assertEqual(result['gaps'], [])
                self.assertEqual(len(result['notes']), 1)

    def test_absent_external_and_unverified_rule_citations_are_notes(self):
        outside = Path(self.tmp.name) / 'outside-rule'
        outside.write_text(RULE)
        (self.repo / 'linked-rule').symlink_to(outside)
        for rule in (None, dict(path='/tmp/rule', line=1, quote=RULE),
                     dict(path='../outside-rule', line=1, quote=RULE),
                     dict(path='linked-rule', line=1, quote=RULE),
                     dict(path='missing.md', line=1, quote=RULE),
                     dict(path='AGENTS.md', line=1, quote=RULE),
                     dict(path='AGENTS.md', line=2, quote='fabricated must-change rule')):
            with self.subTest(rule=rule):
                result = self.classify(response(finding(rule=rule)))
                self.assertEqual(result['gaps'], [])
                self.assertIn('citation', result['notes'][0]['reason'])

    def test_multiline_rule_and_new_repository_file_can_be_required(self):
        rule = dict(path='AGENTS.md', line=1, quote='# Rules\n' + RULE)
        result = self.classify(response(finding('new-file', rule=rule)))
        self.assertEqual(result['verdict'], 'SCOPE_GAPS')

    def test_canonical_result_ignores_duplicate_and_reordered_findings(self):
        gap, note = finding(), finding('src/a.ts')
        self.assertEqual(self.classify(response(gap, note, gap)), self.classify(response(note, gap)))

    def test_malformed_output_is_a_protocol_error_never_a_verdict(self):
        good = json.loads(response(finding()))
        invalid = ['SCOPE_OK', 'SCOPE_GAPS', '```json\n' + response() + '\n```',
                   response() + '\ntrailing prose', '[]', '{}',
                   '{"version":1,"version":1,"findings":[],"notes":[]}',
                   '{"version":NaN,"findings":[],"notes":[]}',
                   response().replace('"version": 2', '"version": true')]
        for key, value in (('version', 1), ('findings', {}), ('notes', [None]), ('verdict', 'SCOPE_OK')):
            invalid.append(json.dumps(dict(good, **{key: value})))
        for key, value in (('path', None), ('action', 'WRITE'), ('required_change', 'true'),
                           ('reason', ''), ('extra', 'ignored?')):
            invalid.append(response(finding(**{key: value})))
        for key, value in (('line', True), ('line', 0), ('quote', ''), ('path', [])):
            invalid.append(response(finding(rule=dict(good['findings'][0]['rule'], **{key: value}))))
        invalid.append(response(dict(path='scripts/check.py')))
        for raw in invalid:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.classify(raw)

    def test_expected_files_use_existing_packet_grammar_and_reject_ambiguity(self):
        for scope in ('EXPECTED_FILES: src/a.ts\n', 'EXPECTED_FILES:\n- `src/a.ts`\n',
                      'EXPECTED_FILES: [\n"src/a.ts"\n]\n\n## Notes\nDetails'):
            self.assertEqual(self.classify(response(finding('src/a.ts')), scope)['gaps'], [])
        for packet in ('TASK_CODE: TEST\n', 'EXPECTED_FILES: ["../escape"]\n',
                       'EXPECTED_FILES: ["src/a.ts", "src/a.ts"]\n',
                       'EXPECTED_FILES: src/a.ts\nEXPECTED_FILES: b.py\n'):
            with self.subTest(packet=packet), self.assertRaises(ValueError):
                self.classify(response(), packet)


class ShellIntegration(unittest.TestCase):
    def run_dryrun(self, answers, tool_rc=0, mutate=False, prior_output=False, replace_report=False):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pilot = root / 'pilot'
            (pilot / 'sup').mkdir(parents=True)
            (pilot / 'rules').mkdir()
            (pilot / 'rules/library-docs.md').write_text('fixture policy')
            install_helpers(pilot/'sup')
            shutil.copytree(ROOT/'sup/repair_lifecycle',pilot/'sup/repair_lifecycle',dirs_exist_ok=True)
            for name in ('packet-dryrun.sh', 'packet_dryrun_verdict.py', 'packet_fields.py',
                         'packet_scope.py', 'nochange_preflight.py', 'packet-hash.sh',
                         'preparation_stage.py', 'pr_lifecycle.py', 'task_terminal.py',
                         'task_custody.py', 'claim_identity.py'):
                (pilot / 'sup' / name).write_bytes((ROOT / 'sup' / name).read_bytes())
            packet = root / 'packet.md'
            packet.write_text(PACKET)
            (pilot / 'sup/isolate.py').write_text('''import json,os,sys
from pathlib import Path
root=Path(os.environ['FIXTURE_ROOT'])
counter=root/'calls'
count=int(counter.read_text()) if counter.exists() else 0
counter.write_text(str(count+1))
root.joinpath('prompt').write_text(sys.stdin.read())
answers=json.loads(os.environ['ANSWERS'])
answer=answers[min(count,len(answers)-1)]
if answer is not None: Path(sys.argv[sys.argv.index('-o')+1]).write_text(answer)
if os.environ['MUTATE']=='1': Path(os.environ['PACKET']).write_text('changed packet')
sys.exit(int(os.environ['TOOL_RC']))
''')
            bindir = root / 'bin'
            bindir.mkdir()
            # Real shell/parser/receipt flow, with no model/network/service actions.
            (bindir / 'git').write_text('''#!/bin/bash
if [[ "$*" == *"worktree add"* ]]; then
  for last; do :; done
  args=("$@")
  target=${args[${#args[@]}-2]}
  printf '# Rules\\n%s\\n' "$RULE" > "$target/AGENTS.md"
  if [ "$PRIOR_OUTPUT" = 1 ]; then printf '%s' "$VALID_OUTPUT" > "$target.out"; fi
fi
if [[ "$*" == *"rev-parse"* ]]; then printf '%040d\\n' 1; fi
exit 0
''')
            (bindir / 'gh').write_text('#!/bin/bash\nexit 0\n')
            (bindir / 'mv').write_text('''#!/bin/bash
/usr/bin/mv "$@" || exit $?
if [ "$REPLACE_REPORT" = 1 ] && [[ "$3" == *"/packet-dryrun/"* ]]; then
  printf 'another concurrent run\\n' > "$3"
fi
''')
            for binary in bindir.iterdir():
                binary.chmod(0o755)
            state = root / 'state'
            env = dict(os.environ, PATH=str(bindir) + ':' + os.environ['PATH'],
                       PILOT_ROOT=str(pilot), PILOT_REPO=str(root / 'base'), BALOOT_STATE=str(state),
                       FIXTURE_ROOT=str(root), ANSWERS=json.dumps(answers), TOOL_RC=str(tool_rc),
                       PACKET=str(packet), MUTATE=str(int(mutate)), RULE=RULE,
                       PRIOR_OUTPUT=str(int(prior_output)), VALID_OUTPUT=response(),
                       REPLACE_REPORT=str(int(replace_report)))
            result = subprocess.run(['bash', str(pilot / 'sup/packet-dryrun.sh'), str(packet)],
                                    env=env, text=True, capture_output=True, timeout=15)
            receipts = {p.name: p.read_text() for p in (state / 'packet-ok').glob('*')}
            reports = {p.name: p.read_text() for p in (state / 'packet-dryrun').glob('*')}
            return result, receipts, reports, int((root / 'calls').read_text())

    def test_notes_admit_with_bound_receipt_and_complete_parsed_report(self):
        result, receipts, reports, calls = self.run_dryrun([response(
            finding('/home/khalid/work/codex-tasks/claude-ledger.md'), notes=['Branch metadata'])])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(calls, 1)
        self.assertEqual(len(receipts), 1)
        name, receipt = next(iter(receipts.items()))
        self.assertRegex(name, r'^[0-9a-f]{64}$')
        row=json.loads(receipt)
        self.assertEqual(row['packet_sha256'],name)
        self.assertEqual(row['report']['gaps'], [])
        self.assertEqual(len(row['report']['notes']), 2)
        self.assertEqual(row['report'],json.loads(reports[name].split('\n',1)[1]))

    def test_real_gap_is_not_retried_and_report_records_exact_parsed_gap(self):
        gap = finding()
        result, receipts, reports, calls = self.run_dryrun([response(gap)])
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertEqual(calls, 1)
        self.assertFalse(receipts)
        self.assertEqual(len(reports), 1)
        report = next(iter(reports.values()))
        self.assertIn('dry run SCOPE_GAPS\n', report)
        self.assertEqual(json.loads(report.split('\n', 1)[1])['gaps'], [gap])

    def test_admission_uses_own_parsed_bytes_when_report_is_replaced(self):
        result, receipts, reports, calls = self.run_dryrun([response()], replace_report=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(calls, 1)
        self.assertEqual(list(reports.values()), ['another concurrent run\n'])
        receipt = next(iter(receipts.values()))
        self.assertEqual(json.loads(receipt)['report']['gaps'], [])

    def test_malformed_then_valid_is_retried_exactly_once(self):
        result, receipts, reports, calls = self.run_dryrun(['SCOPE_GAPS\nprose', response()])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(calls, 2)
        self.assertIn('DRYRUN_INFRA_RETRY', result.stderr)
        self.assertNotIn('SCOPE_GAPS', result.stdout)
        self.assertEqual(len(receipts), 1)

    def test_malformed_twice_is_infrastructure_failure_with_no_verdict_or_receipt(self):
        result, receipts, reports, calls = self.run_dryrun(['SCOPE_OK'])
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(calls, 2)
        self.assertIn('DRYRUN_INFRA_ERROR', result.stderr)
        self.assertFalse(result.stdout)
        self.assertFalse(receipts)
        self.assertFalse(reports)

    def test_missing_output_cannot_reuse_stale_valid_response(self):
        result, receipts, reports, calls = self.run_dryrun([None], prior_output=True)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(calls, 2)
        self.assertFalse(receipts)
        self.assertFalse(reports)

    def test_incomplete_or_blocked_inspection_never_publishes_admission(self):
        for changes in ({'complete': False}, {'blockers': ['Cannot read repository rules']}):
            with self.subTest(changes=changes):
                raw = json.dumps(dict(json.loads(response()), **changes))
                result, receipts, reports, calls = self.run_dryrun([raw])
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertEqual(calls, 2)
                self.assertIn('DRYRUN_INFRA_ERROR', result.stderr)
                self.assertFalse(receipts)
                self.assertFalse(reports)

    def test_tool_failure_is_infrastructure_even_with_valid_model_output(self):
        result, receipts, reports, calls = self.run_dryrun([response()], tool_rc=9)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(calls, 2)
        self.assertNotIn('SCOPE_OK', result.stdout)
        self.assertFalse(receipts)
        self.assertFalse(reports)

    def test_packet_mutation_cannot_publish_report_or_admission(self):
        result, receipts, reports, calls = self.run_dryrun([response()], mutate=True)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(calls, 1)
        self.assertFalse(receipts)
        self.assertFalse(reports)


if __name__ == '__main__':
    unittest.main()
