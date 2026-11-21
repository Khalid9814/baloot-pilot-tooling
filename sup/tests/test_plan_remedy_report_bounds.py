"""CLI regressions for bounded legacy chooser report capture."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ENTRY = Path(__file__).resolve().parents[1] / 'plan_remedy.py'
HOST_GATE = 'SKIP authoritative-host remedies only'
REGULAR = 'legacy chooser report must be a regular non-symlink file'
LIMIT = 'legacy chooser report exceeds 1048576 bytes'
COMPLETE = 'legacy chooser report must contain exactly one complete object'


class LegacyReportBoundsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.log = self.root / 'log'
        self.report = self.root / 'report'

    def invoke(self, report=None):
        self.log.unlink(missing_ok=True)
        env = dict(os.environ)
        env.pop('PYTHONPATH', None)
        env.update(BALOOT_LOG=str(self.log), BALOOT_HOST='sknana', BALOOT2_SHADOW='1')
        proc = subprocess.run([sys.executable, str(ENTRY), '--root', str(self.root),
                               '--report', str(report or self.report)],
                              env=env, capture_output=True, text=True, timeout=30)
        log = self.log.read_text() if self.log.exists() else ''
        return proc, log

    def write(self, text):
        self.report.write_text(text)
        return self.invoke()

    def assert_host_gate(self, result):
        proc, log = result
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(HOST_GATE, log)

    def assert_refusal(self, result, message):
        proc, log = result
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn('[plan-remedy] unknown: ERROR ' + message, log)
        self.assertNotIn(HOST_GATE, log)

    def test_one_complete_report_and_plain_text_lines_reach_host_gate(self):
        report = {'result': 'PACKET_REQUEST', 'packet_requests': [{'slice_id': 'X'}]}
        text = ('plan-next: no eligible work\n'
                'plan-next: chooser failed (exit 1)\n'
                'plan-next: ' + json.dumps(report) + '\n')
        self.assert_host_gate(self.write(text))

    def test_only_exact_prefix_is_parsed_and_no_match_is_ignored(self):
        record = 'plan-next: ' + json.dumps({'result': 'PACKET_REQUEST', 'packet_requests': [{'slice_id': 'X'}]})
        self.assert_host_gate(self.write(' prefix plan-next: {broken}\n' + record + '\n'))
        proc, log = self.write('plan-next: nope\n')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn(HOST_GATE, log)
        self.assertNotIn('ERROR', log)

    def test_multiple_actionable_records_refuse(self):
        record = 'plan-next: ' + json.dumps({'result': 'PACKET_REQUEST'})
        self.assert_refusal(self.write(record + '\n' + record), COMPLETE)

    def test_malformed_trailing_and_truncated_matching_records_refuse(self):
        for text in ('plan-next: {"result":"PACKET_REQUEST"} trailing\n',
                     'plan-next: {"result":"PACKET_REQUEST"'):
            with self.subTest(text=text):
                self.assert_refusal(self.write(text), COMPLETE)

    def test_over_limit_refuses(self):
        self.assert_refusal(self.write('x' * (1048576 + 1)), LIMIT)

    def test_final_symlink_refuses_but_symlinked_ancestor_is_allowed(self):
        target = self.root / 'regular-report'
        target.write_text('plan-next: ' + json.dumps({'result': 'PACKET_REQUEST', 'packet_requests': [{'slice_id': 'X'}]}) + '\n')
        link = self.root / 'link'
        link.symlink_to(target)
        self.assert_refusal(self.invoke(link), REGULAR)
        ancestor = self.root / 'ancestor'
        ancestor.symlink_to(self.root, target_is_directory=True)
        self.assert_host_gate(self.invoke(ancestor / 'regular-report'))

    def test_fifo_refuses_without_blocking(self):
        fifo = self.root / 'fifo'
        os.mkfifo(fifo)
        self.assert_refusal(self.invoke(fifo), REGULAR)

    def test_deep_json_refuses_without_traceback(self):
        self.assertLess(len('[' * 10000 + '0' + ']' * 10000), 1048576)
        nested = '[' * 10000 + '0' + ']' * 10000
        record = '{"result":"PACKET_REQUEST","packet_requests":[{"slice_id":"X"}],"nested":' + nested + '}'
        proc, log = self.write('plan-next: ' + record + '\n')
        self.assert_refusal((proc, log), COMPLETE)
        self.assertNotIn('Traceback', proc.stderr)


if __name__ == '__main__':
    unittest.main()
