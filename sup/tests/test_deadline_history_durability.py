import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sup import health_invariants


class DeadlineHistoryDurabilityTests(unittest.TestCase):
    def make_history(self, root):
        state = root / 'state'
        state.mkdir()
        path = state / 'deadlines.json'
        path.write_text('{broken')
        env = patch.dict(os.environ, {
            'BALOOT_STATE': str(state), 'BALOOT_HOST': 'khalidWorks',
            'BALOOT2_SHADOW': '0',
        })
        env.start()
        self.addCleanup(env.stop)
        history = health_invariants.DeadlineHistory(path)
        self.assertTrue(history.corrupt)
        return history, path

    def test_finish_fsyncs_parent_directory_after_replace(self):
        with tempfile.TemporaryDirectory() as directory:
            history, path = self.make_history(Path(directory))
            real_open, real_fsync = os.open, os.fsync
            real_replace, real_close = os.replace, os.close
            events = []

            def opened(name, flags, *args, **kwargs):
                fd = real_open(name, flags, *args, **kwargs)
                events.append(('open-dir', Path(name)))
                return fd

            def fsynced(fd):
                is_dir = stat.S_ISDIR(os.fstat(fd).st_mode)
                events.append(('fsync-dir' if is_dir else 'fsync-file', fd))
                return real_fsync(fd)

            def replaced(src, dst):
                events.append(('replace', Path(dst)))
                return real_replace(src, dst)

            def closed(fd):
                is_dir = stat.S_ISDIR(os.fstat(fd).st_mode)
                events.append(('close-dir' if is_dir else 'close-file', fd))
                return real_close(fd)

            with patch.object(os, 'open', opened), patch.object(os, 'fsync', fsynced), \
                    patch.object(os, 'replace', replaced), patch.object(os, 'close', closed):
                self.assertEqual(history.finish('detector', True), 1)

            self.assertEqual(json.loads(path.read_text()), {'detector': 1})
            names = [event[0] for event in events]
            self.assertEqual(names, ['fsync-file', 'replace', 'open-dir', 'fsync-dir', 'close-dir'])
            self.assertTrue(history.corrupt is False)

    def test_directory_fsync_failure_propagates_and_keeps_corrupt(self):
        with tempfile.TemporaryDirectory() as directory:
            history, path = self.make_history(Path(directory))
            real_open, real_fsync, real_close = os.open, os.fsync, os.close

            def failing_fsync(fd):
                if stat.S_ISDIR(os.fstat(fd).st_mode):
                    raise OSError('directory sync failed')
                return real_fsync(fd)

            with patch.object(os, 'open', wraps=real_open), \
                    patch.object(os, 'fsync', failing_fsync), \
                    patch.object(os, 'close', wraps=real_close):
                with self.assertRaisesRegex(OSError, 'directory sync failed'):
                    history.finish('detector', True)
            self.assertTrue(history.corrupt)
            self.assertEqual(json.loads(path.read_text()), {'detector': 1})


if __name__ == '__main__':
    unittest.main()
