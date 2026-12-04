"""Entry wiring and closure checks for the finding target helper."""
import os
import json
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = Path(os.environ.get('AUDIT8_B2_CLOUD', ROOT / 'baloot-autoreview-cloud.sh'))


class CloudReviewTargetsEntry(unittest.TestCase):
    def setUp(self):
        from sup.tests.test_audit8_b2_cloud import Cloud

        self.fixture = Cloud()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_stage_calls_the_helper_from_the_loader_directory(self):
        stage = (SOURCE.parent / 'sup/cloud_review/collect-results.sh').read_text()
        self.assertNotIn("<<'FINDINGS'", stage)

    def run_finding_case(self, finding, expected=None, files=None, extra='', missing_guidance=False):
        fixture = self.fixture
        fixture.busy()
        fixture.state['files'].update(files or {})
        comment = fixture.comment(extra=extra)
        body = comment['body'].replace(
            'REVIEW-FINDINGS: [{"path":"sup/example.py","line":12,"reason":"Concrete failure"}]',
            'REVIEW-FINDINGS: ' + json.dumps([finding]))
        if missing_guidance:
            body = body.replace('## Repair guidance\nRepair the concrete failure with a failing-first test.\n', '')
        comment['body'] = body
        fixture.state['comments'] = [comment]
        if finding.get('target') == 'base-file':
            helper = fixture.root / 'sup/cloud_review/finding_targets.py'
            implementation = helper.with_name('finding_targets_impl.py')
            helper.rename(implementation)
            helper.write_text(
                "import runpy, sys\nfrom pathlib import Path\n"
                "if not sys.argv[5].endswith('/autoreview/cloud/deployments/' + sys.argv[6] + '.json'):\n"
                "    raise SystemExit(1)\n"
                "runpy.run_path(str(Path(__file__).with_name('finding_targets_impl.py')), "
                "run_name='__main__')\n")
        result = fixture.run_bridge(MARK_OK='1', NODISPATCH='1')
        escalation = fixture.s / 'ESCALATE-reviewinvalid-7'
        if expected is None:
            self.assertTrue(escalation.is_file())
            self.assertEqual(escalation.read_text().split()[1], 'malformed-review')
        else:
            self.assertFalse(escalation.exists())
            evidence_path = fixture.s / 'evidence-7.md'
            self.assertTrue(evidence_path.is_file(), result.stdout + result.stderr +
                            (fixture.root / 'calls').read_text())
            evidence = evidence_path.read_text()
            self.assertIn(expected, evidence)

    def test_real_entry_routes_default_target_and_line_bound(self):
        self.run_finding_case({'path': 'sup/example.py', 'line': 20, 'reason': 'last'},
                              'sup/example.py:20: last')

    def test_real_entry_rejects_line_above_file_bound(self):
        self.run_finding_case({'path': 'sup/example.py', 'line': 21, 'reason': 'past end'})

    def test_real_entry_accepts_binary_line_one(self):
        self.run_finding_case({'path': 'sup/binary.bin', 'line': 1, 'reason': 'binary'},
                              'sup/binary.bin:1: binary', {'sup/binary.bin': 'a\u0000b'})

    def test_real_entry_rejects_binary_line_two(self):
        self.run_finding_case({'path': 'sup/binary.bin', 'line': 2, 'reason': 'binary'},
                              files={'sup/binary.bin': 'a\u0000b'})

    def test_real_entry_unsafe_path_reads_no_contents(self):
        self.run_finding_case({'path': '../outside', 'line': 1, 'reason': 'unsafe'})
        calls = [json.loads(line) for line in (self.fixture.root / 'calls').read_text().splitlines()]
        self.assertFalse(any('contents/' in ' '.join(call) for call in calls))

    def test_real_entry_rejects_missing_file(self):
        self.run_finding_case({'path': 'sup/missing.py', 'line': 1, 'reason': 'missing'})

    def test_real_entry_reads_pr_title(self):
        self.fixture.state['pr']['title'] = 'Review title'
        self.run_finding_case({'target': 'pr-title', 'line': 1, 'reason': 'title'},
                              'pr-title:1: title')

    def test_real_entry_reads_pr_body(self):
        self.fixture.state['pr']['body'] = 'first\nsecond'
        self.run_finding_case({'target': 'pr-body', 'line': 2, 'reason': 'body'},
                              'pr-body:2: body')

    def test_real_entry_accepts_base_file_bound_to_deployment(self):
        base = 'b' * 40
        self.fixture.state['pr']['files'] = [{'filename': 'sup/example.py'}]
        self.run_finding_case({'path': 'sup/example.py', 'target': 'base-file', 'base': base,
                               'line': 1, 'reason': 'base evidence'},
                              'sup/example.py:1 (base ' + base + '): base evidence')

    def test_real_entry_rejects_base_outside_deployment_snapshot(self):
        self.run_finding_case({'path': 'sup/example.py', 'target': 'base-file', 'base': 'd' * 40,
                               'line': 1, 'reason': 'wrong base'})

    def test_real_entry_rejects_schema_violation(self):
        self.run_finding_case({'path': 'sup/example.py', 'line': '1', 'reason': 'bad'})

    def test_real_entry_requires_repair_guidance(self):
        self.run_finding_case({'path': 'sup/example.py', 'line': 1, 'reason': 'x'},
                              missing_guidance=True)

    def test_missing_or_unreadable_helper_refuses_before_effects(self):
        fixture = self.fixture
        entry = fixture.root / 'bridge.sh'
        text = SOURCE.read_text()
        assignment = next(line for line in text.splitlines() if line.startswith('A='))
        replacement = (f'A={fixture.root}; AR=$A/autoreview; C=$AR/cloud; '
                       'S=$A/baloot-state; R=Khalid9814/baloot-platform')
        self.assertEqual(text.count(assignment), 1)
        text = text.replace(assignment, replacement)
        entry.write_text(text)
        helper = fixture.root / 'sup/cloud_review/finding_targets.py'
        helper.unlink()
        autoreview = fixture.root / 'autoreview'
        if autoreview.exists():
            from shutil import rmtree

            rmtree(autoreview)
        expected = 'cloud review: missing or invalid module: finding_targets.py\n'
        for mode in ('preview', 'live', 'source'):
            with self.subTest(mode=mode):
                if mode == 'source':
                    command = ['bash', '-c', 'source "$1" || exit $?; declare -F', '_', str(entry)]
                else:
                    command = ['bash', str(entry)]
                preview = mode != 'live'
                before = self.inventory(fixture.root)
                proc = subprocess.run(command, capture_output=True, text=True,
                                      env=dict(fixture.env, BALOOT2_SHADOW='1' if preview else '0'))
                self.assertEqual(proc.returncode, 1)
                self.assertEqual(proc.stderr, expected)
                self.assertEqual(proc.stdout, '')
                self.assertEqual(self.inventory(fixture.root), before)
                self.assertFalse(autoreview.exists())
        helper.mkdir()
        proc = subprocess.run(['bash', str(entry)], capture_output=True, text=True,
                              env=dict(fixture.env, BALOOT2_SHADOW='1'))
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stderr, expected)
        self.assertEqual(proc.stdout, '')

    def inventory(self, root):
        inventory = {}
        for path in root.rglob('*'):
            if path.is_dir():
                inventory[str(path.relative_to(root))] = ('directory', None)
            elif path.is_file():
                inventory[str(path.relative_to(root))] = ('file', path.read_bytes())
        return inventory

    def test_helper_is_loaded_from_the_entry_directory(self):
        helper = SOURCE.parent / 'sup/cloud_review/finding_targets.py'
        self.assertTrue(helper.is_file())
        stage = (SOURCE.parent / 'sup/cloud_review/collect-results.sh').read_text()
        self.assertIn('python3 "$CLOUD_REVIEW_DIR/finding_targets.py"', stage)
        self.assertNotIn('python3 "$A/sup/cloud_review/finding_targets.py"', stage)

    def test_entry_fence_requires_readability_before_first_source(self):
        entry = SOURCE.read_text()
        self.assertIn('[ ! -f "$CLOUD_REVIEW_DIR/finding_targets.py" ]', entry)
        self.assertIn('[ ! -r "$CLOUD_REVIEW_DIR/finding_targets.py" ]', entry)
        self.assertLess(entry.index('finding_targets.py" ]; then'),
                        entry.index('. "$CLOUD_REVIEW_DIR/candidates.sh"'))


if __name__ == '__main__':
    unittest.main()
