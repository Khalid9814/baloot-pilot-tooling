"""Reviewed behaviour revisions in the landing extraction certificate."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile
import unittest

from sup.checks.landing_extraction import verify

ROOT = Path(__file__).resolve().parents[2]
NAME = 'companion_inventory'


def copy_tree(dest):
    for rel in ('sup/landing.py', 'sup/landing_parts', 'sup/checks', 'sup/tests'):
        src = ROOT / rel
        out = dest / rel
        if src.is_dir():
            shutil.copytree(src, out, ignore=shutil.ignore_patterns('__pycache__'))
        else:
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, out)


class LandingExtractionRevisions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        copy_tree(self.root)
        self.cert = self.root / 'sup/landing_parts/extraction.json'
        self.record = json.loads(self.cert.read_text())
        self.row = next(r for r in self.record['functions'] if r['name'] == NAME)
        self.module = self.root / self.row['module']

    def tearDown(self):
        self.tmp.cleanup()

    def change_body(self):
        text = self.module.read_text()
        marker = 'def ' + NAME + '('
        start = text.index(marker)
        end = text.index('\n', start) + 1
        text = text[:end] + '    pass  # reviewed behaviour change\n' + text[end:]
        self.module.write_text(text)
        raw = self.module.read_bytes()
        import ast
        fn = next(n for n in ast.parse(raw).body if isinstance(n, ast.FunctionDef) and n.name == NAME)
        lines = raw.splitlines(keepends=True)
        body = b''.join(lines[fn.body[0].lineno - 1:fn.end_lineno])
        original = re.sub(rb"_module_context\['([A-Za-z_][A-Za-z_0-9]*)'\]", rb'\1', body)
        return hashlib.sha256(original).hexdigest()

    def save(self):
        self.cert.write_text(json.dumps(self.record, indent=2))

    def test_unrecorded_body_change_refuses(self):
        self.change_body()
        with self.assertRaisesRegex(ValueError, 'changed function body: ' + NAME):
            verify(self.root)

    def test_recorded_revision_with_reason_is_accepted(self):
        self.row['behavior_body_sha256'] = self.change_body()
        self.row['behavior_reason'] = 'fixture: reviewed change'
        self.save()
        self.assertGreater(verify(self.root)['functions'], 40)

    def test_revision_without_reason_refuses(self):
        self.row['behavior_body_sha256'] = self.change_body()
        self.save()
        with self.assertRaisesRegex(ValueError, 'needs a reason: ' + NAME):
            verify(self.root)

    def test_wrong_revision_digest_refuses(self):
        self.change_body()
        self.row['behavior_body_sha256'] = '0' * 64
        self.row['behavior_reason'] = 'fixture: wrong digest'
        self.save()
        with self.assertRaisesRegex(ValueError, 'changed function body: ' + NAME):
            verify(self.root)


if __name__ == '__main__':
    unittest.main()
