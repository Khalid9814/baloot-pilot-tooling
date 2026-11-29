import ast
import hashlib
import json
import os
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
        # AST proof was computed from 7334ea8 with CPython 3.12.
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
        moved_body = ast.dump(ast.Module(body=candidate.body, type_ignores=[]))
        self.assertEqual(
            hashlib.sha256(moved_body.encode()).hexdigest(),
            '7db86e0c671271f6e223d23afb807a5c11fd5e970d6711109b52068aa154d81b',
        )

    def test_wrapper_delegates_with_entry_namespace(self):
        sentinel = object()
        state = object()
        files = object()
        self.assertEqual(sg.custody.__code__.co_argcount, 3)
        self.assertIsNone(sg.custody.__defaults__)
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

    def _evidence_layout(self, root, pr='7', run='prep1.ABC'):
        state = root / 'state'
        state.mkdir()
        evidence = state / ('evidence-' + pr + '.md')
        evidence.write_text('literal evidence for ' + pr)
        identity = {
            'version': 1,
            'pr': int(pr),
            'head': 'a' * 40,
            'run': run,
            'sha256': hashlib.sha256(evidence.read_bytes()).hexdigest(),
        }
        Path(str(evidence) + '.identity.json').write_text(json.dumps(identity))
        return state

    def _claim_layout(self, state, pr='7', owner='sknana', working=None,
                      generation='b' * 32, pid=321):
        claim = state / ('claimlock-' + pr)
        claim.mkdir()
        (claim / 'holder').write_text(owner + ' ' + str(pid) + '\n')
        (claim / 'identity.json').write_text(
            json.dumps({'pid': pid, 'boot': 'boot-fixture', 'created': 50.0})
        )
        generation_path = claim / 'generation'
        generation_path.write_text(generation + '\n')
        os.utime(generation_path, (100, 100))
        if working is not None:
            (state / ('working-' + pr)).write_text(json.dumps(working))
        return claim

    def _producer_layout(self, state, run='prep1.ABC', head='a' * 40):
        receipt = state.parent / 'baloot-runs' / run / 'gate-run.json'
        receipt.parent.mkdir(parents=True)
        receipt.write_text(json.dumps({'complete': True, 'head': head}))
        os.utime(receipt, (200, 200))

    def _assert_real_layout(self, state, host, expected):
        record = sg.snapshot(state, host)
        self.assertIn('evidence-' + next(iter(expected)) + '.md.identity.json', record['files'])
        self.assertEqual(record['custody'], expected)
        self.assertEqual(moved.custody(sg.__dict__, state, record['files'], host), expected)

    def test_real_layout_custody_exact_values(self):
        with tempfile.TemporaryDirectory() as temp:
            state = self._evidence_layout(Path(temp))
            self._claim_layout(state)
            self._producer_layout(state)
            expected = {'7': {'claim': {'host': 'sknana',
                                        'identity': {'pid': 321, 'boot': 'boot-fixture', 'created': 50.0},
                                        'generation': 'b' * 32, 'since': 100.0},
                               'producer': {'host': 'sknana', 'run': 'prep1.ABC',
                                            'head': 'a' * 40, 'completed': 200.0},
                               'hold_blocked': True, 'leases': []}}
            self._assert_real_layout(state, 'sknana', expected)

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            state = self._evidence_layout(root)
            (root / 'outside-claim').mkdir()
            (state / 'claimlock-7').symlink_to(root / 'outside-claim')
            self._assert_real_layout(state, 'sknana',
                                     {'7': {'hold_blocked': False, 'leases': []}})

        with tempfile.TemporaryDirectory() as temp:
            state = self._evidence_layout(Path(temp))
            self._claim_layout(state, generation='not-a-generation')
            self._assert_real_layout(state, 'sknana',
                                     {'7': {'hold_blocked': True, 'leases': []}})

        with tempfile.TemporaryDirectory() as temp:
            state = self._evidence_layout(Path(temp))
            self._claim_layout(state, pid=-321)
            self._assert_real_layout(state, 'sknana',
                                     {'7': {'hold_blocked': True, 'leases': []}})

        with tempfile.TemporaryDirectory() as temp:
            state = self._evidence_layout(Path(temp))
            self._claim_layout(state, pid=0)
            self._assert_real_layout(state, 'sknana',
                                     {'7': {'hold_blocked': True, 'leases': []}})

        with tempfile.TemporaryDirectory() as temp:
            state = self._evidence_layout(Path(temp))
            self._claim_layout(state, working={'pid': 999})
            self._assert_real_layout(state, 'sknana',
                                     {'7': {'hold_blocked': True, 'leases': []}})

        with tempfile.TemporaryDirectory() as temp:
            state = self._evidence_layout(Path(temp))
            self._producer_layout(state, head='c' * 40)
            self._assert_real_layout(state, 'sknana',
                                     {'7': {'hold_blocked': False, 'leases': []}})

        with tempfile.TemporaryDirectory() as temp:
            state = self._evidence_layout(Path(temp))
            hold = state / 'ESCALATE-7.owner-hold'
            hold.write_text('owner approved\n')
            expected_hash = hashlib.sha256(hold.read_bytes()).hexdigest()
            self._assert_real_layout(state, 'sknana',
                                     {'7': {'hold_blocked': False, 'owner_hold': expected_hash,
                                            'leases': []}})

        with tempfile.TemporaryDirectory() as temp:
            state = self._evidence_layout(Path(temp))
            alert = {'expected_quarantine': {'version': 1, 'pr': '7', 'basis': 'fixture'}}
            (state / 'ALERTS-state-evidence-7.json').write_text(json.dumps(alert))
            self._assert_real_layout(state, 'sknana',
                                     {'7': {'hold_blocked': False,
                                            'expected_quarantine': alert['expected_quarantine'],
                                            'leases': []}})

        with tempfile.TemporaryDirectory() as temp:
            state = self._evidence_layout(Path(temp))
            leases = state / 'task-leases'
            leases.mkdir()
            (leases / 'a.json').write_text(json.dumps(
                {'pr': 7, 'host': 'sknana', 'run': 'prep1.ABC', 'identity': 'i',
                 'generation': 'g', 'phase': 'active'}))
            (leases / 'b.json').write_text(json.dumps({'pr': 7, 'phase': 'released'}))
            (leases / 'c.json').write_text('{')
            self._assert_real_layout(state, 'sknana',
                                     {'7': {'hold_blocked': False,
                                            'leases': [{'host': 'sknana', 'run': 'prep1.ABC',
                                                        'identity': 'i', 'generation': 'g',
                                                        'phase': 'active'}, {'invalid': True}]}})

        with tempfile.TemporaryDirectory() as temp:
            state = self._evidence_layout(Path(temp), pr='1726', run='none')
            retained = {'version': 1, 'pr': '1726', 'basis': 'central-owner-hold',
                        'hold_sha256': 'd' * 64, 'central_hashes': {'evidence-1726.md': 'e' * 64},
                        'worker_hashes': {'evidence-1726.md': 'f' * 64}}
            with patch.object(sg, 'retained_owner_hold', return_value=retained):
                expected = {'1726': {'hold_blocked': False, 'owner_hold': 'd' * 64,
                                     'expected_quarantine': retained, 'leases': []}}
                self._assert_real_layout(state, 'khalidWorks', expected)

    def test_authority_code_binds_every_package_module(self):
        import state_generation
        import sync_result
        from code_generation import capture_source_payload
        from sup.tests.test_p0_48b_cmdlink_payload import AUTHORITY_MEMBERS

        package_sources = sorted((SUP / 'state_generation_parts').glob('*.py'))
        expected_members = {'baloot-autopilot3/sup/state_generation.py'}
        expected_members.update('baloot-autopilot3/sup/' + path.relative_to(SUP).as_posix()
                                for path in package_sources)
        self.assertEqual(set(AUTHORITY_MEMBERS), expected_members)

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pilot = root / 'baloot-autopilot3'
            (pilot / 'sup/state_generation_parts').mkdir(parents=True)
            for path in [SUP / 'state_generation.py', *package_sources]:
                destination = pilot / 'sup' / path.relative_to(SUP)
                destination.write_bytes(path.read_bytes())
            payload = capture_source_payload(root, commit='a' * 40, pilot=pilot,
                                             tasks=root / 'codex-tasks')
            self.assertEqual(sync_result.authority_code(payload), sync_result.authority_code())

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            package = root / 'state_generation_parts'
            package.mkdir()
            files = {'state_generation.py': b'entry',
                     'state_generation_parts/__init__.py': b'init',
                     'state_generation_parts/custody.py': b'custody',
                     'state_generation_parts/policy.py': b'policy',
                     'state_generation_parts/future.py': b'future'}
            for name, content in files.items():
                (root / name).write_bytes(content)
            original = state_generation.__file__
            try:
                state_generation.__file__ = str(root / 'state_generation.py')
                expected = hashlib.sha256()
                for name in ('state_generation.py',
                             'state_generation_parts/__init__.py',
                             'state_generation_parts/custody.py',
                             'state_generation_parts/future.py',
                             'state_generation_parts/policy.py'):
                    expected.update(name.encode('utf-8'))
                    expected.update(b'\0')
                    expected.update(files[name])
                self.assertEqual(sync_result.authority_code(), expected.hexdigest())
            finally:
                state_generation.__file__ = original


if __name__ == '__main__':
    unittest.main()
