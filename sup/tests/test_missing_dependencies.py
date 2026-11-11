import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
import isolate

class MissingDependenciesTests(unittest.TestCase):
 def test_preflight_lists_psutil_without_traceback(self):
  with tempfile.TemporaryDirectory() as t,patch.dict(sys.modules,{'psutil':None}):
   self.assertEqual(isolate.preflight(Path(t)),'required Python dependency unavailable: psutil')
 def test_missing_executables_refuse_preflight(self):
  for missing in ('strace','bwrap','socat'):
   with tempfile.TemporaryDirectory() as t,patch.object(isolate.shutil,'which',side_effect=lambda n:None if n==missing else '/usr/bin/'+n):
    self.assertEqual(isolate.preflight(Path(t)),'required executable unavailable: '+missing)
 def test_enforce_and_prove_do_not_launch_without_psutil(self):
  from sup.tests.test_isolation import fixture_config
  for mode,flag in [('enforce',[]),('shadow',['--prove'])]:
   with tempfile.TemporaryDirectory() as t:
    root=Path(t);(root/'isolation-mode').write_text(mode)
    with patch.object(isolate,'STATE',root),patch.object(isolate,'configuration',return_value=fixture_config(root)), \
         patch.dict(sys.modules,{'psutil':None}),patch.object(sys,'argv',['isolate.py',*flag,'--','codex','exec','-C','/fixture','-']), \
         patch.object(isolate,'guarded_popen') as launch,contextlib.redirect_stderr(io.StringIO()) as err:
     self.assertEqual(isolate.main(),125);launch.assert_not_called();self.assertNotIn('Traceback',err.getvalue())
    receipt=json.loads(next(root.glob('isolation/*/receipt.json')).read_text())
    self.assertIn('psutil',receipt['reason']);self.assertFalse(receipt['launcher_complete'])
 def test_guardian_without_site_packages_only_falls_back_in_shadow(self):
  with tempfile.TemporaryDirectory() as t:
   root=Path(t);marker=root/'pids'
   child=('import subprocess,sys,os; from pathlib import Path; '
          'p=subprocess.Popen([sys.executable,"-c","import time;time.sleep(60)"],start_new_session=True); '
          'Path('+repr(str(marker))+').write_text(str(p.pid)); sys.exit(7)')
   for shadow,expected in [(False,125),(True,7)]:
    rd,wr=os.pipe()
    try:
     cmd=[sys.executable,'-S',str(SUP/'isolation_guard.py'),*(['--shadow'] if shadow else []),str(rd),sys.executable,'-c',child]
     p=subprocess.Popen(cmd,pass_fds=(rd,),stdout=subprocess.PIPE,stderr=subprocess.PIPE)
     out,err=p.communicate(timeout=10);self.assertEqual(p.returncode,expected,err.decode())
     self.assertNotIn(b'Traceback',err)
     if not shadow:self.assertIn(b'psutil',err);self.assertFalse(marker.exists())
     else:self.assertFalse(Path('/proc/'+marker.read_text()).exists(),'detached task survived fallback cleanup')
    finally:os.close(rd);os.close(wr)
