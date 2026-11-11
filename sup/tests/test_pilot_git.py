import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
from isolation_policy import configuration,surface,verify_git_config
import pilot_git

class PilotGitTests(unittest.TestCase):
 def test_writer_planted_exec_vectors_never_execute_on_host(self):
  with tempfile.TemporaryDirectory() as t:
   r=Path(t);subprocess.run(['git','init','-q',str(r)],check=True)
   marker=r/'HOST-EXECUTED';hook=r/'planted-hooks';hook.mkdir()
   (hook/'pre-commit').write_text('#!/bin/sh\ntouch '+str(marker)+'\n');(hook/'pre-commit').chmod(0o755)
   def raw(*args): subprocess.run(['git','-C',str(r),*args],check=True)
   raw('config','user.name','test');raw('config','user.email','test@local')
   (r/'README').write_text('test')
   # Simulate a writer before RO mount protection (shadow observes host writes).
   cfg=configuration(r)
   raw('config','core.fsmonitor','touch '+str(marker))
   raw('config','core.hooksPath',str(hook))
   raw('config','core.sshCommand','touch '+str(marker))
   with self.assertRaisesRegex(ValueError,'config changed'):verify_git_config(cfg)
   for args in [('status','--porcelain'),('add','.'),('commit','-qm','test')]:
    subprocess.run(pilot_git.command(['-C',str(r),*args]),env=pilot_git.environment(),check=True,stdout=subprocess.DEVNULL)
   self.assertFalse(marker.exists())
   for key in ['filter.bad.clean','diff.bad.textconv','merge.bad.driver','credential.helper','include.path','alias.bad']:
    raw('config',key,'touch '+str(marker))
    with self.subTest(key=key), self.assertRaisesRegex(ValueError,'outside pilot allowlist'):
     pilot_git.command(['-C',str(r),'status'])
    raw('config','--unset',key)
   self.assertFalse(marker.exists())
 def test_writer_controls_are_narrow_readonly_mounts(self):
  with tempfile.TemporaryDirectory() as t:
   r=Path(t);subprocess.run(['git','init','-q',str(r)],check=True)
   cfg=configuration(r);mounts=surface(cfg)['mounts']
   for name in ('config','hooks','info'):
    self.assertIn(dict(kind='ro-bind',source=str(r/'.git'/name),target=str(r/'.git'/name)),mounts)
   self.assertIn(dict(kind='bind',source=str(r/'.git'),target=str(r/'.git')),mounts)
 def test_added_worktree_config_is_also_a_change(self):
  with tempfile.TemporaryDirectory() as t:
   r=Path(t);subprocess.run(['git','init','-q',str(r)],check=True)
   cfg=configuration(r);(r/'.git/config.worktree').write_text('[core]\nfsmonitor = false\n')
   with self.assertRaises(ValueError):verify_git_config(cfg)
 def test_pilot_launch_sites_load_single_wrapper(self):
  for rel in ['prep.sh','baloot.sh','autopilot.sh','sup/packet-dryrun.sh']:
   text=(SUP.parent/rel).read_text()
   self.assertIn('source /home/khalid/work/baloot-autopilot3/sup/pilot-git.sh',text)
   self.assertNotIn('nice -n 15 git ',text)
