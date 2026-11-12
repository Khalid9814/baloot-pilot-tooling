"""Existing-PR scope admission must use the real chained owner grant."""
import json
import subprocess
import unittest

from sup.tests.test_polish3_b1_owner import Grants
from sup.tests.test_polish3_b1_prep import ROOT, function, section
from sup.nochange_preflight import packet_paths, outside


class Scope(Grants):
    repo_name = 'Khalid9814/baloot-platform'
    path = 'scripts/ci-parity-report-gates.test.mjs'

    def question(self, paths=None, pr=7):
        return f'Add to EXPECTED_FILES for {self.repo_name} #{pr}: {json.dumps(sorted(paths or [self.path]))}?'

    def record(self, **changes):
        record = dict(operation='scope', repo=self.repo_name, pr=7,
                      paths=[self.path], evidence_url='ledger:2026-11-12T00:00:00Z#L2312')
        record.update(changes)
        (self.root/'state/owner-scope-7').write_text(json.dumps(record))

    def scope(self, remote=False):
        code = function('owner_grant') + f'\nR={self.repo_name}\n'
        if remote:
            code += 'KW_S="$CASE/central"; KW_SSH=transport\ntransport(){ "$@"; }\n'
        return self.sh(code+'owner_grant scope 7 "" ""',
                       BALOOT_HOST='sknana' if remote else 'khalidWorks',
                       BALOOT_OWNER_LEDGER=str(self.root/'state/ledger'),
                       OWNER_CHAIN=str(self.root/'state/chain'))

    def packet(self):
        body = section('  _pb=$(gh pr view "$fixpr"', '  cp .autopilot/task-packet.md')
        return self.sh(function('owner_grant')+'\n'+function('repair_expected_files')+f'\nR={self.repo_name}\n'+'''
gh(){ case "$1" in api) printf 'source\n' ;; *) printf 'Fixture title\nTASK_CODE: FIXTURE\n' ;; esac; }
fix_escalate(){ echo "REFUSED $*"; }
'''+body, BALOOT_HOST='khalidWorks', BALOOT_OWNER_LEDGER=str(self.root/'state/ledger'),
                       OWNER_CHAIN=str(self.root/'state/chain'))

    def preflight(self):
        evidence = self.root/'work/evidence.md'
        evidence.write_text(f'Error in {self.path}:12\n')
        guidance = self.repo/'.autopilot/supervisor-guidance.md'
        guidance.write_text(f'Owner approved: Add to EXPECTED_FILES: {self.path}\n')
        result = subprocess.run(['python3', str(ROOT/'sup/nochange_preflight.py'), 'scope', str(evidence),
                               '--packet', str(self.repo/'.autopilot/task-packet.md'),
                               '--guidance', str(guidance)], cwd=self.repo, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_scope_positive_packet_and_receipt_are_idempotent(self):
        paths = [self.path, 'scripts/a.test.mjs', 'docs/سؤال "scope".md']
        self.evidence([self.question(paths)])
        self.record(paths=list(reversed(paths)))
        for _ in range(2):
            p = self.packet()
            self.assertEqual(p.returncode, 0, p.stderr)
            text = (self.repo/'.autopilot/task-packet.md').read_text()
            self.assertIn(self.path, text)
            self.assertIn('ledger:2026-11-12T00:00:00Z#L2312', text)
            self.assertEqual(packet_paths(text), sorted(paths+['source']))
            self.assertEqual(outside(paths, packet_paths(text), ''), [])
            self.assertEqual(self.preflight().stdout.strip(), '')
        receipts = list((self.root/'state/owner-grants').glob('scope-7-*.json'))
        self.assertEqual(len(receipts), 1)
        self.assertEqual(json.loads(receipts[0].read_text())['paths'], list(reversed(paths)))

    def test_scope_mismatched_question_record_and_answer_refuse(self):
        for changes, question, answer in [
                ({}, self.question().replace(': [', ':  ['), 'yes'),
                ({}, self.question(pr=8), 'yes'),
                ({'pr': 8}, self.question(), 'yes'),
                ({'repo': 'fork/repo'}, self.question(), 'yes'),
                ({'operation': 'continue'}, self.question(), 'yes'),
                ({'evidence_url': 'ledger:2026-11-12T00:00:00Z'}, self.question(), 'yes'),
                ({'evidence_url': 'ledger:2026-11-12T00:00:00Z#L2313'}, self.question(), 'yes'),
                ({}, self.question(), 'no'), ({}, self.question(), 'yes?')]:
            with self.subTest(changes=changes, question=question, answer=answer):
                self.evidence([question], [answer]); self.record(**changes)
                p = self.scope()
                self.assertNotEqual(p.returncode, 0, p.stdout)
                self.assertFalse((self.root/'state/owner-grants').exists())

    def test_scope_later_same_subject_supersedes_even_a_receipted_grant(self):
        self.evidence([self.question()]); self.record()
        self.assertEqual(self.scope().returncode, 0)
        # A changed path list is still the same PR scope subject.
        self.evidence([self.question(), self.question(['scripts/other.mjs'])], ['yes', 'no'])
        self.assertNotEqual(self.scope().returncode, 0)
        self.assertIn('REFUSED', self.packet().stdout)
        self.assertFalse((self.repo/'.autopilot/task-packet.md').exists())

    def test_scope_noncanonical_paths_and_symlinked_record_refuse(self):
        for path in ['../secret', '/tmp/file', 'scripts/../file', './file', 'a//b',
                     'a/', '.', 'scripts/*.mjs', 'scripts/a?.mjs', 'a[0]', 'a\\b', 'a\nfile']:
            with self.subTest(path=path):
                self.evidence([self.question([path])]); self.record(paths=[path])
                self.assertNotEqual(self.scope().returncode, 0)
        self.evidence([self.question()]); self.record()
        marker = self.root/'state/owner-scope-7'
        marker.rename(self.root/'state/target')
        marker.symlink_to(self.root/'state/target')
        self.assertNotEqual(self.scope().returncode, 0)
        self.assertIn('REFUSED', self.packet().stdout)
        self.assertFalse((self.repo/'.autopilot/task-packet.md').exists())

    def test_scope_prose_only_guidance_never_admits_path(self):
        p = self.packet()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.preflight().stdout.strip(), self.path)
        text = (self.repo/'.autopilot/task-packet.md').read_text()
        self.assertNotIn('ONLY if supervisor-guidance.md names it', text)

    def test_scope_remote_checks_central_state_and_transport_failure_refuses(self):
        self.evidence([self.question()]); self.record()
        central = self.root/'central'; central.mkdir()
        (self.root/'state/owner-scope-7').rename(central/'owner-scope-7')
        self.record(pr=8)  # Local stale state cannot grant or block remote scope.
        self.assertEqual(self.scope(remote=True).returncode, 0)
        self.assertEqual(len(list((central/'owner-grants').glob('scope-7-*.json'))), 1)
        self.assertFalse((self.root/'state/owner-grants').exists())
        record = json.loads((central/'owner-scope-7').read_text()); record['pr'] = 8
        (central/'owner-scope-7').write_text(json.dumps(record))
        self.assertNotEqual(self.scope(remote=True).returncode, 0)
        p = self.sh(function('owner_grant')+'\nKW_S="$CASE/central"; KW_SSH=false\nowner_grant scope 7 "" ""', BALOOT_HOST='sknana')
        self.assertNotEqual(p.returncode, 0)

    def test_scope_broken_chain_and_changed_receipt_refuse(self):
        self.evidence([self.question()]); self.record()
        chain = self.root/'state/chain'; saved = chain.read_text()
        chain.write_text(saved+'tampered\n')
        self.assertNotEqual(self.scope().returncode, 0)
        chain.write_text(saved)
        self.assertEqual(self.scope().returncode, 0)
        receipt = next((self.root/'state/owner-grants').glob('scope-7-*.json'))
        receipt.write_text('{}')
        self.assertNotEqual(self.scope().returncode, 0)

    def test_scope_symlinked_receipt_directory_and_receipt_refuse(self):
        self.evidence([self.question()]); self.record()
        directory = self.root/'state/owner-grants'
        target = self.root/'state/receipt-target'; target.mkdir()
        directory.symlink_to(target)
        self.assertNotEqual(self.scope().returncode, 0)
        directory.unlink()
        self.assertEqual(self.scope().returncode, 0)
        receipt = next(directory.glob('scope-7-*.json'))
        receipt.rename(target/'receipt')
        receipt.symlink_to(target/'receipt')
        self.assertNotEqual(self.scope().returncode, 0)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(Scope(name) for name in loader.getTestCaseNames(Scope) if name.startswith('test_scope_'))


if __name__ == '__main__':
    unittest.main()
