"""Direct regression coverage for the terminal mutex's own guards."""
import errno
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from task_close import records


class TaskCloseLockedGuards(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)

    def patched_member(self):
        return patch.object(records, 'member', side_effect=lambda state, name: Path(state) / name)

    def test_symlink_is_rejected_by_o_nofollow(self):
        target = self.state / 'target'
        target.write_text('unchanged')
        (self.state / '.claimlock.mutex').symlink_to(target)
        body = unittest.mock.Mock()

        with self.patched_member(), self.assertRaises(OSError) as raised:
            with records.locked(self.state):
                body()

        self.assertEqual(raised.exception.errno, errno.ELOOP)
        body.assert_not_called()
        self.assertEqual(target.read_text(), 'unchanged')

    def test_nonregular_fstat_result_is_rejected_and_fd_closed(self):
        mutex = self.state / '.claimlock.mutex'
        mutex.write_text('')
        real_stat = os.stat(mutex)
        fields = list(real_stat)
        fields[0] = stat.S_IFCHR | 0o600
        fake_stat = os.stat_result(fields)
        real_fstat = os.fstat
        body = unittest.mock.Mock()

        def fstat(fd):
            return fake_stat if fd != 0 else real_fstat(fd)

        def fd_count():
            return len(list(Path('/proc/self/fd').iterdir()))

        before = fd_count()
        with self.patched_member(), patch.object(records.os, 'fstat', side_effect=fstat):
            with self.assertRaisesRegex(ValueError, '^regular terminal mutex required$'):
                with records.locked(self.state):
                    body()
        self.assertEqual(fd_count(), before)
        body.assert_not_called()

    def test_regular_mutex_runs_body_and_new_file_has_mode_0600(self):
        body = unittest.mock.Mock()
        with self.patched_member():
            with records.locked(self.state):
                body()

        body.assert_called_once_with()
        mutex = self.state / '.claimlock.mutex'
        self.assertTrue(stat.S_ISREG(mutex.stat().st_mode))
        self.assertEqual(stat.S_IMODE(mutex.stat().st_mode), 0o600)


if __name__ == '__main__':
    unittest.main()
