"""Strict shared parsing for the repair round limit."""
import errno
import os
from pathlib import Path
import sys
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from repair_lifecycle.api import read_limit


class RepairRoundLimit(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name)
        self.path = self.state / 'fix-round-limit'

    def test_missing_file_defaults_to_five_and_valid_tokens_are_bounded(self):
        self.assertEqual(read_limit(self.state), 5)
        for token, expected in ((b'1', 1), (b'5\n', 5), (b'1000', 1000)):
            with self.subTest(token=token):
                self.path.write_bytes(token)
                self.assertEqual(read_limit(self.state), expected)

    def test_invalid_tokens_have_one_refusal(self):
        for token in (b'', b' 7', b'7 ', b'+5', b'-5', b'0', b'1001', b'5x',
                      b'5\r\n', '٥'.encode(), b'1' * 65):
            with self.subTest(token=token):
                self.path.write_bytes(token)
                with self.assertRaisesRegex(ValueError, '^invalid repair round limit$'):
                    read_limit(self.state)

    def test_final_component_symlink_is_refused_without_reading_target(self):
        target = self.state / 'target'
        target.write_bytes(b'5')
        self.path.symlink_to(target)
        with self.assertRaisesRegex(ValueError, '^invalid repair round limit$'):
            read_limit(self.state)
        self.assertEqual(target.read_bytes(), b'5')

    def test_non_loop_oserror_is_not_normalized(self):
        from unittest.mock import patch
        error = BlockingIOError(errno.EAGAIN, 'busy')
        with patch('repair_lifecycle.api.read', side_effect=error):
            with self.assertRaises(BlockingIOError) as raised:
                read_limit(self.state)
        self.assertIs(raised.exception, error)


if __name__ == '__main__':
    unittest.main()
