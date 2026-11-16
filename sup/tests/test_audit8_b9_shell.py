"""Batch 9 shell launchers use disposable roots and stub only external commands."""
import os
import json,time
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from sup.tests import test_github_ask as ask_fixture

ROOT=Path(__file__).resolve().parents[2]


class Unhold(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)/'baloot-autopilot3';self.root.mkdir()
        (self.root/'baloot-state').mkdir();(self.root/'bin').mkdir()
        gh=self.root/'bin/gh';gh.write_text('''#!/bin/bash
printf "%s\\n" "$*" >> "'''+str(self.root/'baloot-state/calls')+'''"
if [[ "$*" == *"pr view"* && "$*" == *"--json state,labels"* ]]; then
  n=0; [ ! -f "'''+str(self.root/'baloot-state/view-count')+'''" ] || read -r n < "'''+str(self.root/'baloot-state/view-count')+'''"
  n=$((n+1)); printf '%s\\n' "$n" > "'''+str(self.root/'baloot-state/view-count')+'''"
  if [ "$n" -eq 1 ]; then
    printf '%s\\n' '{"state":"OPEN","labels":[{"name":"autopilot:needs-fix"},{"name":"autopilot:preparing"},{"name":"autopilot:ready"},{"name":"autopilot:hold"},{"name":"autopilot:escalated"}]}'
  else
    printf '{"state":"OPEN","labels":[{"name":"autopilot:%s"}]}\\n' "${TEST_TARGET_STATE:-prepared}"
  fi
fi
''');gh.chmod(0o755)
        from sup.tests.c2_fixture_runtime import install
        install(self.root/'sup')
        self.script=self.root/'unhold.sh';self.script.write_text((ROOT/'sup/unhold.sh').read_text().replace('/home/khalid/work/baloot-autopilot3',str(self.root)))
    def run_(self,*args):
        from state_generation import snapshot,pr_revision
        from code_generation import source_generation
        subprocess.run(['git','init','-q',str(self.root)],check=True)
        subprocess.run(['git','-C',str(self.root),'add','.'],check=True)
        subprocess.run(['git','-C',str(self.root),'-c','user.name=fixture','-c','user.email=f@local','commit','--allow-empty','-qm','fixture'],check=True)
        record=snapshot(self.root/'baloot-state');generation=source_generation(self.root.parent)['generation']
        # root is the fixture pilot, whose sibling layout is selected by source_generation.
        receipt=dict(version=1,status='ok',observed=time.time(),code_generation=generation,state_revision=record['revision'],pr_revisions={'7':pr_revision(record,7)})
        (self.root/'baloot-state/sync-result.json').write_text(json.dumps(receipt))
        target=args[1] if len(args)>1 else 'needs-fix'
        shell_args=[generation if arg=='__SOURCE_GENERATION__' else arg for arg in args]
        return subprocess.run(['bash',str(self.script),*shell_args],env=dict(os.environ,PATH=str(self.root/'bin')+':'+os.environ['PATH'],TEST_TARGET_STATE=target),capture_output=True,text=True,timeout=5)
    def test_F152_prepared_replaces_needs_fix_and_all_workflow_states(self):
        r=self.run_('7','prepared');self.assertEqual(r.returncode,0,r.stderr)
        call=next(line for line in (self.root/'baloot-state/calls').read_text().splitlines()
                  if line.startswith('pr edit 7 '))
        for state in ['needs-fix','preparing','ready','hold','escalated']:
            self.assertIn('--remove-label autopilot:'+state,call)
        self.assertIn('--add-label autopilot:prepared',call)
    def test_F152_invalid_target_and_active_worker_cannot_be_overridden(self):
        self.assertNotEqual(self.run_('7','unknown').returncode,0)
        for name in ['claimlock-7','working-7']:
            p=self.root/'baloot-state'/name
            if name.startswith('claim'):p.mkdir()
            else:p.write_text(str(os.getpid()))
            self.assertNotEqual(self.run_('7','prepared').returncode,0,name)
            if p.is_dir():p.rmdir()
            else:p.unlink()
        self.assertFalse((self.root/'baloot-state/calls').exists())


class GithubAsk(unittest.TestCase):
    def test_F144_invalid_head_only_approval_does_not_suppress_question(self):
        f=ask_fixture.GithubAsk();f.setUp();self.addCleanup(f.tearDown)
        (Path(f.d)/'state/owner-approved-github-7').write_text(f'abc ledger:2026 {f.head}\n')
        with patch.dict(os.environ,DRYRUN='1'):r=f.run_ask()
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertIn('exact-diff approval: #7',r.stdout)
    def test_F157_generated_template_is_accepted_by_canonical_grammar(self):
        f=ask_fixture.GithubAsk();f.setUp();self.addCleanup(f.tearDown)
        with patch.dict(os.environ,DRYRUN='1'):text=f.run_ask().stdout
        self.assertIn(f'GITHUB-APPROVAL pr=#7 head={f.head} diff=',text)
        self.assertIn(' Question: «',text)
        self.assertNotIn('Question must name',text)


class Postmerge(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.state=self.root/'pilot/baloot-state';self.state.mkdir(parents=True);(self.root/'bin').mkdir();(self.root/'pilot/sup').mkdir()
        self.sha='a'*40
        self.stub('gh',f'echo {self.sha}\n')
        self.stub('git','''case "$*" in *"worktree add"*) mkdir -p "${@: -2:1}/apps/api";; *rev-parse*) echo aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa;; esac
exit 0
''')
        self.stub('npm','echo "${NPM_CONFIG_FETCH_TIMEOUT:-missing} ${NPM_CONFIG_FETCH_RETRIES:-missing}"\nexit "${TEST_INSTALL_RC:-0}"\n')
        self.stub('timeout','echo "$*" >> "'+str(self.root/'timeouts')+'"\nif [ "$1" = -k ]; then shift 2; fi\nshift\n"$@"\n')
        # The actual archive writer is used. Only the expensive gate is a fixture.
        import shutil
        shutil.copyfile(ROOT/'sup/record-gate-pass.py',self.root/'pilot/sup/record-gate-pass.py')
        shutil.copyfile(ROOT/'sup/gate_manifest.py',self.root/'pilot/sup/gate_manifest.py')
        from sup.tests.gate_manifest_fixture import FAKE_GATE
        (self.root/'gate.py').write_text('print("gate executed")\n')
        wrapper=self.root/'fixture-gate-executor.py'
        wrapper.write_text('import runpy\nrunpy.run_path('+repr(str(self.root/'gate.py'))+',run_name="__main__")\n'+FAKE_GATE)
        script=(ROOT/'sup/postmerge-heavy.sh').read_text().replace('/home/khalid/work/baloot-autopilot3',str(self.root/'pilot')).replace('/home/khalid/work/baloot-platform',str(self.root/'repo')).replace('\"$tools/gate.py\"',str(self.root/'fixture-gate-executor.py'))
        self.script=self.root/'postmerge.sh';self.script.write_text(script)
    def stub(self,name,text):
        p=self.root/'bin'/name;p.write_text('#!/bin/bash\n'+text);p.chmod(0o755)
    def run_(self,rc=0):
        return subprocess.run(['bash',str(self.script),'7',self.sha],env=dict(os.environ,PATH=str(self.root/'bin')+':'+os.environ['PATH'],TEST_INSTALL_RC=str(rc),GATE_SLOT_DIR=str(self.root/'slots')),capture_output=True,text=True,timeout=10)
    def test_F099_setup_failure_is_archived_without_gate_attempt(self):
        r=self.run_(1);self.assertNotEqual(r.returncode,0)
        self.assertFalse((self.state/'postmerge-heavy-7.attempt.json').exists())
        logs=list((self.state/'gate-logs').glob('*.log'));self.assertEqual(len(logs),1)
        self.assertIn('SETUP_FAILED',logs[0].read_text())
        self.assertFalse((self.state/'heavy-gate-pass.tsv').exists())
    def test_F099_actual_gate_execution_still_records_attempt_and_pass(self):
        r=self.run_();self.assertEqual(r.returncode,0,r.stderr)
        self.assertTrue((self.state/'postmerge-heavy-7.attempt.json').is_file())
        self.assertIn('post-merge-main',(self.state/'heavy-gate-pass.tsv').read_text())
    def test_F100_install_calls_have_shared_deadline_and_fast_fetch_settings(self):
        r=self.run_();self.assertEqual(r.returncode,0,r.stderr)
        calls=(self.root/'timeouts').read_text().splitlines()
        npm=[l for l in calls if 'npm ci' in l];self.assertEqual(len(npm),2,calls)
        self.assertTrue(all(int(l.split()[2] if l.startswith('-k ') else l.split()[0])<=900 for l in npm))
        log=next((self.state/'gate-logs').glob('*.log')).read_text();self.assertIn('60000 2',log)


class Review(unittest.TestCase):
    def run_result(self,rc=1,verdict='',current=True,attempts=0):
        # G032/G103: execute the real selector; removed local completion could
        # certify an older attempt after CLI failure. It must remain disabled.
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);d=Path(tmp.name)
        ar=d/'autoreview';ar.mkdir();(ar/'MODE').write_text('local')
        for name in ('done','logs','failed','attempts'):(ar/name).mkdir()
        (ar/'attempts/7-head').write_text('x\n'*attempts)
        (ar/'logs/7-head.log').write_text(verdict)
        (d/'baloot-autoreview-cloud.sh').write_text('touch "'+str(d/'launched')+'"\n')
        script=d/'selector.sh';script.write_text((ROOT/'baloot-autoreview.sh').read_text().replace('/home/khalid/work/baloot-autopilot3',str(d)))
        before={str(p.relative_to(d)):p.read_bytes() for p in d.rglob('*') if p.is_file()}
        result=subprocess.run(['bash',str(script)],env=dict(os.environ,BALOOT2_SHADOW='0',DRYRUN=''),capture_output=True,text=True)
        self.assertEqual(result.returncode,2,result.stderr)
        self.assertIn('REVIEW_CONFIGURATION_ERROR',result.stderr)
        self.assertEqual(before,{str(p.relative_to(d)):p.read_bytes() for p in d.rglob('*') if p.is_file()})
        self.assertFalse((d/'launched').exists())
        return ar

    def test_F113_crash_or_missing_verdict_cannot_complete_disabled_local(self):
        d=self.run_result();self.assertFalse((d/'done/7-head').exists())
        self.assertEqual((d/'attempts/7-head').read_text(),'')

    def test_F113_older_durable_verdict_after_cli_failure_cannot_complete(self):
        d=self.run_result(rc=124,verdict='PASS')
        self.assertFalse((d/'done/7-head').exists())

    def test_F113_disabled_local_preserves_attempts_and_does_not_invent_exhaustion(self):
        d=self.run_result(attempts=2)
        self.assertEqual(len((d/'attempts/7-head').read_text().splitlines()),2)
        self.assertFalse((d/'done/7-head').exists())
        self.assertFalse((d/'failed/7-head').exists())
        self.assertFalse((d/'ESCALATE-reviewtimeout-7').exists())


if __name__=='__main__':unittest.main()
