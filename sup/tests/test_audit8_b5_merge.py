"""Focused merge-slot regressions with fake GitHub and real host slot locks."""
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import merge_enforcement as m


class Regate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name); self.tools = self.root/'tools'; self.tools.mkdir()
        for name in ('gate_slots.py', 'gate_slot_run.py','resource_lifetime.py'):
            shutil.copy2(Path(os.environ.get('PILOT_TEST_TOOLS_ROOT', '/home/khalid/work/codex-tasks'))/'devtools'/name, self.tools/name)
        self.repo = self.root/'repo'; self.repo.mkdir()
        self.log = self.root/'regate.log'; self.locks = self.root/'slots'; self.locks.mkdir()
        self.env = patch.dict(os.environ, {'GATE_SLOT_DIR':str(self.locks), 'GATE_MAX_CONCURRENT':'1', 'GATE_SLOT_HELD':'0'})
        self.env.start(); self.addCleanup(self.env.stop)

    def run_gate(self, text):
        (self.tools/'gate.py').write_text(text)
        return m.regate(self.repo, self.log, self.tools)

    def test_F020_busy_host_defers_without_waiting_under_merge_lock(self):
        with (self.locks/'slot-0.lock').open('w') as f:
            fcntl.flock(f, fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.assertEqual(self.run_gate('raise SystemExit("must not run")'), 75)
        self.assertIn('capacity', self.log.read_text())

    def test_F020_gate_execution_has_hard_deadline(self):
        with patch.object(m.subprocess, 'run', side_effect=subprocess.TimeoutExpired('gate', 1)) as run:
            self.assertEqual(self.run_gate(''), 75)
        self.assertIn('timeout', run.call_args.args[0])
        self.assertIn('2400', run.call_args.args[0])
        self.assertLessEqual(run.call_args.kwargs['timeout'], 2440)

    def test_F021_missing_dependency_is_infra_and_never_code_fix(self):
        self.assertEqual(self.run_gate('print("node: command not found"); raise SystemExit(127)'), 75)
        self.assertIn('INFRA', self.log.read_text())

    def test_F021_assertion_is_still_real_failure(self):
        self.assertEqual(self.run_gate('print("AssertionError: expected 3"); raise SystemExit(1)'), 1)
        self.assertIn('AssertionError: expected 3', self.log.read_text())

    def test_F022_early_failure_retains_current_stdout_and_never_stale_summary(self):
        (self.root/('gate-'+'a'*12+'-summary.md')).write_text('STALE WRONG HEAD SUMMARY')
        self.assertEqual(self.run_gate('print("FAIL_CLOSED: current discovery error"); raise SystemExit(1)'), 1)
        self.assertIn('current discovery error', self.log.read_text())
        self.assertNotIn('STALE WRONG HEAD SUMMARY', self.log.read_text())

    def test_pass_releases_capacity_and_keeps_return_code(self):
        self.assertEqual(self.run_gate('print("current gate passed")'), 0)
        self.assertEqual(self.run_gate('print("second gate passed")'), 0)

    def test_F021_merge_slot_infra_uses_noncounting_requeue_and_frees_slot(self):
        source=(SUP.parent/'mergegate.sh').read_text()
        start=source.index('    local _grc _ev=')
        end=source.index('    [ -n "$_main_sha" ] && touch',start)
        block=source[start:end]
        (self.root/'enforce-regate.log').write_text('current infrastructure diagnostic')
        script='W="$CASE"; S="$CASE"; D="$ROOT"; pr=7; GATE_SHA=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa; _main_sha=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb\npython3() { return 75; }; log() { :; }; send_back() { echo "$*" > "$CASE/sent-back"; }\nprobe() {\n'+block+'\n}; probe'
        r=subprocess.run(['bash','-c',script],env={**os.environ,'CASE':str(self.root),'ROOT':str(SUP.parent)},capture_output=True,text=True)
        self.assertEqual(r.returncode,2,r.stderr)
        self.assertTrue((self.root/'sent-back').read_text().startswith('checks-infra '))
        self.assertIn('current infrastructure diagnostic',(self.root/'gate-failure.log').read_text())


class Candidate(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.state=self.root/'state';self.state.mkdir()
        self.repo=self.root/'repo';self.repo.mkdir()
    def row(self):
        repo = {'full_name':'Khalid9814/baloot-platform'}
        return {'number':7, 'state':'open', 'head':{'sha':'a'*40,'ref':'codex/task','repo':repo},
                'base':{'ref':'main','repo':repo}}

    def candidate(self, row):
        def git(repo, *args):
            if args[0]=='remote': return 'git@github.com:Khalid9814/baloot-platform.git\n'
            if args[0]=='rev-parse': return 'a'*40
            if args[0]=='diff': return 'src/ok.py\n'
            return ''
        with patch.object(m,'run',return_value=json.dumps(row)), patch.object(m,'git',side_effect=git):
            return m.candidate(self.repo,self.state,7)

    def test_F030_release_base_cannot_use_main_evidence(self):
        row=self.row();row['base']['ref']='release'
        with self.assertRaises(ValueError):self.candidate(row)

    def test_F030_foreign_repo_or_head_cannot_use_canonical_evidence(self):
        for side in ('base','head'):
            row=self.row();row[side]['repo']={'full_name':'other/repo'}
            with self.subTest(side=side),self.assertRaises(ValueError):self.candidate(row)

    def test_F030_wrong_origin_is_rejected_before_fetch(self):
        with patch.object(m,'run',return_value=json.dumps(self.row())),patch.object(m,'git',return_value='https://github.com/other/repo.git'):
            with self.assertRaises(ValueError):m.candidate(self.repo,self.state,7)

    def test_canonical_candidate_remains_admissible(self):
        self.assertEqual(self.candidate(self.row())['number'],7)
        self.assertTrue((self.state/'.claimlock.mutex').is_file())


class CheckEvidence(unittest.TestCase):
    def test_F023_nonrequired_failure_includes_assertion_or_explicit_missing_logs(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);gh=root/'gh';gh.write_text('#!/bin/bash\necho "AssertionError: exact failing assertion"\n');gh.chmod(0o755)
            code='source "$MERGEGATE"; R=Khalid9814/baloot-platform; merge_check_evidence "$HEAD" "$BAD"'
            env={**os.environ,'PATH':str(root)+':'+os.environ['PATH'], 'MERGEGATE':str(SUP.parent/'mergegate.sh'),
                 'HEAD':'a'*40,'BAD':'CI / nonrequired\tcompleted\tfailure\thttps://github.com/Khalid9814/baloot-platform/actions/runs/11/job/22'}
            r=subprocess.run(['bash','-c',code],env=env,capture_output=True,text=True,timeout=5)
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertIn('AssertionError: exact failing assertion',r.stdout)
            gh.write_text('#!/bin/bash\nexit 1\n')
            r=subprocess.run(['bash','-c',code],env=env,capture_output=True,text=True,timeout=5)
            self.assertIn('logs unavailable',r.stdout)
            self.assertIn('gh run view -R Khalid9814/baloot-platform --job 22 --log-failed',r.stdout)


if __name__ == '__main__':unittest.main()
