import ast
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SUP = ROOT / 'sup'
sys.path.insert(0, str(SUP))

import state_generation as sg
from state_generation_parts import custody as moved
from sup.checks.function_extraction import verify


class CustodyExtractionTests(unittest.TestCase):
    def test_custody_extraction_certificate_verifies(self):
        self.assertEqual(verify(ROOT, 'sup/state_generation.py',
                                'sup/state_generation_parts/extraction.json'), 12)
        self.assertEqual(verify(ROOT, 'sup/state_generation.py',
                                'sup/state_generation_parts/custody-extraction.json'), 1)
        entry_hash = hashlib.sha256((ROOT / 'sup/state_generation.py').read_bytes()).hexdigest()
        for certificate in ('extraction.json', 'custody-extraction.json'):
            record = json.loads((SUP / 'state_generation_parts' / certificate).read_text())
            self.assertEqual(record['entry_sha256'], entry_hash)
        names = [path.name for path in sorted((SUP / 'state_generation_parts').glob('*extraction.json'))]
        self.assertEqual(names, ['custody-extraction.json', 'extraction.json'])

    def test_moved_body_ast_matches_original(self):
        # AST proof was computed with CPython 3.12.
        source = subprocess.check_output(
            ['git', 'show', '7334ea841226fc3c6bb9ad490eae8e0f716486ed:sup/state_generation.py'],
            cwd=ROOT, text=True)
        original = next(n for n in ast.parse(source).body
                        if isinstance(n, ast.FunctionDef) and n.name == 'custody')
        candidate = next(n for n in ast.parse((SUP / 'state_generation_parts/custody.py').read_text()).body
                         if isinstance(n, ast.FunctionDef) and n.name == 'custody')

        class Reverse(ast.NodeTransformer):
            def visit_Subscript(self, node):
                self.generic_visit(node)
                if (isinstance(node.value, ast.Name) and node.value.id == '_module_context'
                        and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str)):
                    return ast.copy_location(ast.Name(node.slice.value, ast.Load()), node)
                return node

        candidate.args.posonlyargs = []
        candidate.args.args = candidate.args.args[1:]
        candidate = Reverse().visit(candidate)
        original_body = ast.dump(ast.Module(body=original.body, type_ignores=[]))
        moved_body = ast.dump(ast.Module(body=candidate.body, type_ignores=[]))
        self.assertEqual(hashlib.sha256(original_body.encode()).hexdigest(),
                         hashlib.sha256(moved_body.encode()).hexdigest())

    def test_wrapper_delegates_with_entry_namespace(self):
        sentinel = object()
        state = object()
        files = object()
        with patch.object(moved, 'custody', return_value=sentinel) as delegate:
            self.assertIs(sg.custody(state, files, 'host'), sentinel)
        delegate.assert_called_once_with(sg.__dict__, state, files, 'host')

    def test_custody_module_has_no_imports(self):
        tree = ast.parse((SUP / 'state_generation_parts/custody.py').read_text())
        self.assertFalse(any(isinstance(node, (ast.Import, ast.ImportFrom)) for node in ast.walk(tree)))

    def test_fresh_imports_do_not_cycle(self):
        for name in ('state_generation', 'state_generation_parts.custody'):
            result = subprocess.run([sys.executable, '-B', '-c', 'import ' + name], cwd=SUP,
                                    capture_output=True, text=True, timeout=20)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, '', ''))

    def test_real_layout_custody_exact_values(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            state = root / 'state'
            state.mkdir()
            (state / 'evidence-7.md').write_text('evidence')
            (state / 'evidence-7.md.identity.json').write_text('{}')
            record = sg.snapshot(state, 'sknana')
            self.assertIn('evidence-7.md.identity.json', record['files'])
            expected = {'7': {'hold_blocked': False, 'leases': []}}
            self.assertEqual(record['custody'], expected)
            self.assertEqual(moved.custody(sg.__dict__, state, record['files'], 'sknana'), expected)


if __name__ == '__main__':
    unittest.main()
