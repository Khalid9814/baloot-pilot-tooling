"""Actual shell entry classification; private transport records argv, never a model."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
H='a'*40


class BalootReviewBoundary(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);self.w=self.root/'run';self.s=self.root/'state'
        for path in (self.w/'repo/.autopilot',self.s,self.root/'bin',self.root/'rules'):
            path.mkdir(parents=True,exist_ok=True)
        for name in ('reuse-before-invent','library-docs','heavy-check-lock','standing-lessons'):
            (self.root/'rules'/f'{name}.md').write_text(name+'\n')
        (self.w/'prompt').write_text('review input\n')
        (self.w/'review.out').write_text('retained review evidence\n')
        self.calls=self.root/'calls.jsonl';self.routes=self.root/'routes'
        collector=self.root/'bin/timeout'
        collector.write_text('#!'+sys.executable+'\n'+'''import json,os,sys
from pathlib import Path
args=sys.argv[1:]
with Path(os.environ['CALLS']).open('a') as stream:
 stream.write(json.dumps({'argv':args,'input':sys.stdin.read()})+'\\n')
out=Path(args[args.index('-o')+1])
mode=os.environ.get('MODE','threads')
if mode.startswith('assessment'):
 count=len(Path(os.environ['CALLS']).read_text().splitlines())
 out.write_text('VERDICT: APPROVE\\npartial or successful assessment\\n')
 if mode=='assessment_fail' or (mode=='assessment_fallback' and count==1):sys.exit(9)
 if mode=='assessment_malformed':out.write_text('no verdict\\n')
 if mode=='assessment_block':out.write_text('VERDICT: BLOCK\\nactual finding\\n')
else:
 out.write_text(os.environ.get('RESULT_TEXT','THREAD T OPEN still requires repair\\n'))
if os.environ.get('FAIL_REVIEW')=='1':sys.exit(9)
''');collector.chmod(0o755)
        self.env=dict(os.environ,PATH=str(self.root/'bin')+os.pathsep+os.environ['PATH'],
                      CALLS=str(self.calls),D=str(self.root),S=str(self.s),W=str(self.w),
                      MODEL='private-fixture',HOME=str(self.root),R='owner/repo')
        self.prefix=f'''set -uo pipefail
source "{ROOT}/sup/baloot/review-runtime.sh"
log() {{ :; }}
git() {{
 printf '%s\\n' "$*" >> "{self.root}/git-calls"
 case "$*" in
   'rev-parse HEAD'|'-C '"$W/repo"' rev-parse HEAD') printf '%s\\n' "{H}" ;;
   'reset -q --hard HEAD'|'clean -qfd -e .autopilot') : ;;
   *) printf 'forbidden git: %s\\n' "$*" >&2; return 91 ;;
 esac
}}
send_back() {{ printf '%s|%s|%s\\n' "$1" "$2" "$3" >> "{self.routes}"; return "${{ROUTE_RC:-0}}"; }}
'''

    def shell(self,body,**env):
        return subprocess.run(['bash','-c',self.prefix+body],cwd=self.w/'repo',
                              env=dict(self.env,**env),text=True,capture_output=True)

    def events(self):return [json.loads(x) for x in self.calls.read_text().splitlines()] if self.calls.exists() else []

    def test_actual_launcher_accepts_only_readonly_review_and_preserves_prompt(self):
        p=self.shell('codex_run "$W/repo" "$W/prompt" "$W/out" read-only prep-review')
        self.assertEqual(p.returncode,0,p.stderr)
        event=self.events()[0];args=event['argv']
        self.assertEqual(args[args.index('--flow')+1],'prep-review')
        self.assertEqual(args[args.index('-s')+1],'read-only')
        self.assertNotIn('--add-dir',args)
        self.assertNotIn('sandbox_workspace_write.network_access=true',args)
        self.assertIn('review input\n',event['input'])
        self.assertEqual(len(self.events()),1)

    def test_missing_writer_unknown_flow_or_write_sandbox_never_launches(self):
        for suffix in ('workspace-write','workspace-write merge-slot','read-only merge-slot',
                       'read-only prep-fix','workspace-write prep-review','read-only unknown',
                       'read-only prep-review extra'):
            with self.subTest(suffix=suffix):
                p=self.shell('codex_run "$W/repo" "$W/prompt" "$W/out" '+suffix)
                self.assertEqual(p.returncode,64,p.stderr)
                self.assertIn('refuses unaccounted writer',p.stderr)
                self.assertEqual(self.events(),[])
                self.assertFalse((self.w/'out.log').exists())

    def threads(self,**env):
        return self.shell(f'''source "{ROOT}/threads.sh"
open_threads() {{ printf '%s\\n' '{{"id":"T","commentId":1,"path":"a","line":1,"body":"finding"}}'; }}
gh() {{ if [ "${{MOVE_HEAD:-0}}" = 1 ] && [ -e "$CALLS" ]; then printf '%s\\n' "{'b'*40}"; else printf '%s\\n' "{H}"; fi; }}
handle_threads 7
''',**env)

    def test_actual_threads_review_routes_judged_head_without_writer_or_local_debit(self):
        (self.s/'fix').write_text('4\n');(self.s/'fixcount-7').write_text('9\n')
        p=self.threads()
        self.assertEqual(p.returncode,1,p.stderr)
        self.assertEqual(len(self.events()),1)
        args=self.events()[0]['argv']
        self.assertEqual(args[args.index('--flow')+1],'prep-review')
        self.assertEqual(args[args.index('-s')+1],'read-only')
        self.assertEqual(self.routes.read_text(),f'review|{self.w}/threads-evidence.md|{H}\n')
        self.assertEqual((self.s/'fix').read_text(),'4\n')
        self.assertEqual((self.s/'fixcount-7').read_text(),'9\n')

    def test_actual_threads_failed_review_never_routes_or_consumes_stale_output(self):
        (self.w/'threads.out').write_text('THREAD T ADDRESSED stale\n')
        p=self.threads(FAIL_REVIEW='1')
        self.assertEqual(p.returncode,1,p.stderr)
        self.assertEqual(len(self.events()),1)
        self.assertFalse(self.routes.exists())
        self.assertNotIn('stale',(self.w/'threads.out').read_text())
        self.assertNotIn('reset',(self.root/'git-calls').read_text())

    def test_latent_review_fix_refuses_without_counter_model_commit_or_push(self):
        (self.s/'fix').write_text('4\n');(self.s/'guidance.md').write_text('retain guidance\n')
        p=self.shell(f'source "{ROOT}/sup/baloot/repair.sh"\npr=7; fixes=4; review_fix')
        self.assertEqual(p.returncode,75,p.stderr)
        self.assertIn('central-prep-required',p.stderr)
        self.assertFalse(self.routes.exists())
        self.assertFalse((self.root/'git-calls').exists())
        self.assertEqual(self.events(),[])
        self.assertEqual((self.s/'fix').read_text(),'4\n')
        self.assertEqual((self.s/'guidance.md').read_text(),'retain guidance\n')

    def test_latent_review_fix_cannot_turn_foreign_or_missing_evidence_into_disposition(self):
        for evidence in (None,'foreign review for another PR\n'):
            with self.subTest(evidence=evidence):
                path=self.w/'review.out'
                if evidence is None:path.unlink(missing_ok=True)
                else:path.write_text(evidence)
                p=self.shell(f'source "{ROOT}/sup/baloot/repair.sh"\npr=7; fixes=4; review_fix',ROUTE_RC='0')
                self.assertEqual(p.returncode,75,p.stderr)
                self.assertIn('central-prep-required',p.stderr)
                self.assertEqual(self.events(),[])
                self.assertFalse(self.routes.exists())
                self.assertFalse((self.root/'git-calls').exists())
                self.assertEqual(list(self.s.iterdir()),[])

    def test_old_h1_review_and_current_h2_are_not_fabricated_into_a_judged_head(self):
        old='VERDICT: BLOCK for '+H+'\nold finding\n'
        (self.w/'review.out').write_text(old)
        # The adapter would expose H2 if called; refusal must precede even that read.
        p=self.shell(f'''source "{ROOT}/sup/baloot/repair.sh"
git() {{ printf 'read\\n' >> "{self.root}/git-calls"; printf '%s\\n' "{'b'*40}"; }}
pr=7; fixes=4; review_fix
''')
        self.assertEqual(p.returncode,75,p.stderr)
        self.assertIn('no judged-head receipt',p.stderr)
        self.assertFalse(self.routes.exists())
        self.assertFalse((self.root/'git-calls').exists())
        self.assertEqual(self.events(),[])
        self.assertEqual((self.w/'review.out').read_text(),old)
        self.assertEqual(list(self.s.iterdir()),[])

    def assessment(self,mode):
        text=(ROOT/'sup/baloot/active-slot.sh').read_text()
        block=text[text.index('    rattempt=0'):text.index('    fi  # internal-review-off')]
        (self.w/'review.md').write_text('assessment input\n')
        return self.shell('rmodel=private-fixture; pr=7\nsleep() { :; }\n'+block,MODE=mode)

    def test_actual_assessment_callsite_uses_readonly_entry_arguments(self):
        p=self.assessment('assessment_ok')
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(len(self.events()),1)
        args=self.events()[0]['argv']
        self.assertEqual(args[args.index('--flow')+1],'prep-review')
        self.assertEqual(args[args.index('-s')+1],'read-only')

    def test_failed_partial_assessment_never_becomes_successful_approve(self):
        p=self.assessment('assessment_fail')
        self.assertEqual(p.returncode,1,p.stderr)
        self.assertEqual(len(self.events()),4)
        self.assertFalse((self.w/'review.out').exists())
        self.assertFalse(self.routes.exists())

    def test_assessment_fallback_accepts_only_successful_new_attempt(self):
        p=self.assessment('assessment_fallback')
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(len(self.events()),2)
        self.assertTrue((self.w/'review.out').read_text().startswith('VERDICT: APPROVE'))

    def test_malformed_successful_assessment_uses_existing_bound_then_holds(self):
        p=self.assessment('assessment_malformed')
        self.assertEqual(p.returncode,1,p.stderr)
        self.assertEqual(len(self.events()),4)
        self.assertFalse((self.w/'review.out').exists())

    def test_incomplete_unknown_duplicate_or_empty_thread_results_never_dispose(self):
        for output in ('','THREAD Z OPEN unknown\n','THREAD T OPEN one\nTHREAD T OPEN two\n',
                       'THREAD T OPEN \n','preamble\nTHREAD T OPEN reason\n'):
            with self.subTest(output=output):
                p=self.threads(RESULT_TEXT=output)
                self.assertEqual(p.returncode,1,p.stderr)
                self.assertFalse(self.routes.exists())
                self.assertNotIn('reset',(self.root/'git-calls').read_text())

    def test_thread_result_cannot_be_sent_back_after_published_head_changes(self):
        p=self.threads(MOVE_HEAD='1')
        self.assertEqual(p.returncode,1,p.stderr)
        self.assertEqual(len(self.events()),1)
        self.assertFalse(self.routes.exists())

    def test_successful_block_is_valid_review_without_writer_or_extra_attempt(self):
        p=self.assessment('assessment_block')
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(len(self.events()),1)
        self.assertTrue((self.w/'review.out').read_text().startswith('VERDICT: BLOCK'))
        self.assertFalse(self.routes.exists())
