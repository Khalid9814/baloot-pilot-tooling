"""Reader bounds and file-type checks for generated lesson metadata."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import lesson_index as li

TEXT = '\nStanding lessons\n\n1. Keep the complete rule available to selection.\n'


class MetadataBounds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.rules = Path(self.tmp.name)
        (self.rules/'standing-lessons.md').write_text(TEXT)
        (self.rules/'standing-lessons.md.lock').touch()
        self.values = (li.bootstrap(TEXT), li.empty_core(), li.empty_routing())
        self.publish()

    def publish(self):
        for name, value in zip(li.FILES, self.values):
            (self.rules/name).write_text(json.dumps(value) + '\n')

    def cli(self):
        env = dict(os.environ, BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0',
                   PYTHONDONTWRITEBYTECODE='1')
        return subprocess.run([sys.executable, '-B', str(SUP/'lesson_select.py'),
                               'select', str(self.rules), '--role', 'prep', '--flow', '*'],
                              capture_output=True, text=True, env=env, timeout=30)

    def test_oversized_invalid_bytes_refuse_before_decode_for_each_member(self):
        for name in li.FILES:
            with self.subTest(name=name):
                self.publish()
                (self.rules/name).write_bytes(b'\xff' + b' ' * li.MAX_METADATA_BYTES)
                result = self.cli()
                self.assertEqual(result.returncode, 1)
                self.assertIn(f'{name} exceeds {li.MAX_METADATA_BYTES} byte limit', result.stderr)

    def test_exact_limit_valid_json_succeeds_and_one_byte_over_fails(self):
        name = li.FILES[1]
        base = json.dumps(li.empty_core()).encode()
        (self.rules/name).write_bytes(base + b' ' * (li.MAX_METADATA_BYTES - len(base)))
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Keep the complete rule', result.stdout)
        (self.rules/name).write_bytes(base + b' ' * (li.MAX_METADATA_BYTES + 1 - len(base)))
        result = self.cli()
        self.assertEqual(result.returncode, 1)
        self.assertIn(f'{name} exceeds {li.MAX_METADATA_BYTES} byte limit', result.stderr)

    def test_MUTATION_SINGLE_READ_short_reads_are_fully_consumed(self):
        expected = li.load_generation(self.rules)['generation']
        real_read = li.os.read

        def short_read(fd, size):
            return real_read(fd, min(size, 7))

        with patch.object(li.os, 'read', side_effect=short_read):
            actual = li.load_generation(self.rules)['generation']
        self.assertEqual(actual, expected)

        name = li.FILES[1]
        base = json.dumps(li.empty_core()).encode()
        (self.rules/name).write_bytes(
            base + b' ' * (li.MAX_METADATA_BYTES + 1 - len(base)))
        with patch.object(li.os, 'read', side_effect=short_read):
            with self.assertRaisesRegex(
                    ValueError,
                    f'{name} exceeds {li.MAX_METADATA_BYTES} byte limit'):
                li.load_generation(self.rules)

    def test_missing_member_and_symlink_refuse(self):
        name = li.FILES[0]
        valid_index = (self.rules/name).read_bytes()
        (self.rules/name).unlink()
        self.assertEqual(self.cli().returncode, 1)
        copy = self.rules/'index-copy.json'
        copy.write_bytes(valid_index)
        self.assertEqual(copy.read_bytes(), valid_index)
        (self.rules/name).symlink_to(copy)
        result = self.cli()
        self.assertEqual(result.returncode, 1)
        self.assertIn(name, result.stderr)

    def test_fifo_is_rejected_as_non_regular(self):
        name = li.FILES[2]
        (self.rules/name).unlink()
        os.mkfifo(self.rules/name)
        result = self.cli()
        self.assertEqual(result.returncode, 1)
        self.assertIn(f'{name} is not a regular file', result.stderr)


if __name__ == '__main__':
    unittest.main()
