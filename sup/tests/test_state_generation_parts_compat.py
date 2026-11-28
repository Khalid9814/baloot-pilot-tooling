import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SUP = ROOT / 'sup'
if str(SUP) not in sys.path:
    sys.path.insert(0, str(SUP))

import state_generation as sg
import sync_result
from sup.checks.function_extraction import verify
from sup.tests import c2_fixture_runtime


class StateGenerationPartsCompat(unittest.TestCase):
    def test_public_wrappers_match_golden_policy_results(self):
        cases = {
            'two_way': [("evidence-7.md", True), ("last-block-2", True), ("x", False)],
            'central_epoch': [("pr-lifecycle-7.json", True), ("nochange-count-2", True), ("x", False)],
            'central_replica': [("guidance-7.md", True), ("pr-lifecycle-7.json", True), ("x", False)],
            'selected': [("ordinary/file", True), ("../x", False), ("/tmp/x", False),
                         ("wake-receipts/x", False), (".hidden", False), ("x.lock", False),
                         ("priority-task-a", False), ("focus-only.txt", False)],
            'sha': [(b"abc", hashlib.sha256(b"abc").hexdigest())],
            'evidence_pr': [("evidence-42.md", "42"), ("evidence-x.md", None)],
            'evidence_names': [("42", ("evidence-42.md", "evidence-42.md.identity.json"))],
            'revision': [({}, hashlib.sha256(b"{}").hexdigest())],
            'authoritative': [("evidence-42.md", "42", True), ("random", "42", False)],
            'terminal_authority': [({'files': {}, 'authority': {}}, None, set())],
            'pr_revision': [({'files': {}, 'authority': {}}, "42", hashlib.sha256(b"{}").hexdigest())],
            'bound_evidence': [({}, "42", {}, None, (), False)],
        }
        for name, rows in cases.items():
            fn = getattr(sg, name)
            for row in rows:
                args, expected = row[:-1], row[-1]
                with self.subTest(name=name, args=args):
                    self.assertEqual(fn(*args), expected)
        self.assertIs(sg.central_replica('guidance-7.md'), True)
        self.assertIs(sg.central_epoch('guidance-7.md'), False)
        with self.assertRaisesRegex(ValueError, '^invalid terminal task PR binding$'):
            sg.terminal_authority({'files': {'task-terminal/a.json': {'data': 'e30='},
                                                  'task-leases/a.json': {'data': 'e30='}}})

    def test_authority_code_binds_ordered_paths_and_bytes(self):
        import state_generation
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            files = {'state_generation.py': b'entry',
                     'state_generation_parts/__init__.py': b'init',
                     'state_generation_parts/policy.py': b'policy'}
            (root / 'state_generation_parts').mkdir()
            for name, data in files.items():
                (root / name).write_bytes(data)
            expected = hashlib.sha256()
            for name, data in files.items():
                expected.update(name.encode('utf-8'))
                expected.update(b'\0')
                expected.update(data)
            original_file = state_generation.__file__
            try:
                state_generation.__file__ = str(root / 'state_generation.py')
                self.assertEqual(sync_result.authority_code(), expected.hexdigest())
                baseline = sync_result.authority_code()
                for name in files:
                    target = root / name
                    saved = target.read_bytes()
                    target.write_bytes(saved + b'changed')
                    self.assertNotEqual(sync_result.authority_code(), baseline)
                    target.write_bytes(saved)
            finally:
                state_generation.__file__ = original_file

    def test_changed_package_refuses_with_exact_message(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'codex-tasks').mkdir()
            (root / 'codex-tasks/.ap3-current.json').write_text('{"generation":"g"}')
            state = root / 'project/state'
            state.mkdir(parents=True)
            manifest = {'code_generation': 'g', 'authority_code': 'wrong'}
            with self.assertRaisesRegex(ValueError,
                    '^state_generation.py authority code mismatch: worker rules differ from central$'):
                sync_result.check_exact_code(state, manifest, 'g')

    def test_fixture_installs_package_and_entry_imports(self):
        with tempfile.TemporaryDirectory() as temp:
            c2_fixture_runtime.install(temp)
            self.assertTrue((Path(temp) / 'state_generation_parts/policy.py').is_file())
            result = subprocess.run([sys.executable, '-B', '-c',
                                     'import state_generation; print(state_generation.selected("ok"))'],
                                    cwd=temp, env={k: v for k, v in os.environ.items() if k != 'PYTHONPATH'},
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, 'True\n', ''))

    def test_extraction_receipt_verifies(self):
        self.assertEqual(verify(ROOT, 'sup/state_generation.py',
                                'sup/state_generation_parts/extraction.json'), 12)


if __name__ == '__main__':
    unittest.main()
