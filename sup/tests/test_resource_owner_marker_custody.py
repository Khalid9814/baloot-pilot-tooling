"""Ownership-marker custody checks through the real resource lifetime CLI."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
SUP = ROOT / 'sup'


class ResourceOwnerMarkerCustody(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.script = self.root / 'resource_lifetime.py'
        shutil.copyfile(SUP / 'resource_lifetime.py', self.script)

    def tearDown(self):
        self.tmp.cleanup()

    def resource(self, name='resource'):
        path = self.root / name
        path.mkdir()
        return path

    def marker(self, path, row=None, raw=None):
        target = path / '.resource-owner.json'
        if raw is not None:
            target.write_bytes(raw)
        else:
            target.write_text(json.dumps(row or {
                'version': 1, 'path': str(path.absolute()), 'uid': os.getuid()
            }))
        return target

    def retire(self, path):
        env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'),
               'HOME': str(self.root), 'PYTHONPATH': str(SUP),
               'BALOOT_HOST': 'khalidWorks', 'BALOOT2_SHADOW': '1'}
        result = subprocess.run([sys.executable, '-B', str(self.script),
                                 'retire', str(path)], env=env, cwd=self.root,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=15, text=True)
        return result

    def refused(self, path):
        result = self.retire(path)
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertTrue(path.is_dir())

    def test_valid_marker_allows_retirement(self):
        path = self.resource()
        self.marker(path)
        self.assertEqual(self.retire(path).returncode, 0)
        self.assertFalse(path.exists())

    def test_oversized_marker_is_refused(self):
        path = self.resource()
        valid = json.dumps({'version': 1, 'path': str(path.absolute()),
                            'uid': os.getuid()}).encode()
        self.marker(path, raw=valid + b' ' * (4097 - len(valid)))
        self.refused(path)

    def test_malformed_marker_is_refused_without_traceback(self):
        path = self.resource()
        self.marker(path, raw=b'{')
        self.refused(path)

    def test_symlink_marker_is_refused(self):
        path = self.resource()
        external = self.root / 'external.json'
        external.write_text(json.dumps({'version': 1, 'path': str(path.absolute()),
                                        'uid': os.getuid()}))
        (path / '.resource-owner.json').symlink_to(external)
        self.refused(path)

    def test_fifo_marker_is_refused_promptly(self):
        path = self.resource()
        os.mkfifo(path / '.resource-owner.json')
        fd = os.open(path / '.resource-owner.json', os.O_RDWR | os.O_NONBLOCK)
        try:
            os.write(fd, json.dumps({'version': 1, 'path': str(path.absolute()),
                                     'uid': os.getuid()}).encode())
            self.refused(path)
        finally:
            os.close(fd)

    def test_invalid_utf8_is_refused(self):
        path = self.resource('resource-\ufffd')
        row = {'version': 1, 'path': str(path.absolute()), 'uid': os.getuid()}
        valid = json.dumps(row, ensure_ascii=False).encode('utf-8')
        self.assertIn(b'\xef\xbf\xbd', valid)
        self.marker(path, raw=valid.replace(b'\xef\xbf\xbd', b'\xff', 1))
        self.refused(path)

    def test_each_marker_identity_field_must_match(self):
        for field, value in (('version', 2), ('path', str(self.root / 'other')),
                             ('uid', os.getuid() + 1)):
            with self.subTest(field=field):
                path = self.resource(field)
                row = {'version': 1, 'path': str(path.absolute()),
                       'uid': os.getuid()}
                row[field] = value
                self.marker(path, row=row)
                self.refused(path)


if __name__ == '__main__':
    unittest.main()
