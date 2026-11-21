"""Real CLI boundary tests for packet dry-run response snapshots."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SUP = ROOT / 'sup'
sys.path.insert(0, str(SUP))
SCRIPT = SUP / 'packet_dryrun_verdict.py'
PACKET_TEXT = 'TASK_CODE: TEST\nEXPECTED_FILES: ["src/a.ts"]\n'


def response(notes=None):
    return json.dumps(dict(version=2, complete=True, blockers=[], findings=[], notes=notes or []))


class ResponseBounds(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.packet = self.root / 'packet.md'
        self.packet.write_text(PACKET_TEXT)
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        self.output = self.root / 'response.json'

    def run_cli(self, output=None, timeout=5):
        env = dict(os.environ)
        env.pop('PYTHONPATH', None)
        env.update(BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='1', PYTHONDONTWRITEBYTECODE='1')
        return subprocess.run([sys.executable, '-B', str(SCRIPT), str(self.packet),
                               str(self.repo), str(output or self.output)], env=env,
                              capture_output=True, text=True, timeout=timeout)

    def refused(self, body, message):
        self.output.write_bytes(body)
        result = self.run_cli()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr.strip(), 'DRYRUN_INFRA_ERROR: ' + message)

    def test_response_byte_limit_accepts_limit_and_rejects_limit_plus_one(self):
        raw = response().encode()
        self.output.write_bytes(raw + b' ' * (262144 - len(raw)))
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['verdict'], 'SCOPE_OK')
        self.refused(raw + b' ' * (262145 - len(raw)), 'response exceeds 262144 bytes')

    def test_invalid_utf8_is_refused(self):
        self.refused(response().encode() + b'\xff', 'response is not valid UTF-8')

    def test_final_symlink_is_refused(self):
        target = self.root / 'target.json'
        target.write_text(response())
        self.output.symlink_to(target)
        result = self.run_cli()
        self.assertEqual((result.returncode, result.stdout, result.stderr.strip()),
                         (1, '', 'DRYRUN_INFRA_ERROR: response is not a regular file'))

    def test_fifo_is_refused_without_hanging(self):
        self.output.unlink(missing_ok=True)
        os.mkfifo(self.output)
        result = self.run_cli(timeout=3)
        self.assertEqual((result.returncode, result.stdout, result.stderr.strip()),
                         (1, '', 'DRYRUN_INFRA_ERROR: response is not a regular file'))

    def test_trailing_json_document_is_refused(self):
        self.refused((response() + ' {}').encode(), 'response is not one complete JSON document')

    def test_non_object_root_is_refused_by_schema(self):
        self.refused(b'[]', 'invalid response fields')

    def test_deep_json_is_refused_at_parser_boundary(self):
        raw = ('{"version":2,"complete":true,"blockers":[],"findings":[],"notes":[],"extra":' +
               '[' * 20000 + ']' * 20000 + '}').encode()
        self.refused(raw, 'response JSON nesting limit exceeded')

    def test_classification_uses_the_captured_snapshot_after_close(self):
        original = response(['original snapshot'])
        replacement = response(['replacement snapshot'])
        self.output.write_text(original)
        other = self.root / 'replacement.json'
        other.write_text(replacement)
        before_inode = self.output.stat().st_ino
        wrapper = r'''import os, runpy, sys
script, output, replacement, packet, repository = sys.argv[1:]
sys.path.insert(0, os.path.dirname(script))
real_close = os.close
fd_stat = None
def hooked_close(fd):
    global fd_stat
    try:
        is_response = os.fstat(fd).st_ino == fd_stat
    except OSError:
        is_response = False
    result = real_close(fd)
    if is_response:
        os.replace(replacement, output)
    return result
fd_stat = os.stat(output).st_ino
os.close = hooked_close
sys.argv = [script, packet, repository, output]
runpy.run_path(script, run_name='__main__')
'''
        env = dict(os.environ)
        env.pop('PYTHONPATH', None)
        env.update(BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='1', PYTHONDONTWRITEBYTECODE='1')
        result = subprocess.run([sys.executable, '-B', '-c', wrapper, str(SCRIPT), str(self.output),
                                 str(other), str(self.packet), str(self.repo)], env=env,
                               capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['notes'][0]['note'], 'original snapshot')
        self.assertNotEqual(self.output.stat().st_ino, before_inode)


if __name__ == '__main__':
    unittest.main()
