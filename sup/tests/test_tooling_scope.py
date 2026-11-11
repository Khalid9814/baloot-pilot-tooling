import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest

spec=importlib.util.spec_from_file_location('index',Path(__file__).resolve().parents[1]/'tooling-index.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class ScopeTests(unittest.TestCase):
 def test_only_requested_file_is_committed(self):
  with tempfile.TemporaryDirectory() as t:
   r=Path(t)/'tree';r.mkdir();gd=Path(t)/'git'
   subprocess.run(['git','init','--bare','-q',str(gd)],check=True)
   g=['git','--git-dir='+str(gd),'--work-tree='+str(r)]
   subprocess.run([*g,'config','user.name','test'],check=True)
   subprocess.run([*g,'config','user.email','test@local'],check=True)
   (r/'mine').write_text('my fix');(r/'other').write_text('other agent')
   m.snapshot(r,gd,'scoped',only=['mine'])
   self.assertEqual(subprocess.check_output([*g,'ls-tree','--name-only','HEAD'],text=True),'mine\n')
