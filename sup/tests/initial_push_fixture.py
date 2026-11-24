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
sys.path.insert(0,os.environ['PILOT_TEST_ROOT'])
from sup.tests.support.initial_custody import probe_same_pr_custody
root=Path(os.environ['PUSH_FIXTURE_ROOT']);args=sys.argv[1:]
state=root/'baloot-state';claim=state/'claimlock-7'
remote_head=subprocess.check_output([os.environ['PUSH_REAL_GIT'],'--git-dir',str(root/'remote.git'),
                                     'rev-parse','refs/heads/codex/task-7'],text=True).strip()
provider=root/'provider-head'
head=provider.read_text().strip() if provider.exists() else remote_head
def event(value):
 with (root/'events.jsonl').open('a') as stream:stream.write(json.dumps(value)+'\n')
def call(row):
 with (root/'gh-calls.jsonl').open('a') as stream:stream.write(json.dumps(row)+'\n')
row=dict(args=args,provider_head=head)
row.update(probe_same_pr_custody(state,7))
row['mutex_held']=row['global_mutex_locked']
if (claim/'generation').exists():
 row.update(generation=(claim/'generation').read_text().strip(),
            holder=(claim/'holder').read_text().strip(),
            protocol=json.loads((claim/'repair-protocol.json').read_text()),
            publisher=(state/'publication-7.json').exists())
call(row)
if args==['api','repos/Khalid9814/baloot-platform/pulls/7']:
 counter=root/'api-read-count';n=int(counter.read_text())+1 if counter.exists() else 1;counter.write_text(str(n))
 print(json.dumps(dict(number=7,state='open',head=dict(sha=head))))
 if os.environ.get('PUSH_PROVIDER_AFTER_API_READ')==str(n):
  (root/'provider-head').write_text(os.environ['PUSH_PROVIDER_AFTER_API_HEAD']+'\n')
elif args[:3]==['pr','edit','7'] and args[3:5]==['-R','Khalid9814/baloot-platform']:
 if len(args)!=7 or args[5]!='--body-file':raise SystemExit('unexpected metadata request')
 if os.environ.get('PUSH_PATCH_FAIL')=='1':raise SystemExit('fixture body patch failure')
 event('PATCH');body=Path(args[6]).read_bytes();(root/'provider-body').write_bytes(body)
 (root/'published-body.md').write_bytes(body)
elif args[:2]==['pr','view'] and args[2:4]==['7','-R']:
 field=args[6]
 if field=='isDraft':print('true')
 elif field=='headRefOid':
  counter=root/'head-view-count';n=int(counter.read_text())+1 if counter.exists() else 1;counter.write_text(str(n))
  print(head)
  if os.environ.get('PUSH_RACE_AFTER_HEAD_READ')==str(n):
   (root/'provider-head').write_text(os.environ['PUSH_RACE_HEAD']+'\n')
 elif field=='body':sys.stdout.buffer.write((root/'provider-body').read_bytes())
 else:raise SystemExit('unexpected PR view: '+repr(args))
else:raise SystemExit('unexpected private gh request: '+repr(args))
'''

GIT=r'''import json,os,sys
from pathlib import Path
args=sys.argv[1:]
if args[:1]==['push']:
 marker=Path(os.environ['PUSH_FIXTURE_ROOT'])/'work/repo/.autopilot/pr-body-update-head'
 if marker.exists():
  (Path(os.environ['PUSH_FIXTURE_ROOT'])/'marker-before-push').write_bytes(marker.read_bytes())
 with (Path(os.environ['PUSH_FIXTURE_ROOT'])/'push-calls.jsonl').open('a') as stream:
  stream.write(json.dumps(args)+'\n')
 result=os.spawnv(os.P_WAIT,os.environ['PUSH_REAL_GIT'],[os.environ['PUSH_REAL_GIT'],*args])
 if result==0:
  with (Path(os.environ['PUSH_FIXTURE_ROOT'])/'events.jsonl').open('a') as stream:stream.write(json.dumps('push')+'\n')
 sys.exit(result)
os.execv(os.environ['PUSH_REAL_GIT'],[os.environ['PUSH_REAL_GIT'],*args])
'''


class Fixture:
    def __init__(self,case):
        temporary=tempfile.TemporaryDirectory();case.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name);self.state=self.root/'baloot-state';self.state.mkdir()
        self.real_git=shutil.which('git')
        if not self.real_git:raise AssertionError('real Git prerequisite missing')
        credit.install(self.root)
        shutil.copyfile(SUP/'claim_snapshot.py',self.root/'sup/claim_snapshot.py')
        shutil.copyfile(SUP/'decision_inventory.py',self.root/'sup/decision_inventory.py')
        (self.root/'sup/prep').mkdir()
        shutil.copyfile(SUP/'prep/claims.sh',self.root/'sup/prep/claims.sh')
        self.work=self.root/'work';self.repo=self.work/'repo';self.repo.mkdir(parents=True)
        self.remote=self.root/'remote.git'
        self.env=dict(os.environ,PATH=str(self.root/'bin')+':'+os.environ['PATH'],
                      PUSH_FIXTURE_ROOT=str(self.root),PUSH_REAL_GIT=self.real_git,
                      BALOOT_STATE=str(self.state),BALOOT_HOST='khalidWorks',BALOOT2_SHADOW='0',
                      GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL='/dev/null',
                      GIT_TERMINAL_PROMPT='0',PYTHONDONTWRITEBYTECODE='1',
                      PILOT_TEST_ROOT=str(SUP.parent))
        for key in list(self.env):
            if key.startswith('GIT_') and key not in {'GIT_CONFIG_NOSYSTEM','GIT_CONFIG_GLOBAL','GIT_TERMINAL_PROMPT'}:
                self.env.pop(key)
        self.git('init','-q','--bare',str(self.remote),cwd=self.root)
        self.git('init','-q','-b',BRANCH)
        self.git('config','user.name','Private fixture');self.git('config','user.email','fixture@example.invalid')
        (self.repo/'file.txt').write_text('H1\n');self.git('add','file.txt');self.git('commit','-qm','H1')
        self.h1=self.git('rev-parse','HEAD');self.git('remote','add','origin',str(self.remote))
        self.git('push','-q','-u','origin',BRANCH)
        self.git('--git-dir',str(self.remote),'update-ref','refs/heads/main',self.h1)
        self.git('update-ref','refs/remotes/origin/main',self.h1)
        (self.repo/'file.txt').write_text('H2\n');self.git('commit','-qam','H2');self.h2=self.git('rev-parse','HEAD')
        (self.root/'body.md').write_text('Actual local H2 metadata\n')
        (self.root/'provider-body').write_bytes(b'Provider baseline body\n')
        directory=self.root/'bin';directory.mkdir()
        python=directory/'python';python.symlink_to(sys.executable)
        for name,source in [('gh',GH),('git',GIT)]:
            path=directory/name;path.write_text('#!'+sys.executable+'\n'+source);path.chmod(0o755)
        credit.adopt(self.root,0)
        sys.path.insert(0,str(SUP))
        import decision_inventory
        from pr_lifecycle import save
        save(self.state/'decision-inventory.json',decision_inventory.snapshot_locked(self.state))

    def git(self,*args,cwd=None):
        return subprocess.check_output([self.real_git,*args],cwd=cwd or self.repo,
                                       env=self.env,text=True,stderr=subprocess.PIPE).strip()

    def remote_head(self):return self.git('--git-dir',str(self.remote),'rev-parse','refs/heads/'+BRANCH)

    def claim_leased(self):
        result=subprocess.run(
            ['bash',str(self.root/'sup/claim.sh'),'claim-repair-leased-v1','7',
             'khalidWorks',str(os.getpid())],
            env=credit.environment(self.state),capture_output=True,text=True,timeout=40,
        )
        if result.returncode:
            raise AssertionError('actual fixture lease refused: '+result.stderr)
        return json.loads(result.stdout)

    def advance_provider(self):
        other=self.root/'competitor';self.git('clone','-q','--branch',BRANCH,str(self.remote),str(other),cwd=self.root)
        self.git('config','user.name','Private competitor',cwd=other)
        self.git('config','user.email','competitor@example.invalid',cwd=other)
        (other/'competitor.txt').write_text('actual competing provider commit\n')
        self.git('add','competitor.txt',cwd=other);self.git('commit','-qm','competing',cwd=other)
        head=self.git('rev-parse','HEAD',cwd=other);self.git('push','-q','origin',BRANCH,cwd=other)
        return head

    def call(self,*,operation='push',explicit_branch=False,wrong_generation=False,foreign=None):
        setup=('CLAIM_GENERATION='+shlex.quote(foreign['holder']['claim_generation'])+
               '\nCLAIM_TOKEN='+shlex.quote(foreign['token'])) if foreign else 'claim_pr 7 || exit 94'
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

    def events(self):
        path=self.root/'events.jsonl'
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def claim_bytes(self):
        return {p.name:p.read_bytes() for p in (self.state/'claimlock-7').iterdir() if p.is_file()}

    def gpush(self, *, pending=b'Updated provider body\n', selfcheck='stub', extra_env=None,
              caller_selfcheck=False,
              provider_head=None, local_h4=False, empty_pr=False, marker_head=None):
        """Run production gpush, real lease_publish and actual Git/claim harness."""
        module=SUP/'prep/publication.sh'
        shutil.copyfile(module,self.root/'sup/prep/publication.sh')
        shutil.copyfile(SUP/'prep/author-selfcheck.sh',self.root/'sup/prep/author-selfcheck.sh')
        (self.repo/'.autopilot').mkdir(exist_ok=True)
        (self.repo/'.autopilot/task-packet.md').write_text('fixture packet\n')
        if pending is not None:(self.repo/'.autopilot/pr-body-update.md').write_bytes(pending)
        if provider_head:(self.root/'provider-head').write_text(provider_head+'\n')
        if local_h4:
            (self.repo/'file.txt').write_text('H4\n');self.git('commit','-qam','H4')
            self.h4=self.git('rev-parse','HEAD');self.git('push','-q','origin',BRANCH)
            (self.root/'provider-head').write_text(self.h4+'\n')
        # Actual source function definitions are copied from the module used by
        # prep.sh; only expensive gate/self-check work is controlled per case.
        (self.repo/'.autopilot/pr-body-current.md').write_bytes((self.root/'provider-body').read_bytes())
        marker=self.repo/'.autopilot/pr-body-update-head'
        if pending is not None:marker.write_text((marker_head or self.git('rev-parse','HEAD'))+'\n')
        setup='''
set -uo pipefail
D=$ROOT;S=$ROOT/baloot-state;W=$ROOT/work;R=Khalid9814/baloot-platform
fixpr=7;adopt="";newpr="";_initial_disposition_pr=7;LOG=$ROOT/gpush.log
source "$D/sup/prep/claims.sh"
source "$D/sup/prep/publication.sh"
claim_pr 7 || exit 94
log(){ printf '%s\\n' "$*" >> "$LOG"; }
publication_gate(){ return 0; }
record_event(){ python - "$ROOT/events.jsonl" "$1" <<'PY'
import json,sys
with open(sys.argv[1],'a') as f:f.write(json.dumps(sys.argv[2])+'\\n')
PY
}
published_head_matches_real=$(declare -f published_head_matches)
eval "${published_head_matches_real/published_head_matches/published_head_matches_real}"
published_head_matches(){ record_event published_head_matches; published_head_matches_real "$@"; }
'''
        if selfcheck=='stub':
            check='''author_selfcheck(){
 printf '%s\\n' "$*" >> "$ROOT/selfcheck-args"
 [ -n "${1:-}" ] || return 0
 [ -e .autopilot/pr-body-update.md ] || return 0
 git rev-parse HEAD > .autopilot/pr-body-update-head
}'''
        elif selfcheck=='stale':
            check='''author_selfcheck(){ printf '%s\\n' "$*" > "$ROOT/selfcheck-args"; :; }'''
        elif selfcheck=='actual-repair':
            check='''
source "$D/sup/prep/author-selfcheck.sh"
author_selfcheck_real=$(declare -f author_selfcheck)
eval "${author_selfcheck_real/author_selfcheck/author_selfcheck_real}"
author_selfcheck(){ printf '%s\\n' "$*" > "$ROOT/selfcheck-args"; author_selfcheck_real "$@"; }
REPAIR_ONCE=0
author_selfcheck_once(){
 REPAIR_ONCE=$((REPAIR_ONCE+1))
 if [ "$REPAIR_ONCE" = 1 ]; then return 1; fi
 return 0
}
codex_run(){ printf 'repair committed\\n' > repaired.txt; }
'''
        else:raise AssertionError('unknown self-check fixture')
        finish='''
ensure_draft(){ return 0; }
'''+check+'''
'''+('author_selfcheck 7 --stage-only; _author_selfcheck_passed=1 _review_defer_body=1\n' if caller_selfcheck else '')+'''gpush origin HEAD
'''
        env=dict(self.env,ROOT=str(self.root),LOG=str(self.root/'gpush.log'))
        if empty_pr: setup=setup.replace('fixpr=7;adopt="";newpr=""','fixpr="";adopt="";newpr=""')
        if extra_env:env.update(extra_env)
        return subprocess.run(['bash','-c',setup+finish],cwd=self.repo,env=env,
                              capture_output=True,text=True,timeout=60)

    def repair_push_path(self, retry=False):
        """Execute the production post-gate push/handoff block with isolated effects."""
        source=(SUP/'prep/repair-existing.sh').read_text()
        start=source.index('  pe=$(gpush -q ${sq:+--force-with-lease=')
        end=source.index('\nfi\n',source.index('  log "PR #$fixpr fixed; pre-reviewing"',start))+4
        block=source[start:end]
        auto=self.repo/'.autopilot';auto.mkdir(exist_ok=True)
        (auto/'pr-body-update.md').write_bytes(b'pending after provider failure\n')
        lines=[
            'set +e',
            'S=$ROOT/state; mkdir -p "$S"; fixpr=7; br=codex/task-7; sq=""; gate=0; cnt=0; LA_NEW=""; LA_RB=""',
            'LOG=$ROOT/repair.log; calls=0; prepared=0',
            'log(){ printf "%s\\n" "$*" >> "$LOG"; }',
            'gh(){ return 0; }; git(){ return 0; }; prep_gate_and_fix(){ return 0; }; gate_failed(){ :; }',
            'la_publish(){ :; }; mark_prepared(){ prepared=$((prepared+1)); log "MARK_PREPARED:$1"; }',
            'gpush(){ if [ "$RETRY" = 1 ] && [ ! -e "$ROOT/first-push" ]; then touch "$ROOT/first-push"; echo 1 > "$ROOT/gpush-status"; echo "rejected non-fast-forward"; return 1; fi; echo 64 > "$ROOT/gpush-status"; return 64; }',
            block,
            'printf "RESULT calls=%s prepared=%s\\n" "$calls" "$prepared"',
        ]
        return subprocess.run(['bash','-c','\n'.join(lines)],cwd=self.repo,
            env=dict(self.env,ROOT=str(self.root),RETRY='1' if retry else '0'),
            capture_output=True,text=True,timeout=30)

    def review_prefix(self, *, equal_head=False):
        """Run prereview's publication prefix with real Git and isolated provider effects."""
        if equal_head:
            self.git('push','-q','origin',BRANCH)
        review=(SUP/'prep/review.sh').read_text()
        start=review.index('prereview() {')
        end=review.index('  publication_gate && published_head_matches "$pr" || return 2',start)
        prefix=review[start:end]+'  return 0\n}'
        auto=self.repo/'.autopilot';auto.mkdir(exist_ok=True)
        (auto/'pr-body-current.md').write_bytes((self.root/'provider-body').read_bytes())
        (auto/'pr-body-update.md').write_bytes(b'review body pending\n')
        (self.root/'provider-head').write_text((self.h2 if equal_head else self.h1)+'\n')
        script='''set -uo pipefail
D=$ROOT; S=$ROOT/baloot-state; W=$ROOT/work; R=Khalid9814/baloot-platform; LOG=$ROOT/review.log
claim_pr(){ :; }; claim_fence(){ echo "claim:$1" >> "$LOG"; }
author_selfcheck(){ echo "$*" >> "$ROOT/selfcheck-calls"; printf '%s\\n' "$(git rev-parse HEAD)" > .autopilot/pr-body-update-head; }
gpush(){ echo "push:${_author_selfcheck_passed:-0}:${_review_defer_body:-0}" >> "$LOG"; "$PUSH_REAL_GIT" push -q origin HEAD:codex/task-7 || return 1; echo "$H2" > "$ROOT/provider-head"; return 0; }
published_head_matches(){ echo "verify:$1" >> "$LOG"; return 0; }
lease_publish(){ local target=${fixpr:-${adopt:-${newpr:-${_review_pr:-}}}}; [ "${_review_pr:-}" = 7 ] && [ "$target" = 7 ] || return 91; echo "lease:$target" >> "$LOG"; if [ "${1:-}" = gh ] && [ "${3:-}" = edit ] && [ "${7:-}" = --body-file ]; then cp "$8" "$ROOT/provider-body"; fi; return 0; }
gh(){ if [ "${7:-}" = body ]; then cat "$ROOT/provider-body"; elif [ "${1:-}" = pr ] && [ "${2:-}" = ready ]; then echo READY >> "$LOG"; fi; }
publication_gate(){ return 0; }; git(){ if [ "$1" = fetch ]; then "$PUSH_REAL_GIT" "$@"; else "$PUSH_REAL_GIT" "$@"; fi; }
'''+prefix+'''
prereview 7
'''
        return subprocess.run(['bash','-c',script],cwd=self.repo,
            env=dict(self.env,ROOT=str(self.root),H2=self.h2),capture_output=True,text=True,timeout=30)

    def repair_body_logic(self):
        source=(SUP/'prep/repair-existing.sh').read_text()
        start=source.index('  bodyupd=""')
        end=source.index('  if [ -n "$(git diff --name-only --diff-filter=U)"',start)
        staging=source[start:end]
        auto=self.repo/'.autopilot';auto.mkdir(exist_ok=True)
        (auto/'pr-body-current.md').write_text('old body\n')
        (auto/'pr-body-update.md').write_text('corrected body\n')
        lines=[line.strip() for line in source.splitlines()
               if line.strip().startswith(('if [ -z "${_infra_only:-}"','if ! nochange_has_repair'))]
        script='\n'.join([
            'set -u',
            'fixpr=7; br=codex/task-7; S=$ROOT/state; cnt=1; _infra_only=""; _verdict=""; W=$ROOT; R=fixture',
            'mkdir -p "$S"; log(){ echo "$*"; }; nochange_has_repair(){ return 1; }',
            'lease_publish(){ echo EDIT >> "$ROOT/body-events"; }; gpush(){ echo GPUSH >> "$ROOT/body-events"; echo GPUSH; }',
            staging,
            'echo "BODYUPD:$bodyupd"',
            'gpush',
        ])
        staged=subprocess.run(['bash','-c',script],cwd=self.repo,env=dict(self.env,ROOT=str(self.root)),
                              capture_output=True,text=True,timeout=20)
        decisions=[]
        for condition in lines[-2:]:
            clean=condition.removeprefix('if ').removesuffix('; then')
            command='\n'.join([
                'bodyupd=1; fixpr=7; br=codex/task-7; S=$ROOT/state; _infra_only=""',
                'nochange_has_repair(){ return 1; }; log(){ echo "$*"; }',
                'if '+clean+'; then echo BLOCKED; else echo GOPUSH; fi',
            ])
            decisions.append(subprocess.run(['bash','-c',command],env=dict(self.env,ROOT=str(self.root)),
                                             capture_output=True,text=True,timeout=10))
        return staged,decisions,staging,lines
