"""End-to-end bounds and validation checks for host dependency sync input."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]
SCRIPT = SUP / 'sync_dispatch.py'
sys.path.insert(0, str(SUP))
LIMIT = 64 * 1024
STATE = '/home/khalid/work/baloot-autopilot3/baloot-state'
COMMAND = (f'cat > {STATE}/host-deps-sknana.txt.tmp && mv '
           f'{STATE}/host-deps-sknana.txt.tmp {STATE}/host-deps-sknana.txt')
VALID = b'python3 present\ngit present\n'


class HostDepsBounds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)

    def invoke(self, payload):
        env = dict(os.environ, BALOOT_STATE=str(self.state), PYTHONDONTWRITEBYTECODE='1')
        env.pop('PYTHONPATH', None)
        return subprocess.run([sys.executable, '-B', str(SCRIPT), COMMAND], input=payload,
                              capture_output=True, env=env, timeout=30)

    def target(self, content=b'previous'):
        path = self.state / 'host-deps-sknana.txt'
        path.write_bytes(content)
        return path

    def assert_refused(self, payload, message, target):
        result = self.invoke(payload)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, ('REFUSE sync: ' + message + '\n').encode())
        self.assertEqual(target.read_bytes(), b'previous')
        self.assertFalse((self.state / 'host-deps-sknana.txt.tmp').exists())

    def test_limit_accepted_and_over_limit_refused(self):
        comment = b'#' + b'x' * (LIMIT - len(VALID) - 2) + b'\n'
        exact = VALID + comment
        target = self.target()
        result = self.invoke(exact)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(target.read_bytes(), exact)
        self.assertFalse((self.state / 'host-deps-sknana.txt.tmp').exists())
        target.write_bytes(b'previous')
        self.assert_refused(exact + b'\n', 'host dependency input exceeds byte limit', target)

    def test_invalid_utf8_refused(self):
        target = self.target()
        self.assert_refused(VALID + b'# invalid \xff\n', 'invalid host dependency encoding', target)

    def test_malformed_and_duplicate_lines_refused(self):
        target = self.target()
        for payload in (b'node: present\n', b'node present\nnode present\n'):
            with self.subTest(payload=payload):
                self.assert_refused(payload, 'invalid/duplicate host dependency observation', target)

    def test_comment_only_input_refused(self):
        target = self.target()
        self.assert_refused(b'# no observations\n\n', 'empty host dependency input', target)

    def test_refused_input_keeps_prior_file_and_no_temp(self):
        target = self.target()
        self.assert_refused(b'x' * (LIMIT + 1), 'host dependency input exceeds byte limit', target)


if __name__ == '__main__':
    unittest.main()
