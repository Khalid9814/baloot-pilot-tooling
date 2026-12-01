"""Mechanical S8 extraction proof; runs in a checkout or assembled generation."""
import ast
import difflib
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from sup.checks.cloud_follow_revision import historical_test

ROOT = Path(__file__).resolve().parents[2]
DOMAIN = ROOT/'sup/cloud_review'
ENTRY = ROOT/'baloot-autoreview-cloud.sh'
MODULES = ('candidates', 'claims', 'publication', 'followups', 'collect-results', 'dispatch')


def historical_member(path):
    revisions=json.loads((DOMAIN/'behavior-revisions.json').read_bytes())
    for revision in revisions:
        if path == revision['path']:
            old=(ROOT/revision['historical_path']).read_bytes()
            if hashlib.sha256(old).hexdigest()!=revision['historical_sha256']:
                raise ValueError('historical cloud behavior bytes differ')
            if hashlib.sha256((ROOT/path).read_bytes()).hexdigest()!=revision['current_sha256']:
                raise ValueError('current cloud behavior bytes differ')
            return old
    return (ROOT/path).read_bytes()


def assertion_inventory(data):
    tree = ast.parse(data)
    tests = sorted(node.name for node in ast.walk(tree)
                   if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith('test_'))
    assertions = [ast.dump(node, include_attributes=False) for node in ast.walk(tree)
                  if isinstance(node, ast.Assert) or
                  (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                   and node.func.attr.startswith('assert'))]
    return dict(tests=tests, assertions_sha256=hashlib.sha256('\n'.join(assertions).encode()).hexdigest())


class Extraction(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((DOMAIN/'extraction.json').read_text())

    def reconstruct(self):
        chunks = []
        offset = 0
        for row in self.manifest['ranges']:
            start, end = row['parent']
            a, b = row['destination']
            self.assertEqual(start, offset)
            self.assertGreater(end, start)
            member = historical_member(row['path'])
            if row['path'] != 'baloot-autoreview-cloud.sh':
                self.assertEqual([a, b], [0, len(member)], 'unaccounted module bytes')
            data = member[a:b]
            self.assertEqual(len(data), end-start)
            chunks.append(data)
            offset = end
        self.assertEqual(offset, self.manifest['parent_bytes'])
        parent = b''.join(chunks)
        self.assertEqual(hashlib.sha256(parent).hexdigest(), self.manifest['parent_sha256'])
        return parent

    def test_byte_ranges_reconstruct_parent_blob(self):
        parent = self.reconstruct()
        # Qualification copies have no Git database. The pinned digest remains
        # mandatory there; compare the immutable Git object too in source trees.
        git = subprocess.run(['git', '-C', str(ROOT), 'show',
                              self.manifest['parent_commit']+':'+self.manifest['parent_path']],
                             capture_output=True, env={k:v for k,v in os.environ.items()
                                                      if k not in ('GIT_DIR', 'GIT_WORK_TREE')})
        if git.returncode == 0:
            self.assertEqual(parent, git.stdout)

    def test_audited_wiring_diff(self):
        parent = self.reconstruct()
        skeleton = []
        for row in self.manifest['ranges']:
            a, b = row['parent']
            if row['path'] == 'baloot-autoreview-cloud.sh':
                skeleton.append(parent[a:b])
            else:
                skeleton.append(('# EXTRACTED '+row['path']+'\n').encode())
        delta = ''.join(difflib.unified_diff(b''.join(skeleton).decode().splitlines(True),
                                           ENTRY.read_text().splitlines(True),
                                           fromfile='extracted-parent', tofile='entry-with-wiring'))
        self.assertEqual(delta, (DOMAIN/'wiring.diff').read_text())
        expected = [f'. "$CLOUD_REVIEW_DIR/{name}.sh"' for name in MODULES]
        actual = [line for line in ENTRY.read_text().splitlines() if line.startswith('. "$CLOUD_REVIEW_DIR/')]
        self.assertEqual(actual, expected)

    def test_recursive_syntax_and_size(self):
        paths = [ENTRY, *DOMAIN.rglob('*.sh')]
        self.assertEqual({p.stem for p in paths if p != ENTRY}, set(MODULES))
        for path in paths:
            with self.subTest(path=path.name):
                result = subprocess.run(['bash', '-n', str(path)], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
        for path in [ENTRY, *DOMAIN.rglob('*'), *ROOT.glob('sup/tests/test_cloud_review*.py')]:
            if path.is_file():
                self.assertLessEqual(len(path.read_bytes().splitlines()), 600, str(path))
                if path.suffix == '.sh' and path != ENTRY:
                    self.assertEqual(path.stat().st_mode & 0o111, 0, str(path))

    def test_declare_f_comparison(self):
        parent = self.reconstruct()
        # Explicit complete definition ranges, including log/alog/observation
        # retained in the entry. No daemon/stage is evaluated by this probe.
        ranges = [(13, 37), (62, 77), (100, 115), (117, 189), (190, 242)]
        lines = parent.splitlines(keepends=True)
        before = b'\n'.join(b''.join(lines[a-1:b]) for a,b in ranges)
        retained = next(row for row in self.manifest['ranges']
                        if row['path'] == 'baloot-autoreview-cloud.sh' and
                        b'dispatch_outcome()' in ENTRY.read_bytes()[slice(*row['destination'])])
        # The retained region has initialization/effects around these definitions;
        # slice only the exact preserved definition bytes within that region.
        data = ENTRY.read_bytes()[slice(*retained['destination'])]
        begin = data.index(b'log(){'); end = data.index(b'SHADOW_LOG=')
        after = b'\n'.join([(DOMAIN/'candidates.sh').read_bytes(), data[begin:end],
                             *( historical_member('sup/cloud_review/'+name+'.sh')
                                for name in ('claims', 'publication', 'followups'))])
        with tempfile.TemporaryDirectory() as tmp:
            outputs = []
            for name, body in [('parent', before), ('split', after)]:
                path = Path(tmp)/name
                path.write_bytes(body+b'\ntrap - EXIT\ndeclare -f\n')
                result = subprocess.run(['bash', '--noprofile', '--norc', str(path)],
                                        capture_output=True, env={'PATH':os.environ['PATH']})
                self.assertEqual(result.returncode, 0, result.stderr.decode())
                outputs.append(result.stdout)
            self.assertEqual(outputs[0], outputs[1])
            self.assertIn(b'publish_followups ()', outputs[0])

    def test_current_claim_protocol_revision_preserves_original_extraction(self):
        revisions=json.loads((DOMAIN/'behavior-revisions.json').read_text())
        claims=next(row for row in revisions if row['path']=='sup/cloud_review/claims.sh')
        issue07=(ROOT/claims['historical_path']).read_bytes()
        issue07_revision=issue07.replace(b'claim.sh" claim ',b'claim.sh" claim-repair-v1 ')
        self.assertEqual(hashlib.sha256(issue07_revision).hexdigest(),claims['prior_current_sha256'])
        self.assertEqual(hashlib.sha256((DOMAIN/'claims.sh').read_bytes()).hexdigest(),claims['current_sha256'])
        self.assertNotEqual(issue07_revision,(DOMAIN/'claims.sh').read_bytes())

    def test_existing_test_ids_and_assertions_preserved(self):
        expected = json.loads((DOMAIN/'follow-tests.json').read_text())
        for name, inventory in expected.items():
            with self.subTest(path=name):
                current = (ROOT/'sup/tests'/name).read_bytes()
                self.assertEqual(assertion_inventory(historical_test(ROOT,name,current)), inventory)


if __name__ == '__main__':
    unittest.main()
