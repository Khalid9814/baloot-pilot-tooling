"""Destructive cleanup must retain uncertain ownership and stable process identity."""
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch, mock_open

SUP = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('b6_reap', SUP / 'reap.py')
r = importlib.util.module_from_spec(spec); spec.loader.exec_module(r)


class Reaper(unittest.TestCase):
    def test_f254_nested_recent_edit_is_not_idle(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); (root/'nested').mkdir(); (root/'nested'/'fresh').write_text('work')
            old = time.time()-3*r.DAY
            os.utime(root/'nested', (old, old)); os.utime(root, (old, old))
            self.assertGreater(r.newest_mtime(d), old+r.DAY)

    def test_f256_closed_fd_preserves_other_references(self):
        with patch.object(r.os, 'listdir', return_value=['1','2']), patch.object(r.os, 'readlink', side_effect=['/run/valuable', FileNotFoundError()]):
            self.assertEqual(r.fds(123), ['/run/valuable'])

    def test_f256_unreadable_live_fd_inventory_is_unknown(self):
        with patch.object(r.os, 'listdir', side_effect=PermissionError()):
            with self.assertRaises(PermissionError): r.fds(123)

    def test_f256_unknown_refs_protect_all_disk_candidates(self):
        with tempfile.TemporaryDirectory() as d, patch.object(r, 'fds', side_effect=PermissionError()), patch.object(r, 'say'):
            Path(d,'old').mkdir(); old=time.time()-3*r.DAY; os.utime(Path(d,'old'),(old,old))
            removed,_=r.disk(False, runs=d, repo=d+'/none', ps=[(123,'/',[], '',0)])
            self.assertEqual(removed,[]); self.assertTrue(Path(d,'old').is_dir())

    def test_f258_systemctl_transport_and_malformed_are_unknown(self):
        for rc,out in [(1,''),(1,'inactive\n0\n'),(0,'garbage\n0'),(0,'active\nnope'),(0,'inactive')]:
            with patch.object(r.subprocess,'run',return_value=subprocess.CompletedProcess([],rc,out,'bus unavailable')):
                self.assertEqual(r.unit_active_since('baloot-autopilot-main.service'),(None,0.0))
        with patch.object(r.subprocess,'run',return_value=subprocess.CompletedProcess([],0,'InactiveExitTimestampMonotonic=0\nActiveState=inactive\n','')):
            self.assertEqual(r.unit_active_since('baloot-autopilot-main.service'),(False,0.0))

    def test_f258_unknown_unit_never_signals_even_with_deleted_cwd(self):
        p=(123,'/gone (deleted)',['node','--test'], '/baloot-autopilot-main.service',0)
        killed=[]
        with patch.object(r,'say'):
            self.assertEqual(r.orphans(False,now=999999,ps=[p],unit_state=lambda _: (None,0),kill=lambda *a:killed.append(a)),[])
        self.assertEqual(killed,[])

    def test_f257_reused_pid_is_never_signalled(self):
        p=(123,'/gone',['node','--test'],'/baloot-autopilot-main.service',0)
        with patch.object(r.os,'pidfd_open',return_value=77), patch.object(r.os,'close'), patch.object(r,'process_identity',return_value=(*p[:4],1)), patch.object(r.signal,'pidfd_send_signal') as send:
            self.assertFalse(r.signal_owned(p))
            send.assert_not_called()

    def test_f257_owned_identity_uses_pidfd_without_numeric_kill(self):
        p=(123,'/gone',['node','--test'],'/baloot-autopilot-main.service',0)
        with patch.object(r.os,'pidfd_open',return_value=77), patch.object(r.os,'close') as close, patch.object(r,'process_identity',return_value=p), patch.object(r.signal,'pidfd_send_signal') as send, patch.object(r.os,'kill') as numeric:
            self.assertTrue(r.signal_owned(p)); send.assert_called_once_with(77,r.signal.SIGTERM)
            close.assert_called_once_with(77); numeric.assert_not_called()


if __name__ == '__main__': unittest.main()
