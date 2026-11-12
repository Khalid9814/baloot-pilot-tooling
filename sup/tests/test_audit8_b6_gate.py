"""Offline gate execution: CI shell properties, durable output and stable inputs."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

DEVTOOLS = Path(os.environ.get('B6_DEVTOOLS', str(Path(os.environ.get('PILOT_TEST_TOOLS_ROOT', '/home/khalid/work/codex-tasks')) / 'devtools')))
sys.path.insert(0, str(DEVTOOLS))
_spec = importlib.util.spec_from_file_location('audit8_b6_gate_under_test', DEVTOOLS / 'gate.py')
g = importlib.util.module_from_spec(_spec); sys.modules[_spec.name] = g; _spec.loader.exec_module(g)


class Execution(unittest.TestCase):
    def test_f090_early_failure_and_pipe_failure_fail_ci_run(self):
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
            for script in ['false\ntrue', 'false | true']:
                result=g.run_spec(g.CommandSpec('workflow','workflow',shell_command=script),Path(d))
                self.assertNotEqual(result.exit_code,0)

    def test_f090_effective_env_cwd_and_shell(self):
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
            repo=Path(d); (repo/'sub').mkdir(); wf=repo/'workflow.yml'
            wf.write_text('''env:
  EXPECT: root
  ROOT_ONLY: inherited
defaults:
  run:
    working-directory: sub
    shell: bash
jobs:
  governance-validators:
    env:
      EXPECT: job
    steps:
      - name: probe
        env:
          EXPECT: step
        run: test "$EXPECT" = step && test "$ROOT_ONLY" = inherited && test "$PWD" = "''' + str(repo/'sub') + '''"
''')
            steps=[g.WorkflowStep('governance-validators','probe','test "$EXPECT" = step && test "$ROOT_ONLY" = inherited && test "$PWD" = "'+str(repo/'sub')+'"')]
            specs=g.workflow_specs(repo,wf,steps,'a'*40,'b'*40,repo/'heavy.sh')
            self.assertEqual(len(specs),1); self.assertIsNone(specs[0].unavailable)
            self.assertEqual(g.run_spec(specs[0],repo).exit_code,0)

    def test_f090_captured_shas_and_yaml_comment_names_keep_existing_workflow_runnable(self):
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
            repo=Path(d); wf=repo/'workflow.yml'
            command='test "$LEGAL_CONSENT_BASE_SHA" = '+('a'*40)+' && test "$LEGAL_CONSENT_HEAD_SHA" = '+('b'*40)
            wf.write_text('jobs:\n  governance-validators:\n    steps:\n      - name: probe (ARCH, #721)\n        env:\n          LEGAL_CONSENT_BASE_SHA: ${{ github.event.pull_request.base.sha }}\n          LEGAL_CONSENT_HEAD_SHA: ${{ github.event.pull_request.head.sha }}\n        run: '+command+'\n')
            specs=g.workflow_specs(repo,wf,[g.WorkflowStep('governance-validators','probe (ARCH, #721)',command)],'a'*40,'b'*40,repo/'heavy.sh')
            self.assertIsNone(specs[0].unavailable)
            self.assertEqual(g.run_spec(specs[0],repo).exit_code,0)

    def test_f090_mutation_wrapper_keeps_errexit(self):
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
            repo=Path(d); wrapper=repo/'heavy.sh';wrapper.write_text('#!/bin/sh\nexec "$@"\n');wrapper.chmod(0o755)
            wf=repo/'workflow.yml';wf.write_text('jobs:\n  governance-validators:\n    steps:\n      - name: mutation test\n        run: |\n          false # --test\n          true\n')
            specs=g.workflow_specs(repo,wf,[g.WorkflowStep('governance-validators','mutation test','false # --test\ntrue')],'a'*40,'b'*40,wrapper)
            self.assertNotEqual(g.run_spec(specs[0],repo).exit_code,0)

    def test_f090_dynamic_or_unsupported_properties_are_unavailable(self):
        with tempfile.TemporaryDirectory() as d:
            repo=Path(d);wf=repo/'workflow.yml'
            for prop in ['shell: python {0}', 'working-directory: ../escape', 'env: {SECRET: "${{ secrets.TOKEN }}"}']:
                wf.write_text('jobs:\n  governance-validators:\n    steps:\n      - name: probe\n        '+prop+'\n        run: true\n')
                spec=g.workflow_specs(repo,wf,[g.WorkflowStep('governance-validators','probe','true')],'a'*40,'b'*40,repo/'heavy.sh')[0]
                self.assertIsNotNone(spec.unavailable,prop)

    def test_f096_log_is_present_while_command_is_still_running(self):
        with tempfile.TemporaryDirectory() as d:
            repo=Path(d);logs=repo/'logs';logs.mkdir()
            code='import sys,time;print("ACTIONABLE_FAILURE",flush=True);time.sleep(30)'
            harness='import gate;from pathlib import Path;gate.run_spec(gate.CommandSpec("hang","hang",argv='+repr([sys.executable,'-c',code])+'),Path('+repr(d)+'),Path('+repr(str(logs))+'),1)'
            env=dict(os.environ,PYTHONPATH=str(DEVTOOLS),PYTHONDONTWRITEBYTECODE='1')
            p=subprocess.Popen([sys.executable,'-c',harness],env=env,stdout=subprocess.DEVNULL,start_new_session=True)
            try:
                deadline=time.monotonic()+3
                while time.monotonic()<deadline:
                    if any('ACTIONABLE_FAILURE' in f.read_text() for f in logs.glob('*.log')):break
                    time.sleep(.03)
                self.assertIsNone(p.poll())
                self.assertTrue(any('ACTIONABLE_FAILURE' in f.read_text() for f in logs.glob('*.log')))
                status=list(logs.glob('*.status.json'));self.assertEqual(json.loads(status[0].read_text())['state'],'RUNNING')
            finally:
                import signal
                os.killpg(p.pid,signal.SIGTERM);p.wait(timeout=5)

    def test_f096_result_excerpt_is_bounded_and_log_complete(self):
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
            root=Path(d)
            result=g.run_spec(g.CommandSpec('verbose','verbose',argv=[sys.executable,'-c','print("ع"*200000);print("TAIL")']),root,root,1)
            self.assertLess(len(result.output),140000)
            log=next(root.glob('*.log'));self.assertGreater(log.stat().st_size,200000)
            self.assertIn('TAIL',result.output)
            self.assertEqual(json.loads(next(root.glob('*.status.json')).read_text())['exit_code'],0)


class GateInputs(unittest.TestCase):
    def run_gate(self, root, mutate=False):
        import gate_speed
        repo=Path(root)/'repo';repo.mkdir();(repo/'apps/api').mkdir(parents=True);(repo/'scripts').mkdir()
        data={'scripts':{'db:generate':'true','build:rule-engine':'true','build:game-protocol':'true'}}
        (repo/'package.json').write_text(json.dumps(data));(repo/'apps/api/package.json').write_text('{}');(repo/'tracked.txt').write_text('original')
        for name in ['verify-sec04-private-delivery-boundary.mjs','verify-sensitive-log-redaction.mjs']:(repo/'scripts'/name).write_text('')
        subprocess.run(['git','init','-q',str(repo)],check=True)
        subprocess.run(['git','-C',str(repo),'add','.'],check=True)
        subprocess.run(['git','-C',str(repo),'-c','user.name=fixture','-c','user.email=fixture@example.invalid','commit','-qm','fixture'],check=True)
        seen=[]
        def run(spec,*args):
            seen.append(spec)
            if mutate and spec.label=='consumer':(repo/'tracked.txt').write_text('changed by check')
            return g.CommandResult(spec,0,.1,'PASS')
        workflow=[g.WorkflowStep('governance-validators','probe','verify-sec04-private-delivery-boundary.mjs verify-sensitive-log-redaction.mjs')]
        wf=repo/'workflow.yml';wf.write_text('jobs: {}')
        # G026: every execution input belongs to the committed fixture tree.
        subprocess.run(['git','-C',str(repo),'add','workflow.yml'],check=True)
        subprocess.run(['git','-C',str(repo),'-c','user.name=fixture','-c','user.email=fixture@example.invalid','commit','-qm','workflow fixture'],check=True)
        with contextlib.ExitStack() as stack, contextlib.redirect_stdout(io.StringIO()):
            for name,value in [('governance_steps',(wf,workflow)),('workflow_specs',[]),('gate_commands',[]),('discover_package_checks',([g.CommandSpec('consumer','true',argv=['true'])],[])),('git_changed_files',(['scripts/fixture.test.mjs'],None)),('workflow_test_coverage',set()),('add_test_specs',[])]:
                stack.enter_context(patch.object(g,name,return_value=value))
            stack.enter_context(patch.object(g,'run_spec',side_effect=run))
            stack.enter_context(patch.object(gate_speed,'cached_pass',return_value=False))
            cache=stack.enter_context(patch.object(gate_speed,'record_pass'))
            baseline=stack.enter_context(patch.object(gate_speed,'write_baseline_out'))
            stack.enter_context(patch.object(gate_speed,'load_baseline',return_value={}))
            stack.enter_context(patch.object(gate_speed,'record_stats'))
            rc=g.main([str(repo),'--base','HEAD'])
        return rc,seen,cache,baseline

    def test_f105_mutation_fails_without_publishing_cache_or_baseline(self):
        with tempfile.TemporaryDirectory() as d:
            rc,_,cache,baseline=self.run_gate(d,mutate=True)
            self.assertNotEqual(rc,0);cache.assert_not_called();baseline.assert_not_called()

    def test_f093_workspace_builds_precede_script_only_consumers(self):
        with tempfile.TemporaryDirectory() as d:
            rc,seen,_,_=self.run_gate(d)
            self.assertEqual(rc,0)
            labels=[s.label for s in seen]; consumer=labels.index('consumer')
            for name in ['build:rule-engine','build:game-protocol']:
                builds=[i for i,s in enumerate(seen) if s.argv and name in s.argv]
                self.assertTrue(builds,name);self.assertLess(builds[0],consumer)


if __name__ == '__main__': unittest.main()
