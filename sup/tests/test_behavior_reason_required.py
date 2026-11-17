"""Behaviour revision certificates require a reviewable text reason."""
import ast
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile
import unittest

from sup.checks.function_extraction import verify as verify_functions
from sup.checks.landing_extraction import verify as verify_landing

ROOT = Path(__file__).resolve().parents[2]
INVALID_REASONS = (' ', True, 1, ['x'])


def copy_members(root, members):
    for rel in members:
        source = ROOT / rel
        target = root / rel
        if source.is_dir():
            shutil.copytree(source, target, ignore=shutil.ignore_patterns('__pycache__'))
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)


class BehaviorReasonRequired(unittest.TestCase):
    def function_fixture(self, root, reason):
        copy_members(root, ('sup/isolate.py', 'sup/isolate_parts', 'sup/checks'))
        cert = root / 'sup/isolate_parts/extraction.json'
        record = json.loads(cert.read_text())
        row = next(row for row in record['functions'] if 'behavior_body_sha256' in row)
        row['behavior_reason'] = reason
        cert.write_text(json.dumps(record))
        return lambda: verify_functions(root, 'sup/isolate.py', 'sup/isolate_parts/extraction.json')

    def landing_fixture(self, root, reason):
        copy_members(root, ('sup/landing.py', 'sup/landing_parts', 'sup/checks', 'sup/tests'))
        cert = root / 'sup/landing_parts/extraction.json'
        record = json.loads(cert.read_text())
        row = record['functions'][0]
        module = root / row['module']
        raw = module.read_bytes()
        fn = next(n for n in ast.parse(raw).body if isinstance(n, ast.FunctionDef) and n.name == row['name'])
        lines = raw.splitlines(keepends=True)
        body = b''.join(lines[fn.body[0].lineno - 1:fn.end_lineno])
        original = re.sub(rb"_module_context\['([A-Za-z_][A-Za-z_0-9]*)'\]", rb'\1', body)
        digest = hashlib.sha256(original).hexdigest()
        row['behavior_body_sha256'] = digest
        row['behavior_reason'] = reason
        cert.write_text(json.dumps(record))
        return lambda: verify_landing(root)

    def test_both_verifiers_reject_non_string_or_blank_reasons(self):
        for verifier_fixture in (self.function_fixture, self.landing_fixture):
            for reason in INVALID_REASONS:
                with self.subTest(verifier=verifier_fixture.__name__, reason=reason):
                    with tempfile.TemporaryDirectory() as tmp:
                        check = verifier_fixture(Path(tmp), reason)
                        with self.assertRaisesRegex(ValueError, 'function behavior revision needs a reason:'):
                            check()

    def test_both_verifiers_accept_a_valid_reason(self):
        for verifier_fixture in (self.function_fixture, self.landing_fixture):
            with self.subTest(verifier=verifier_fixture.__name__):
                with tempfile.TemporaryDirectory() as tmp:
                    self.assertTrue(verifier_fixture(Path(tmp), 'Reviewed change')())

    def test_landing_behavior_digest_takes_precedence_over_context_fix_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            copy_members(root, ('sup/landing.py', 'sup/landing_parts', 'sup/checks', 'sup/tests'))
            cert = root / 'sup/landing_parts/extraction.json'
            record = json.loads(cert.read_text())
            row = next(row for row in record['functions'] if 'context_fix_body_sha256' in row)
            module = root / row['module']
            raw = module.read_bytes()
            fn = next(n for n in ast.parse(raw).body if isinstance(n, ast.FunctionDef) and n.name == row['name'])
            lines = raw.splitlines(keepends=True)
            body = b''.join(lines[fn.body[0].lineno - 1:fn.end_lineno])
            original = re.sub(rb"_module_context\['([A-Za-z_][A-Za-z_0-9]*)'\]", rb'\1', body)
            row['behavior_body_sha256'] = hashlib.sha256(original).hexdigest()
            row['behavior_reason'] = 'Reviewed behavior revision'
            row['context_fix_body_sha256'] = '0' * 64
            cert.write_text(json.dumps(record))
            self.assertTrue(verify_landing(root))


if __name__ == '__main__':
    unittest.main()
