"""Legacy EXPECTED_FILES scopes must refuse repeated paths."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sup.packet_fields import parse_expected

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / 'sup' / 'nochange_preflight.py'


class LegacyExpectedFilesDuplicates(unittest.TestCase):
    def run_scope(self, packet_text):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            packet = root / 'packet.md'
            evidence = root / 'evidence.md'
            packet.write_text(packet_text, encoding='utf-8')
            evidence.write_text('No outside citations.\n', encoding='utf-8')
            env = dict(os.environ, BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0',
                       PYTHONDONTWRITEBYTECODE='1')
            return subprocess.run(
                [sys.executable, '-B', str(CLI), 'scope', str(evidence), '--packet', str(packet)],
                cwd=ROOT, env=env, text=True, capture_output=True, check=False)

    def test_comma_separated_duplicate_scope_is_unavailable(self):
        result = self.run_scope('EXPECTED_FILES: src/a.py, src/a.py\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'EXPECTED_FILES unavailable\n')

    def test_list_duplicate_scope_is_unavailable(self):
        result = self.run_scope('EXPECTED_FILES:\n- src/a.py\n- src/a.py\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'EXPECTED_FILES unavailable\n')

    def test_unique_legacy_scope_remains_admitted(self):
        result = self.run_scope('EXPECTED_FILES: src/a.py\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), '')
        self.assertNotIn('EXPECTED_FILES unavailable', result.stdout)

    def test_admission_rejects_duplicate_legacy_but_accepts_unique(self):
        paths, diagnostics = parse_expected(['EXPECTED_FILES: src/a.py, src/a.py'])
        self.assertIsNone(paths)
        self.assertTrue(diagnostics)
        paths, diagnostics = parse_expected(['EXPECTED_FILES: src/a.py'])
        self.assertEqual(paths, ['src/a.py'])
        self.assertEqual(diagnostics, [])


if __name__ == '__main__':
    unittest.main()
