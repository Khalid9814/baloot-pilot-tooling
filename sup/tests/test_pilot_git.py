from sup.tests.support.prep_source import read_prep; from sup.checks.baloot_source import read_shell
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
 def test_config_change_stops_subsequent_host_git_even_if_caller_ignores_launcher_exit(self):
  with tempfile.TemporaryDirectory() as t:
   r=Path(t)/'repo';r.mkdir();subprocess.run(['git','init','-q',str(r)],check=True)
   cfg=configuration(r);guards=Path(t)/'guards'
   pilot_git.register_guard(cfg,guards)
   with patch.object(pilot_git,'GUARDS',guards):
    pilot_git.command(['-C',str(r),'status'])
    with (r/'.git/config').open('a') as f:f.write('\n[core]\nfsmonitor = echo PLANTED\n')
    for verb in ('status','commit','push'):
     with self.subTest(verb=verb),self.assertRaisesRegex(ValueError,'pilot repository is refused'):
      pilot_git.command(['-C',str(r),verb])

 def test_real_shadow_writer_plants_three_vectors_and_pilot_refuses_host_execution(self):
  import isolate,io,contextlib
  from sup.tests.test_pilot_flows import Sink
  with tempfile.TemporaryDirectory() as t:
   w=Path(t)/'run';r=w/'repo';r.mkdir(parents=True)
   subprocess.run(['/usr/bin/git','init','-q',str(r)],check=True)
   state=Path(t)/'state';state.mkdir();(state/'isolation-mode').write_text('shadow')
   marker=Path(t)/'HOST-EXECUTED';hooks=r/'.planted-hooks';hooks.mkdir()
   (hooks/'pre-commit').write_text('#!/bin/sh\ntouch '+str(marker)+'\n');(hooks/'pre-commit').chmod(0o755)
   cli=Path(t)/'codex'
   script=('import subprocess,sys\n'
           'repo='+repr(str(r))+'\n'
           'for key,value in '+repr([('core.fsmonitor','touch '+str(marker)),('core.hooksPath',str(hooks)),('core.sshCommand','touch '+str(marker))])+':\n'
           ' subprocess.run(["/usr/bin/git","-C",repo,"config",key,value],check=True)\n')
   cli.write_text('#!'+sys.executable+'\n'+script);cli.chmod(0o755)
   cfg=configuration(r);home=Path(t)/'home';(home/'.cache/baloot-gate-slots').mkdir(parents=True);cfg['home']=str(home)
   import isolation_flows
   tools=Path(t)/'tools';tools.mkdir();(tools/'hooks').mkdir()
   for name in ('heavy.sh','.gate.lock','.gate.lock.2'):(tools/name).touch()
   argv=['isolate.py','--flow','prep-fix','--workspace',str(w),'--',str(cli),'exec','-C',str(r),'-']
   with patch.object(isolation_flows,'ROOT',tools),patch.object(isolate,'STATE',state),patch.object(sys,'argv',argv), \
        patch.object(isolate,'configuration',return_value=cfg),patch.object(isolate,'preflight',return_value='missing tracer'), \
        contextlib.redirect_stderr(io.StringIO()):
    self.assertEqual(isolate.main(),0)
   evidence=next(state.glob('isolation/*'))
   receipt=json.loads((evidence/'receipt.json').read_text())
   observation=json.loads((evidence/'config.json').read_text())['git_config_observation']
   self.assertIn('Git config changed',observation);self.assertEqual(receipt['exit_code'],0)
   self.assertEqual(json.loads((evidence/'config.json').read_text())['flow'],'prep-fix')
   for key in ('fsmonitor','hooksPath','sshCommand'):
    self.assertIn(key,(r/'.git/config').read_text())
   with patch.object(pilot_git,'GUARDS',state/'git-config-guards'):
    for verb in ('status','commit','push'):
     with self.subTest(verb=verb),self.assertRaisesRegex(ValueError,'pilot repository is refused'):
      pilot_git.command(['-C',str(r),verb])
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
 def test_non_shell_git_child_also_uses_the_shared_wrapper(self):
  with tempfile.TemporaryDirectory() as t:
   r=Path(t);subprocess.run(['git','init','-q',str(r)],check=True)
   marker=r/'HOST-EXECUTED'
   subprocess.run(['git','-C',str(r),'config','core.fsmonitor','touch '+str(marker)],check=True)
   env=dict(os.environ,PATH=str(SUP/'git-bin')+':'+os.environ['PATH'])
   subprocess.run([sys.executable,'-c','import subprocess;subprocess.run(["git","status","--porcelain"],check=True)'],cwd=r,env=env,check=True,stdout=subprocess.DEVNULL)
   self.assertFalse(marker.exists())

 def test_live_launch_sites_keep_shim_disabled_pending_qualification(self):
  for rel in ['prep.sh','baloot.sh','autopilot.sh','sup/packet-dryrun.sh']:
   active=[line for line in (read_prep(SUP.parent/rel) if rel == 'prep.sh' else read_shell(SUP.parent/rel)).splitlines() if not line.lstrip().startswith('#')]
   self.assertFalse(any('source ' in line and '/sup/pilot-git.sh' in line for line in active),rel)
