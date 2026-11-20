import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from sup.launch_accounting import MAX_LOG_BYTES

SCRIPT = Path(__file__).resolve().parents[1] / 'launch_accounting.py'
ENV = dict(os.environ, BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='1')


class LaunchAccountingLogBoundsTests(unittest.TestCase):
    def invoke(self, log, offset, code, session=False):
        args = [sys.executable, '-B', str(SCRIPT)]
        if session:
            args.append('--session-ran')
        args.extend([str(log), str(offset), str(code)])
        return subprocess.run(args, env=ENV, capture_output=True, check=False).returncode

    def both(self, log, offset, code, session_result, failed_result):
        self.assertEqual(self.invoke(log, offset, code, session=True), 0 if session_result else 1)
        self.assertEqual(self.invoke(log, offset, code), 0 if failed_result else 1)

    def test_oversized_suffix_is_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 'run.log'
            banner = b'session id: fixture\n'
            log.write_bytes(banner + b'x' * (MAX_LOG_BYTES - len(banner)) + b'\n')
            self.assertEqual(log.stat().st_size, MAX_LOG_BYTES + 1)
            self.both(log, 0, 1, False, True)

    def test_truncated_tail_is_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            log = root / 'run.log'
            for marker in (b'session id: fixture',
                           f'ISOLATION mode=enforce run=r evidence={root}'.encode()):
                log.write_bytes(marker)
                self.both(log, 0, 1, False, True)

    def test_offset_bounds_only_current_segment(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 'run.log'
            prefix = b'x' * (MAX_LOG_BYTES + 20)
            segment = b'session id: current\n'
            log.write_bytes(prefix + segment)
            self.both(log, len(prefix), 1, True, False)

    def test_short_shadow_and_receipt_logs_keep_existing_semantics(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            log = root / 'run.log'
            for mode in ('enforce', 'prove'):
                marker = f'ISOLATION mode={mode} run=run1 evidence={root}\n'
                log.write_text(marker)
                valid = dict(mode=mode, run_id='run1', launcher_complete=True, exit_code=7)
                receipt = root / 'receipt.json'
                receipt.write_text(json.dumps(valid))
                self.both(log, 0, 7, True, False)
                for field, value in (('mode', 'shadow'), ('run_id', 'other'),
                                     ('launcher_complete', False), ('exit_code', 8)):
                    mismatch = dict(valid)
                    mismatch[field] = value
                    receipt.write_text(json.dumps(mismatch))
                    self.both(log, 0, 7, False, True)
            log.write_text('ISOLATION mode=shadow run=r evidence=unused\n'
                           'ISOLATION SHADOW INCOMPLETE: missing strace\n'
                           'session id: fixture\n')
            self.both(log, 0, 7, True, False)


if __name__ == '__main__':
    unittest.main()
