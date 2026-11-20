"""Bounded Node pin reads are exercised through the production CLI."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
CAP = 16384


class NodePinBounds(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='node-pin-bounds-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root/'install').mkdir()
        ci = self.root/'sup/ci'
        ci.mkdir(parents=True)
        shutil.copy2(ROOT/'sup/ci/install_node.py', ci/'install_node.py')
        shutil.copy2(ROOT/'sup/ci/install_codex.py', ci/'install_codex.py')
        shutil.copy2(ROOT/'sup/ci/node-pins.json', ci/'node-pins.json')
        shutil.copy2(ROOT/'sup/isolation_policy.py', self.root/'sup/isolation_policy.py')
        self.pins = ci/'node-pins.json'
        self.marker = self.root/'opener-called'
        self.hook = self.root/'hook'
        self.hook.mkdir()
        (self.hook/'sitecustomize.py').write_text(
            "import os, urllib.request\n"
            "class Tripwire:\n"
            " def open(self, url, timeout=0):\n"
            "  open(os.environ['NODE_OPENER_MARKER'], 'w').write(url)\n"
            "  raise RuntimeError('external opener reached')\n"
            "def blocked(*args, **kwargs): return Tripwire()\n"
            "urllib.request.build_opener = blocked\n")
        self.pin = json.loads((ROOT/'sup/ci/node-pins.json').read_text())

    def document(self, size):
        raw = json.dumps(self.pin, separators=(',', ':')).encode()
        self.assertLessEqual(len(raw), size)
        return raw + b' ' * (size-len(raw))

    def invoke(self, timeout=10):
        env = dict(os.environ)
        env['PYTHONPATH'] = str(self.hook)
        env['NODE_OPENER_MARKER'] = str(self.marker)
        return subprocess.run(
            [sys.executable, '-B', str(self.root/'sup/ci/install_node.py'),
             '--root', str(self.root/'install')], cwd=self.root, env=env,
            capture_output=True, text=True, timeout=timeout)

    def assert_refused(self, message):
        result = self.invoke()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(message, result.stderr)
        self.assertFalse(self.marker.exists())
        self.assertFalse((self.root/'install/node').exists())

    def test_valid_over_limit_pin_refuses_before_opener(self):
        self.pins.write_bytes(self.document(CAP+1))
        self.assert_refused('Node pin exceeds 16384 bytes')

    def test_oversized_malformed_pin_reports_size_refusal_first(self):
        self.pins.write_bytes(b'{' + b'x' * CAP)
        self.assert_refused('Node pin exceeds 16384 bytes')

    def test_exact_limit_valid_pin_is_still_accepted(self):
        self.pins.write_bytes(self.document(CAP))
        result = self.invoke()
        self.assertNotIn('Node pin exceeds 16384 bytes', result.stderr)
        self.assertTrue(self.marker.exists(), result.stderr)
        self.assertIn('external opener reached', result.stderr)

    def test_symlink_pin_refuses_before_opener(self):
        actual = self.root/'valid-pin.json'
        actual.write_bytes(json.dumps(self.pin).encode())
        self.pins.unlink()
        self.pins.symlink_to(actual)
        self.assert_refused('Node pin symlink refused (ELOOP)')

    def test_fifo_pin_without_writer_refuses_before_timeout(self):
        self.pins.unlink()
        os.mkfifo(self.pins)
        self.assert_refused('Node pin is not a regular file')


if __name__ == '__main__':
    unittest.main()
