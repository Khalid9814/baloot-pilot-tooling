"""Integration regressions for lesson 353 and retryable execution failures."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from sup.tests import test_audit8_b6_baseline as baseline_fixture
from sup.tests import test_agreement_producer as producer_fixture
from sup.tests.test_polish3_b1_gate import g


class AgreementRetry(unittest.TestCase):
    def fixture(self):
        case=producer_fixture.ProducerTests();case.setUp();self.addCleanup(case.doCleanups)
        return case

    def test_execution_failure_retries_same_signature_without_manual_flag(self):
        case=self.fixture()
        with patch.object(case.p,'launch',side_effect=RuntimeError('launcher temporarily unavailable')):
            first=case.produce()
        self.assertEqual(first['status'],'failed')
        self.assertFalse(case.posted)
        second=case.produce()
        self.assertEqual(second['status'],'agreed')
        self.assertEqual(first['signature'],second['signature'])
        self.assertNotEqual(first['directory'],second['directory'])
        self.assertTrue((Path(first['directory'])/'status.json').exists())
        self.assertFalse((case.state/'ESCALATE-agreement-S1').exists())

    def test_source_transport_failure_before_inputs_retries_automatically(self):
        case=self.fixture()
        with patch.object(case.p,'owner_source',side_effect=OSError('source temporarily unreadable')):
            first=case.produce()
        self.assertEqual(first['status'],'failed')
        self.assertFalse((Path(first['directory'])/'inputs.md').exists())
        self.assertEqual(case.produce()['status'],'agreed')

    def test_input_disagreement_stays_sticky_until_input_changes(self):
        case=self.fixture();case.evidence['open_questions']=['Which rule?']
        first=case.produce();self.assertEqual(first['status'],'escalated')
        launched=list(case.launched)
        self.assertEqual(case.produce(),first)
        self.assertEqual(case.launched,launched)
        case.evidence['open_questions']=[]
        self.assertEqual(case.produce()['status'],'agreed')


class BaselineObservation(unittest.TestCase):
    def test_known_repository_failures_publish_without_escalation(self):
        with tempfile.TemporaryDirectory() as td:
            p,root,_=baseline_fixture.Baseline().run_baseline(td,gate_rc=1)
            self.assertEqual(p.returncode,0,p.stderr)
            state=root/'baloot-state'
            self.assertEqual(json.loads((state/'main-baseline.json').read_text())['steps'],{'verify':1})
            self.assertEqual((state/'main-baseline-failing.txt').read_text(),'verify\n')
            self.assertFalse((state/'ESCALATE-main-baseline').exists())
            attempt=json.loads((state/'main-baseline-last-attempt.json').read_text())
            self.assertEqual((attempt['rc'],attempt['gate_rc']),(0,'1'))

    def test_incomplete_setup_retains_previous_baseline_and_alerts(self):
        with tempfile.TemporaryDirectory() as td:
            p,root,previous=baseline_fixture.Baseline().run_baseline(td,gate_rc=1,setup_valid=False)
            self.assertNotEqual(p.returncode,0)
            self.assertEqual((root/'baloot-state/main-baseline.json').read_text(),previous)
            self.assertTrue((root/'baloot-state/ESCALATE-main-baseline').exists())


class CleanMainGate(unittest.TestCase):
    def run_gate(self,baseline=True,broken=False,changed=False,check_rc=0,not_run=False,base='origin/main'):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        root=Path(tmp.name);repo=root/'repo';repo.mkdir()
        def git(*args):
            return subprocess.check_output(['git','-C',str(repo),*args],text=True,stderr=subprocess.DEVNULL).strip()
        scripts={name:'true' for name in ('db:generate','build:rule-engine','build:game-protocol','lint',
             'verify:source-file-size','verify:import-boundaries','typecheck:specs','verify:game-protocol-contract-index')}
        if broken:scripts['db:generate']='exit 9'
        if check_rc:scripts['lint']='exit '+str(check_rc)
        (repo/'package.json').write_text(json.dumps({'scripts':scripts}))
        (repo/'apps/api').mkdir(parents=True);(repo/'apps/api/package.json').write_text('{}')
        (repo/'scripts').mkdir()
        names=('verify-sec04-private-delivery-boundary.mjs','verify-sensitive-log-redaction.mjs')
        for name in names:(repo/'scripts'/name).write_text('console.log("verified");\n')
        (repo/'.github/workflows').mkdir(parents=True)
        (repo/'.github/workflows/baloot-governance-ci.yml').write_text('jobs:\n  governance-validators:\n    steps:\n      - name: validators\n        run: '+ ' && '.join('node scripts/'+name for name in names)+'\n')
        git('init','-q');git('config','user.name','fixture');git('config','user.email','fixture@example.invalid')
        git('add','.');git('commit','-qm','main fixture without PR trailers')
        git('update-ref','refs/remotes/origin/main','HEAD')
        if changed:
            (repo/'change.mjs').write_text('export const x=1;\n');git('add','.');git('commit','-qm','feature')
        out=root/'baseline.json'
        import gate_speed
        env=dict(BALOOT_GATE_BASELINE_OUT=str(out),BALOOT_GATE_NO_CACHE='1',BALOOT_GATE_STATS=str(root/'stats'))
        discover=g.discover_package_checks
        def checks(*args):
            specs,problems=discover(*args)
            if not_run:specs.append(g.CommandSpec('unexecuted','fixture required lane',not_run='fixture unavailable runner'))
            return specs,problems
        with patch.object(g,'discover_package_checks',side_effect=checks), \
             patch.dict(os.environ,env),patch.object(gate_speed,'CACHE_DIR',root/'cache'), \
             patch.object(gate_speed,'_DUR',root/'cache/durations.json'),patch.object(gate_speed,'STATS_FILE',root/'stats'), \
             contextlib.redirect_stdout(io.StringIO()) as stdout:
            rc=g.main([str(repo),'--base',base,*(['--baseline'] if baseline else [])])
        return rc,json.loads(out.read_text()) if out.exists() else None,stdout.getvalue()

    def test_clean_main_discovers_and_publishes_real_repository_lanes(self):
        rc,data,output=self.run_gate()
        self.assertEqual(rc,0,output)
        self.assertTrue(data['setup_valid']);self.assertTrue(data['complete'])
        self.assertTrue(data['steps']);self.assertTrue(all(v==0 for v in data['steps'].values()))
        self.assertIn('NOT_APPLICABLE: clean main baseline',output)
        self.assertNotIn('commit-trailers', '\n'.join(data['steps']))
        self.assertTrue(any('verify-sec04' in k for k in data['steps']))
        self.assertIn('git diff --check',data['steps'])

    def test_repository_assertion_failure_is_published_as_known_main_failure(self):
        rc,data,output=self.run_gate(check_rc=1)
        self.assertEqual(rc,1,output)
        self.assertTrue(data['complete']);self.assertTrue(data['setup_valid'])
        self.assertEqual(data['steps']['npm run lint'],1)
        self.assertNotIn('commit-trailers','\n'.join(data['steps']))

    def test_timed_out_lane_cannot_publish_as_repository_failure(self):
        rc,data,output=self.run_gate(check_rc=124)
        self.assertNotEqual(rc,0,output);self.assertIsNone(data)

    def test_pr_mode_retains_commit_audit_and_refuses_empty_affected_set(self):
        rc,data,output=self.run_gate(baseline=False)
        self.assertNotEqual(rc,0,output)
        self.assertIn('commit-trailers',output)
        self.assertIn('no affected test inputs',output)

    def test_broken_setup_cannot_publish_baseline(self):
        rc,data,output=self.run_gate(broken=True)
        self.assertNotEqual(rc,0,output);self.assertIsNone(data)

    def test_not_run_lane_cannot_publish_complete_baseline(self):
        rc,data,output=self.run_gate(not_run=True)
        self.assertIsNone(data)
        self.assertIn('NOT_RUN',output)

    def test_baseline_mode_cannot_relabel_feature_head_as_its_own_base(self):
        rc,data,output=self.run_gate(changed=True,base='HEAD')
        self.assertEqual(rc,2,output);self.assertIsNone(data)

    def test_baseline_mode_cannot_hide_pr_changes(self):
        rc,data,output=self.run_gate(changed=True)
        self.assertEqual(rc,2,output);self.assertIsNone(data)
