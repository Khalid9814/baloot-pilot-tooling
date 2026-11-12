"""Run harmless real workflow commands through the actual gate scheduler."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from sup.tests.test_polish3_b1_gate import g
import gate_speed
import gate_test_inputs


class Execution(unittest.TestCase):
    def test_G015_unexecuted_text_never_suppresses_affected_test(self):
        for command in ('true || node --test scripts/probe.test.mjs',
                        'echo node --test scripts/probe.test.mjs',
                        'exit 0\nnode --test scripts/probe.test.mjs'):
            with self.subTest(command=command):
                rc,seen=self.run_gate(command,False)
                self.assertEqual(rc,1)
                self.assertTrue(any(s.label=='affected node:test tests' and r==1 for s,r in seen),seen)

    def test_G015_verified_workflow_execution_reuses_success_once(self):
        with patch.dict(os.environ,{'BASH_FUNC_gh%%':'() { return 1; }'}):
            rc,seen=self.run_gate('node --test scripts/probe.test.mjs',True)
        self.assertEqual(rc,0)
        executions=[s for s,r in seen if 'scripts/probe.test.mjs' in (s.shell_command or ' '.join(s.argv or []))]
        self.assertEqual(len(executions),1,[s.display for s in executions])

    def test_G015_shell_startup_override_cannot_supply_execution_proof(self):
        rc,seen=self.run_gate('node --test scripts/probe.test.mjs',False,bootstrap=True)
        self.assertEqual(rc,1)
        self.assertTrue(any(s.label=='affected node:test tests' and r==1 for s,r in seen))

    def run_gate(self,command,passing,bootstrap=False):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);repo=root/'repo';repo.mkdir();(repo/'scripts').mkdir();(repo/'apps/api').mkdir(parents=True)
            (repo/'package.json').write_text(json.dumps({'scripts':{'db:generate':'true','build:rule-engine':'true','build:game-protocol':'true'}}))
            (repo/'apps/api/package.json').write_text('{}')
            path=repo/'scripts/probe.test.mjs'
            path.write_text("import {test} from 'node:test';import assert from 'node:assert/strict';test('guarded',()=>assert.equal(1,"+('1' if passing else '2')+"));\n")
            validators=['verify-sec04-private-delivery-boundary.mjs','verify-sensitive-log-redaction.mjs']
            for name in validators:(repo/'scripts'/name).write_text('')
            (repo/'.gitignore').write_text('.autopilot/\n')
            workflow=[g.WorkflowStep('governance-validators','probe',command),
                      g.WorkflowStep('governance-validators','validators','true # '+' '.join(validators))]
            wf=repo/'workflow.yml'
            import yaml
            steps=[{'name':s.name,'run':s.command} for s in workflow]
            if bootstrap:
                startup=repo/'bootstrap.sh';startup.write_text('node(){ return 0; }\n')
                steps[0]['env']={'BASH_ENV':str(startup)}
            wf.write_text(yaml.safe_dump({'jobs':{'governance-validators':{'steps':steps}}}))
            def git(*args):return subprocess.check_output(['git','-C',str(repo),*args],text=True).strip()
            git('init','-q');git('add','.');git('-c','user.name=Fixture','-c','user.email=f@example.invalid','commit','-qm','fixture')
            seen=[];execute=g.run_spec
            def run(spec,*args):
                result=execute(spec,*args);seen.append((spec,result.exit_code));return result
            with contextlib.ExitStack() as stack,contextlib.redirect_stdout(io.StringIO()):
                for name,value in [('governance_steps',(wf,workflow)),('gate_commands',[]),
                                   ('discover_package_checks',([],[])),('git_changed_files',(['scripts/probe.test.mjs'],None)),
                                   ('dart_test_specs',[]),('workflow_test_inputs',(set(),[]))]:
                    stack.enter_context(patch.object(g,name,return_value=value))
                stack.enter_context(patch.object(gate_test_inputs,'imported_paths',side_effect=lambda repo,path:{path.resolve()}))
                stack.enter_context(patch.object(g,'run_spec',side_effect=run))
                for name,value in [('cached_pass',False),('load_baseline',{}),('area_skip',0)]:
                    stack.enter_context(patch.object(gate_speed,name,return_value=value))
                for name in ('record_pass','write_baseline_out','record_stats'):
                    stack.enter_context(patch.object(gate_speed,name))
                rc=g.main([str(repo),'--base','HEAD'])
            return rc,seen
