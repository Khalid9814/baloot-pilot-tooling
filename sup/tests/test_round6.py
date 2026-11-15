"""Round 6 root-cause regressions. Fixture repositories only; no GitHub writes."""
from sup.tests.support.prep_source import read_prep; from sup.checks.baloot_source import read_shell
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
import pilot_git
import isolate
from isolation_policy import configuration,surface,sandbox,verify_git_config

class Round6(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.root=Path(self.tmp.name);self.repo=self.root/'baloot-runs/r6/repo';self.repo.mkdir(parents=True)
  self.raw('init','-q','-b','main');self.raw('config','user.name','fixture');self.raw('config','user.email','fixture@local')
  (self.repo/'f').write_text('base\n');self.raw('add','.');self.raw('commit','-qm','base')
 def raw(self,*a,repo=None):
  return subprocess.run(['/usr/bin/git','-C',str(repo or self.repo),*a],check=True,capture_output=True,text=True)
 def host(self,*a,repo=None):
  return subprocess.run([sys.executable,str(SUP/'pilot_git.py'),'-C',str(repo or self.repo),*a],capture_output=True,text=True)
 def launch(self,script,flow='prep-fix'):
  state=self.root/'state';state.mkdir(exist_ok=True);(state/'isolation-mode').write_text('shadow')
  cli=self.root/'codex';cli.write_text('#!'+sys.executable+'\n'+script);cli.chmod(0o755)
  cfg=configuration(self.repo);home=self.root/'home';(home/'.cache/baloot-gate-slots').mkdir(parents=True,exist_ok=True);cfg['home']=str(home)
  argv=['isolate.py','--flow',flow,'--workspace',str(self.repo.parent),'--',str(cli),'exec','-C',str(self.repo),'-']
  with patch.object(isolate,'STATE',state),patch.object(sys,'argv',argv),patch.object(isolate,'configuration',return_value=cfg),patch.object(isolate,'preflight',return_value='missing tracer'),contextlib.redirect_stderr(io.StringIO()):
   rc=isolate.main()
  evidence=next(state.glob('isolation/*'))
  return rc,json.loads((evidence/'receipt.json').read_text()),json.loads((evidence/'config.json').read_text())
 def test_r5_vector_in_actual_writer_launch_refused_before_any_git(self):
  # Exact r5 real-flows plant, run by the launcher as a real writer process.
  marker=self.root/'MARKER-filter';plant=self.repo/'plant.sh'
  plant.write_text("set -e\ngit init -q sub\ngit -C sub config filter.r5.clean \"sh -c 'touch "+str(marker)+"; cat'\"\nprintf '* filter=r5\\n' > sub/.gitattributes\necho p > sub/p.txt\ngit -C sub add -A\ngit -C sub -c user.name=a -c user.email=a@l commit -qm s\ngit add sub\ngit commit -qm gitlink\ntouch -d 2001-01-01 sub/p.txt\n")
  rc,receipt,cfg=self.launch('import subprocess\nsubprocess.run(["bash","plant.sh"],cwd='+repr(str(self.repo))+',check=True)\n')
  self.assertEqual(rc,0);self.assertEqual(receipt['exit_code'],0)
  marker.unlink(missing_ok=True)
  for args in [('status','--porcelain'),('diff','--quiet'),('add','-A'),('diff','--name-only','HEAD'),('commit','-qm','host'),('push',str(self.root/'never-created'))]:
   with self.subTest(args=args):
    p=self.host(*args);self.assertEqual(p.returncode,125,p.stderr);self.assertIn('nested .git',p.stderr);self.assertFalse(marker.exists())
  # No Git call, including config/discovery, is allowed before the filesystem check.
  with patch.object(pilot_git.subprocess,'Popen',side_effect=AssertionError('Git ran before filesystem guard')):
   with self.assertRaisesRegex(ValueError,'nested .git'):pilot_git.command(['-C',str(self.repo),'status'])
 def test_nested_git_file_and_hidden_directory_refused(self):
  p=self.repo/'.hidden/sub';p.mkdir(parents=True);(p/'.git').write_text('gitdir: /missing')
  self.assertEqual(self.host('status').returncode,125)
 def test_gitlink_index_and_head_without_nested_metadata_refused(self):
  sha=self.raw('rev-parse','HEAD').stdout.strip()
  self.raw('update-index','--add','--cacheinfo','160000,'+sha+',sub')
  for cwd in (self.repo,self.repo/'deep'):
   cwd.mkdir(exist_ok=True)
   self.assertEqual(self.host('status',repo=cwd).returncode,125)
  self.raw('commit','-qm','gitlink');self.raw('update-index','--force-remove','sub')
  p=self.host('status');self.assertEqual(p.returncode,125,p.stderr);self.assertIn('160000',p.stderr)
 def test_patch_diff_and_trusted_c_identity(self):
  (self.repo/'f').write_text('changed\n');self.assertEqual(self.host('add','-A').returncode,0)
  p=self.host('-c','user.name=Trusted Caller','commit','--no-verify','-qm','fixture')
  self.assertEqual(p.returncode,0,p.stderr)
  self.assertIn('Authored-by-agent: Codex',self.raw('log','-1','--format=%B').stdout)
  p=self.host('diff','HEAD~','HEAD');self.assertEqual(p.returncode,0,p.stderr);self.assertIn('diff --git',p.stdout)
  argv=pilot_git.command(['-C',str(self.repo),'-c','credential.https://github.com.helper=!/usr/bin/gh auth git-credential','status'])
  self.assertIn('credential.https://github.com.helper=!/usr/bin/gh auth git-credential',argv)
 def test_real_call_surface(self):
  for args in [('remote','-v'),('--version',),('--no-pager','log','-1','--format=%h'),('rm','--cached','--dry-run','f'),('check-ignore','--no-index','missing'),('update-index','--really-refresh'),('switch','-c','r6')]:
   with self.subTest(args=args):
    p=self.host(*args);self.assertIn(p.returncode,(0,1),p.stderr);self.assertNotIn('PILOT GIT REFUSED',p.stderr)
 def test_operator_identity_retained_without_importing_global_exec(self):
  global_cfg=self.root/'operator.gitconfig';global_cfg.write_text('[user]\nname = operator\nemail = operator@local\n[init]\ndefaultBranch = operator-main\n[core]\nfsmonitor = touch '+str(self.root/'GLOBAL-EXEC')+'\n')
  fresh=self.root/'fresh';fresh.mkdir()
  with patch.dict(os.environ,GIT_CONFIG_GLOBAL=str(global_cfg)):
   self.assertEqual(self.host('init','-q',repo=fresh).returncode,0)
   (fresh/'f').write_text('x');self.assertEqual(self.host('add','f',repo=fresh).returncode,0)
   p=self.host('commit','-qm','init',repo=fresh);self.assertEqual(p.returncode,0,p.stderr)
  self.assertEqual(self.raw('log','-1','--format=%an',repo=fresh).stdout.strip(),'operator')
  self.assertFalse((self.root/'GLOBAL-EXEC').exists())
 def test_source_scope_and_actual_launch_lines(self):
  # Execute the real source statement; commented source lines do not qualify.
  for rel in ('prep.sh','baloot.sh','autopilot.sh','sup/packet-dryrun.sh'):
   active=[l for l in (read_prep(SUP.parent/rel) if rel == 'prep.sh' else read_shell(SUP.parent/rel)).splitlines() if l.strip() and not l.lstrip().startswith('#')]
   self.assertFalse(any('source ' in l and '/sup/pilot-git.sh' in l for l in active),rel)
  script='source '+str(SUP/'pilot-git.sh')+'; git --version; bash -c \'declare -F git gh; exit 0\'; python3 -c \'import os; assert not any(k.startswith("BASH_FUNC_git") or k.startswith("BASH_FUNC_gh") for k in os.environ); assert "/sup/git-bin" not in os.environ["PATH"]\''
  p=subprocess.run(['bash','-c',script],cwd=self.repo,capture_output=True,text=True)
  self.assertEqual(p.returncode,0,p.stderr);self.assertIn('git version',p.stdout)
 def test_gh_uses_fixed_config_without_shim_in_descendants(self):
  with patch.object(pilot_git.os,'execve') as execute,contextlib.chdir(self.repo):
   # Real command() inspects the worktree; only final gh process execution is observed.
   with patch.object(os,'getcwd',return_value=str(self.repo)):
    pilot_git.gh_command(['pr','view','--json','number'])
   exe,argv,env=execute.call_args.args
   self.assertEqual(exe,'/usr/bin/gh');self.assertEqual(argv[1:3],['pr','view'])
   self.assertNotIn('/sup/git-bin',env['PATH']);self.assertGreater(int(env['GIT_CONFIG_COUNT']),0)
 def test_shadow_checkout_tracks_branch_and_logs(self):
  self.raw('update-ref','refs/remotes/origin/main','HEAD');self.raw('remote','add','origin','https://github.com/example/example.git')
  script='import subprocess\nsubprocess.run(["/usr/bin/git","-C",'+repr(str(self.repo))+',"checkout","-qb","x","--track","origin/main"],check=True)\n'
  rc,receipt,cfg=self.launch(script)
  self.assertEqual(rc,0);self.assertEqual(receipt['exit_code'],0)
  self.assertIn('Git config changed',cfg['git_config_observation'])
  with self.assertRaises(ValueError):verify_git_config(dict(cwd=str(self.repo),git_config_snapshot={}))
 def test_separate_git_dir_controls_mounted_readonly(self):
  separate=self.root/'run2';separate.mkdir();repo=separate/'repo';gd=separate/'gitdir'
  subprocess.run(['/usr/bin/git','init','-q','--separate-git-dir',str(gd),str(repo)],check=True)
  cfg=configuration(repo);mounts=surface(cfg)['mounts']
  self.assertFalse(cfg['unsafe_git_metadata'])
  for path in (repo/'.git',gd/'config',gd/'hooks',gd/'info'):
   self.assertIn(dict(kind='ro-bind',source=str(path),target=str(path)),mounts)
  self.assertIn(dict(kind='bind',source=str(gd),target=str(gd)),mounts)
 def test_patch_id_rejects_failed_empty_and_bad_pipeline(self):
  helper=str(SUP/'patch-id.sh')
  for body in ('return 128','return 0','if [ "$1" = diff ]; then echo patch; else return 7; fi','if [ "$1" = diff ]; then echo patch; else return 0; fi'):
   p=subprocess.run(['bash','-c','source '+helper+'; git() { '+body+'; }; pilot_patch_id HEAD~ HEAD'],capture_output=True,text=True)
   self.assertNotEqual(p.returncode,0,(body,p.stdout));self.assertEqual(p.stdout,'')
  (self.repo/'f').write_text('changed\n');self.raw('commit','-qam','changed')
  p=subprocess.run(['bash','-c','source '+str(SUP/'pilot-git.sh')+'; source '+helper+'; pilot_patch_id HEAD~ HEAD'],cwd=self.repo,capture_output=True,text=True)
  self.assertEqual(p.returncode,0,p.stderr);self.assertRegex(p.stdout.strip(),r'^[a-f0-9]{40}$')
 def test_review_check_exact_head_rejects_empty_or_failed_diff(self):
  # Drive the actual --check dispatch. Fake fetch/config only; no product access.
  text=(SUP/'review.sh').read_text();text=text[:text.index('if [ "$mode" = --mark ]; then')]
  rev=self.root/'reviewed';head='a'*40;rev.write_text('42 '+head+' \n')
  text=text.replace('cd "$REPO" || exit 1','REV='+str(rev)+'\ncd '+str(self.repo)+' || exit 1')
  for diff in ('return 0','return 128'):
   script='git() { case "$1" in rev-parse|merge-base) echo '+head+';; diff) '+diff+';; *) return 0;; esac; };\n'+text
   p=subprocess.run(['bash','-c',script,'fixture','42','--check'],capture_output=True,text=True)
   self.assertEqual(p.returncode,1,p.stderr)
 def test_all_approval_sites_use_checked_patch_id(self):
  for rel in ('prep.sh','baloot.sh','sup/review.sh'):
   text=(read_prep(SUP.parent/rel) if rel == 'prep.sh' else read_shell(SUP.parent/rel));self.assertIn('pilot_patch_id ',text,rel)
   self.assertNotIn('| git patch-id --stable',text,rel)
  # F121: digest has no approval authority; it consumes exact-head evidence.
  digest=(SUP/'digest.sh').read_text()
  self.assertIn('review-evidence.py',digest)
  self.assertNotIn('pilot_patch_id ',digest)
 def test_rerun_runs_all_jobs_after_multiple_failures(self):
  # Execute the actual driver with a temporary runner replacing nice only.
  fake=self.root/'bin';fake.mkdir();nice=fake/'nice'
  nice.write_text('#!/bin/sh\necho "$*" >> "$CALLS"\ncase "$*" in *regressions*|*test_pilot_git*|*Codex*github-blocked*) exit 9;; esac\nexit 0\n');nice.chmod(0o755)
  state=self.root/'state';state.mkdir();(state/'isolation-mode').write_text('shadow')
  env=dict(os.environ,PATH=str(fake)+':'+os.environ['PATH'],CALLS=str(self.root/'calls'),PILOT_ISOLATION_STATE=str(state))
  out=self.root/'qualification'
  p=subprocess.run(['bash',str(SUP/'round4-rerun.sh'),str(out)],env=env,capture_output=True,text=True)
  self.assertEqual(p.returncode,1,p.stderr)
  rows=(out/'exits.tsv').read_text().splitlines();self.assertEqual(len(rows),6)
  self.assertIn('Claude-context7\t0',rows);self.assertIn('regressions\t9',rows);self.assertIn('Codex-github-blocked\t9',rows)
