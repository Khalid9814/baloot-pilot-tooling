"""Private executable adapters; Git, claims and leased publication are real."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
from sup.tests import repair_credit_fixture as credit

SUP=Path(__file__).resolve().parents[1]
REPO='Khalid9814/baloot-platform'
BRANCH='codex/task-7'

GH=r'''import fcntl,json,os,subprocess,sys
from pathlib import Path
root=Path(os.environ['PUSH_FIXTURE_ROOT']);args=sys.argv[1:]
state=root/'baloot-state';claim=state/'claimlock-7'
head=subprocess.check_output([os.environ['PUSH_REAL_GIT'],'--git-dir',str(root/'remote.git'),
                              'rev-parse','refs/heads/codex/task-7'],text=True).strip()
with (state/'.claimlock.mutex').open('a') as lock:
 try:
  fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);held=False;fcntl.flock(lock,fcntl.LOCK_UN)
 except BlockingIOError:held=True
row=dict(args=args,provider_head=head,mutex_held=held,
         generation=(claim/'generation').read_text().strip(),
         holder=(claim/'holder').read_text().strip(),
         protocol=json.loads((claim/'repair-protocol.json').read_text()),
         publisher=(state/'publication-7.json').exists())
with (root/'gh-calls.jsonl').open('a') as stream:stream.write(json.dumps(row)+'\n')
if args==['api','repos/Khalid9814/baloot-platform/pulls/7']:
 print(json.dumps(dict(number=7,state='open',head=dict(sha=head))))
elif args[:3]==['pr','edit','7'] and args[3:5]==['-R','Khalid9814/baloot-platform']:
 if len(args)!=7 or args[5]!='--body-file':raise SystemExit('unexpected metadata request')
 (root/'published-body.md').write_bytes(Path(args[6]).read_bytes())
else:raise SystemExit('unexpected private gh request: '+repr(args))
'''

GIT=r'''import json,os,sys
from pathlib import Path
args=sys.argv[1:]
if args[:1]==['push']:
 with (Path(os.environ['PUSH_FIXTURE_ROOT'])/'push-calls.jsonl').open('a') as stream:
  stream.write(json.dumps(args)+'\n')
os.execv(os.environ['PUSH_REAL_GIT'],[os.environ['PUSH_REAL_GIT'],*args])
'''


class Fixture:
    def __init__(self,case):
        temporary=tempfile.TemporaryDirectory();case.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name);self.state=self.root/'baloot-state';self.state.mkdir()
        self.real_git=shutil.which('git')
        if not self.real_git:raise AssertionError('real Git prerequisite missing')
        credit.install(self.root)
        (self.root/'sup/prep').mkdir()
        shutil.copyfile(SUP/'prep/claims.sh',self.root/'sup/prep/claims.sh')
        self.work=self.root/'work';self.repo=self.work/'repo';self.repo.mkdir(parents=True)
        self.remote=self.root/'remote.git'
        self.env=dict(os.environ,PATH=str(self.root/'bin')+':'+os.environ['PATH'],
                      PUSH_FIXTURE_ROOT=str(self.root),PUSH_REAL_GIT=self.real_git,
                      BALOOT_STATE=str(self.state),BALOOT_HOST='khalidWorks',BALOOT2_SHADOW='0',
                      GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL='/dev/null',
                      GIT_TERMINAL_PROMPT='0',PYTHONDONTWRITEBYTECODE='1')
        for key in list(self.env):
            if key.startswith('GIT_') and key not in {'GIT_CONFIG_NOSYSTEM','GIT_CONFIG_GLOBAL','GIT_TERMINAL_PROMPT'}:
                self.env.pop(key)
        self.git('init','-q','--bare',str(self.remote),cwd=self.root)
        self.git('init','-q','-b',BRANCH)
        self.git('config','user.name','Private fixture');self.git('config','user.email','fixture@example.invalid')
        (self.repo/'file.txt').write_text('H1\n');self.git('add','file.txt');self.git('commit','-qm','H1')
        self.h1=self.git('rev-parse','HEAD');self.git('remote','add','origin',str(self.remote))
        self.git('push','-q','-u','origin',BRANCH)
        (self.repo/'file.txt').write_text('H2\n');self.git('commit','-qam','H2');self.h2=self.git('rev-parse','HEAD')
        (self.root/'body.md').write_text('Actual local H2 metadata\n')
        directory=self.root/'bin';directory.mkdir()
        for name,source in [('gh',GH),('git',GIT)]:
            path=directory/name;path.write_text('#!'+sys.executable+'\n'+source);path.chmod(0o755)
        credit.adopt(self.root,0)

    def git(self,*args,cwd=None):
        return subprocess.check_output([self.real_git,*args],cwd=cwd or self.repo,
                                       env=self.env,text=True,stderr=subprocess.PIPE).strip()

    def remote_head(self):return self.git('--git-dir',str(self.remote),'rev-parse','refs/heads/'+BRANCH)

    def advance_provider(self):
        other=self.root/'competitor';self.git('clone','-q','--branch',BRANCH,str(self.remote),str(other),cwd=self.root)
        self.git('config','user.name','Private competitor',cwd=other)
        self.git('config','user.email','competitor@example.invalid',cwd=other)
        (other/'competitor.txt').write_text('actual competing provider commit\n')
        self.git('add','competitor.txt',cwd=other);self.git('commit','-qm','competing',cwd=other)
        head=self.git('rev-parse','HEAD',cwd=other);self.git('push','-q','origin',BRANCH,cwd=other)
        return head

    def call(self,*,operation='push',explicit_branch=False,wrong_generation=False,foreign=None):
        setup='CLAIM_GENERATION='+shlex.quote(foreign['generation']) if foreign else 'claim_pr 7 || exit 94'
        command='lease_publish git push -q origin HEAD' if operation=='push' else 'lease_publish gh pr edit 7 -R "$R" --body-file "$ROOT/body.md"'
        script=r'''
set -uo pipefail
D=$ROOT;S=$ROOT/baloot-state;W=$ROOT/work;R=Khalid9814/baloot-platform
fixpr="";adopt="";_initial_disposition_pr=7
source "$D/sup/prep/claims.sh"
gh(){ command gh "$@"; };export -f gh
'''+setup+r'''
[ -s "$S/claimlock-7/repair-protocol.json" ] || exit 95
cp -r "$S/claimlock-7" "$ROOT/claim-reached"
'''+('CLAIM_GENERATION='+shlex.quote('f'*32)+'\n' if wrong_generation else '')+('br='+shlex.quote(BRANCH)+'\n' if explicit_branch else 'unset br\n')+command+r'''
rc=$?
printf '%s\n' "$rc" > "$ROOT/publication-rc"
# Keep the actual claim for byte-for-byte refusal evidence. TemporaryDirectory
# owns all fixture state; no live host claim or provider is consulted.
exit "$rc"
'''
        return subprocess.run(['bash','-c',script],cwd=self.repo,env=dict(self.env,ROOT=str(self.root)),
                              capture_output=True,text=True,timeout=40)

    def calls(self,name):
        path=self.root/(name+'-calls.jsonl')
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def claim_bytes(self):
        return {p.name:p.read_bytes() for p in (self.state/'claimlock-7').iterdir() if p.is_file()}
