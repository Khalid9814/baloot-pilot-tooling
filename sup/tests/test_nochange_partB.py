from sup.tests.support.prep_source import read_prep
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class JobEvidence(unittest.TestCase):
    def run_enrichment(self, evidence, log, rc=0, repeat=False):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'evidence-42.md').write_text(evidence)
            (root / 'job.log').write_text(log)
            script = read_prep((ROOT / 'prep.sh'))
            start = script.find('nochange_job_evidence() {')
            self.assertNotEqual(start, -1, 'missing pre-launch job evidence function')
            end = script.index('\n# END nochange_job_evidence', start)
            function = script[start:end]
            shell = '''S=$TMPCASE; R=owner/repo
log() { :; }
gh() { printf '%s\\n' "$*" >> "$S/calls"; cat "$S/job.log"; return "$JOB_RC"; }
''' + function + '''
nochange_job_evidence 42 || exit $?
[ "${REPEAT:-0}" = 0 ] || nochange_job_evidence 42
'''
            proc = subprocess.run(['bash', '-c', shell], env=dict(os.environ, TMPCASE=tmp, JOB_RC=str(rc), REPEAT=str(int(repeat))), capture_output=True, text=True)
            return proc.returncode, (root / 'evidence-42.md').read_text(), (root / 'calls').read_text() if (root / 'calls').exists() else ''

    def test_extracts_failing_job_lines(self):
        rc, evidence, calls = self.run_enrichment('# Why (checks, now)\n- job 123 test https://github.com/a/b/actions/runs/1/job/123\n', 'noise\n✖ fails\nAssertionError: wrong\nnot ok 1 - test\n')
        self.assertEqual(rc, 0)
        for line in ('✖ fails', 'AssertionError: wrong', 'not ok 1 - test'):
            self.assertIn(line, evidence)
        self.assertIn('run view --job 123 --log', calls)

    def test_unavailable_log_is_not_accepted(self):
        rc, _, _ = self.run_enrichment('# Why (checks, now)\n- job 123 test\n', '', 1)
        self.assertNotEqual(rc, 0)

    def test_non_check_evidence_is_untouched(self):
        rc, evidence, calls = self.run_enrichment('# review\n- job 123\n', '✖ failure')
        self.assertEqual(rc, 0)
        self.assertEqual(evidence, '# review\n- job 123\n')
        self.assertEqual(calls, '')

    def test_repeated_enrichment_does_not_duplicate_findings(self):
        rc, evidence, _ = self.run_enrichment('# Why (checks, now)\n- job 123 test\n', '✖ fails\n', repeat=True)
        self.assertEqual(rc, 0)
        self.assertEqual(evidence.count('✖ fails'), 1)
