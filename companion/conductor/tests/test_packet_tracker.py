"""The overlap check consumes the shared two-issue stream without duplicate alerts."""
import contextlib
import copy
import importlib.util
import io
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from common import stamp

spec = importlib.util.spec_from_file_location('packet_overlap', ROOT.parent / 'devtools/overlapcheck.py')
overlap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(overlap)
COMMENTS = json.loads((ROOT / 'tests/fixtures/tracker-comments.json').read_text())


class PacketTrackerTests(unittest.TestCase):
    def run_check(self, now):
        reads = []
        def run(command, **kwargs):
            endpoint = command[-1]
            reads.append(endpoint)
            data = []
            for number in (1527, 929):
                if f'/issues/{number}/comments?' in endpoint:
                    data = copy.deepcopy(COMMENTS[str(number)])
            return SimpleNamespace(returncode=0, stdout=json.dumps(data), stderr='')
        output, code = io.StringIO(), 0
        with patch.object(overlap.subprocess, 'run', side_effect=run), \
                patch.object(overlap.time, 'time', return_value=stamp(now).timestamp()), \
                patch.object(sys, 'argv', ['overlapcheck.py', 'apps/api/a.ts']), contextlib.redirect_stdout(output):
            try:
                overlap.main()
            except SystemExit as exc:
                code = exc.code
        return code, output.getvalue(), reads

    def test_live_packet_on_new_issue_blocks_once_and_archive_is_also_read(self):
        code, output, reads = self.run_check('2026-10-31T11:00:00Z')
        self.assertEqual(code, 3)
        self.assertEqual(output.count('packet comment 152 '), 1)
        self.assertIn('/issues/1527/', reads[1])
        self.assertIn('/issues/929/', reads[2])

    def test_old_packet_stays_warning_at_the_existing_three_hour_cutoff(self):
        code, output, _ = self.run_check('2026-10-31T12:00:01Z')
        self.assertEqual(code, 0)
        self.assertIn('WARN', output)
        self.assertNotIn('RESULT: CONFLICT', output)


if __name__ == '__main__':
    unittest.main()
