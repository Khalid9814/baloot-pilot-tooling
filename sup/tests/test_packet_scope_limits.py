import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
COUNT_CAP = 128
BYTE_CAP = 16384
RESPONSE = json.dumps(dict(version=2, complete=True, blockers=[], findings=[], notes=[]))


def json_scope(paths, padding=0):
    value = json.dumps(paths, separators=(',', ':')) + (' ' * padding)
    return 'EXPECTED_FILES:' + value


def legacy_scope(paths, padding=0):
    return 'EXPECTED_FILES:' + ','.join(paths) + (' ' * padding)


class PacketScopeLimitTests(unittest.TestCase):
    def invoke(self, scope):
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            packet = temp / 'packet.txt'
            repo = temp / 'repo'
            response = temp / 'response.json'
            repo.mkdir()
            packet.write_text(scope + '\n', encoding='utf-8')
            response.write_text(RESPONSE, encoding='utf-8')
            env = dict(os.environ, BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='1',
                       PYTHONDONTWRITEBYTECODE='1')
            return subprocess.run(
                [sys.executable, '-B', str(ROOT / 'sup/packet_dryrun_verdict.py'),
                 str(packet), str(repo), str(response)], cwd=ROOT, env=env,
                text=True, capture_output=True, timeout=30)

    def assert_rejected(self, scope, diagnostic):
        result = self.invoke(scope)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(diagnostic, result.stderr)

    def assert_accepted(self, scope):
        result = self.invoke(scope)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('"verdict": "SCOPE_OK"', result.stdout)

    def test_cli_rejects_over_count_cap_for_json_and_legacy(self):
        paths = ['f' + str(i) for i in range(COUNT_CAP + 1)]
        self.assertLess(len(json_scope(paths).encode()), BYTE_CAP)
        self.assert_rejected(json_scope(paths), 'not an exact nonempty scope')
        self.assert_rejected(legacy_scope(paths), 'not an exact nonempty scope')
        at_cap = paths[:-1]
        self.assert_accepted(json_scope(at_cap))
        self.assert_accepted(legacy_scope(at_cap))

    def test_cli_rejects_over_byte_cap_for_json_and_legacy(self):
        one = ['f']
        json_base = json_scope(one)
        json_padding = BYTE_CAP - len(json_base.partition(':')[2].encode())
        self.assert_rejected(json_scope(one, json_padding + 1), 'not an exact nonempty scope')
        self.assert_accepted(json_scope(one, json_padding))
        legacy_base = legacy_scope(one)
        legacy_padding = BYTE_CAP - len(legacy_base.partition(':')[2].encode())
        self.assert_rejected(legacy_scope(one, legacy_padding + 1), 'not an exact nonempty scope')
        self.assert_accepted(legacy_scope(one, legacy_padding))

    def test_within_limits_keep_exact_json_and_legacy_forms(self):
        self.assert_accepted(json_scope(['src/a.py', 'src/b.py']))
        self.assert_accepted(legacy_scope(['src/a.py', 'src/b.py']))
        self.assert_rejected(json_scope(['src/a.py', 'src/a.py']), 'not an exact nonempty scope')
        self.assert_rejected(json_scope(['../outside']), 'not an exact nonempty scope')


if __name__ == '__main__':
    unittest.main()
