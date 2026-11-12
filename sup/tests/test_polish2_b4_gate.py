"""B4 gate probes: disposable Git repositories, no heavy lanes or network."""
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

TOOLS = Path(os.environ.get('PILOT_TEST_TOOLS_ROOT', '/home/khalid/work/codex-tasks'))/'devtools'
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location('polish2_b4_gate', TOOLS/'gate.py')
g = importlib.util.module_from_spec(spec);sys.modules[spec.name] = g;spec.loader.exec_module(g)
import gate_speed as speed


class Gate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)/'repo';self.repo.mkdir()
        for name,filename in [('CACHE_DIR','cache'),('BASELINE_FILE','baseline.json'),('STATS_FILE','stats.tsv')]:
            p=patch.object(speed,name,Path(self.tmp.name)/filename);p.start();self.addCleanup(p.stop)
        self.git('init', '-q');self.git('config','user.name','Fixture');self.git('config','user.email','fixture@example.invalid')
        (self.repo/'package.json').write_text('{"scripts":{}}')
        self.git('add','.');self.git('commit','-qm','fixture')
        self.head = self.git('rev-parse','HEAD').strip();self.git('update-ref','refs/remotes/origin/main',self.head)

    def git(self,*args):
        return subprocess.run(['git',*args],cwd=self.repo,check=True,capture_output=True,text=True).stdout

    def test_G026_untracked_inputs_refused_before_and_after_execution(self):
        original = g.input_identity(self.repo)
        (self.repo/'untracked-fix.ts').write_text('export const fixed = true;')
        with self.assertRaises(ValueError):g.input_identity(self.repo)
        (self.repo/'untracked-fix.ts').unlink()
        with contextlib.redirect_stdout(io.StringIO()):
            r=g.run_spec(g.CommandSpec('creates source','creates source',argv=[sys.executable,'-c',
                'from pathlib import Path;Path("new.test.mjs").touch()'],cwd=self.repo),self.repo)
        self.assertEqual(r.exit_code,0)
        with self.assertRaises(ValueError):g.input_identity(self.repo)
        self.assertEqual(original[0],self.head)

    def test_G026_refuses_before_manifest_discovery(self):
        (self.repo/'untracked-helper.py').touch()
        with patch.object(g,'package_manifests') as discovery,contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(g.main([str(self.repo)]),2)
            self.assertEqual(discovery.call_count,0)

    def test_G026_ignored_source_is_rejected_but_declared_build_outputs_survive(self):
        excluded=self.repo/'.git/info/exclude';excluded.write_text('hidden/\nnode_modules/\n.autopilot/\n')
        (self.repo/'hidden').mkdir();(self.repo/'hidden/helper.ts').touch()
        with self.assertRaises(ValueError):g.input_identity(self.repo)
        (self.repo/'hidden/helper.ts').unlink()
        (self.repo/'hidden/extensionless').touch()
        with self.assertRaises(ValueError):g.input_identity(self.repo)
        (self.repo/'hidden/extensionless').unlink()
        (self.repo/'node_modules').mkdir();(self.repo/'node_modules/built.js').touch()
        (self.repo/'.autopilot').mkdir();(self.repo/'.autopilot/task-packet.md').touch()
        self.assertEqual(g.input_identity(self.repo)[0],self.head)

    def test_G026_committed_fixture_preserves_setup_and_mutation_guarantees(self):
        from sup.tests import test_audit8_b6_gate as previous
        for mutate in (False,True):
            with tempfile.TemporaryDirectory() as d:
                rc,seen,cache,baseline=previous.GateInputs().run_gate(d,mutate=mutate)
            if mutate:
                self.assertNotEqual(rc,0);cache.assert_not_called();baseline.assert_not_called()
            else:
                self.assertEqual(rc,0)
                consumer=next(i for i,s in enumerate(seen) if s.label=='consumer')
                for build in ['build:rule-engine','build:game-protocol']:
                    self.assertTrue(any(i<consumer and s.argv and build in s.argv for i,s in enumerate(seen)))

    def test_G030_reconstructed_database_override_never_launches(self):
        wf=self.repo/'workflow.yml';command='true'
        wf.write_text('jobs:\n  governance-validators:\n    steps:\n      - name: probe\n        env:\n          DATABASE_URL: postgresql://operator:secret@127.0.0.1:5432/baloot\n        run: true\n')
        found=g.workflow_specs(self.repo,wf,[g.WorkflowStep('governance-validators','probe',command)],'a'*40,'b'*40,self.repo/'heavy.sh')
        self.assertIsNotNone(found[0].unavailable)
        for name in ['DATABASE_URL','DIRECT_URL','PGHOST','STAB001A_REAL_DATABASE_URL']:
            s=g.CommandSpec('probe','probe',argv=['true'],cwd=self.repo,env={name:'postgresql://operator:secret@localhost:5432/live'})
            with contextlib.redirect_stdout(io.StringIO()),patch.object(g.subprocess,'run') as launch:
                self.assertNotEqual(g.run_spec(s,self.repo).exit_code,0)
                self.assertEqual(launch.call_count,0)

    def test_G030_nonconnecting_placeholder_still_runs(self):
        s=g.CommandSpec('probe','probe',argv=['true'],cwd=self.repo,
                        env={'DATABASE_URL':'postgresql://user:pass@127.0.0.1:1/baloot?schema=public'})
        with contextlib.redirect_stdout(io.StringIO()):self.assertEqual(g.run_spec(s,self.repo).exit_code,0)

    def test_G029_baseline_requires_the_captured_base(self):
        s=g.CommandSpec('lint','npm run lint',argv=['npm','run','lint'],cwd=self.repo)
        # audit11 fix-ledger G014: exit-code equality alone must never excuse a failure.
        failures={'same assertion':1}
        baseline=dict(schema=2,created=time.time(),main_sha='a'*40,environment=speed.environment_identity(self.repo),steps={s.display:1},failures={s.display:failures})
        # Matching local environment is insufficient when the captured base differs.
        self.assertEqual(speed.preexisting_on_main(baseline,s,1,self.head,failures),'')
        baseline['main_sha']=self.head
        self.assertIn('PRE-EXISTING',speed.preexisting_on_main(baseline,s,1,self.head,failures))
        self.assertEqual(speed.preexisting_on_main(baseline,s,1,self.head),'')
        self.assertEqual(speed.preexisting_on_main(baseline,s,1,self.head,{'new assertion':1}),'')

    def test_G103_identity_uses_target_dependencies_independent_of_caller(self):
        other=Path(self.tmp.name)/'caller';other.mkdir()
        previous=Path.cwd()
        try:
            os.chdir(self.repo);a=speed.environment_identity(self.repo)
            os.chdir(other);self.assertEqual(speed.environment_identity(self.repo),a)
            (self.repo/'package-lock.json').write_text('{"lockfileVersion":3}')
            self.assertNotEqual(speed.environment_identity(self.repo),a)
            subdir=self.repo/'subdir';subdir.mkdir()
            s=g.CommandSpec('check','check',cwd=subdir,repository=self.repo)
            # audit11 fix-ledger G014: supply matching assertions while checking
            # that environment identity is rooted in the target, not the caller.
            failures={'same assertion':1}
            baseline=dict(schema=2,created=time.time(),main_sha=self.head,
                          environment=speed.environment_identity(self.repo),steps={s.display:1},failures={s.display:failures})
            self.assertIn('PRE-EXISTING',speed.preexisting_on_main(baseline,s,1,self.head,failures))
        finally:os.chdir(previous)

    def test_G102_selection_and_commands_use_one_base_and_movement_refuses(self):
        seen=[]
        def changed(repo,base):seen.append(base);return ['README.md'],None
        def checks(repo,base):
            seen.append(base)
            from mainsync import gate_commands
            return gate_commands(repo,base)
        def execute(s,*args):
            self.git('update-ref','refs/remotes/origin/main','0'*40)
            return g.CommandResult(s,0,0,'')
        with patch.object(g,'git_changed_files',side_effect=changed),patch.object(g,'gate_commands',side_effect=checks), \
             patch.object(g,'governance_steps',return_value=(self.repo/'absent',[])), \
             patch.object(g,'run_spec',side_effect=execute),contextlib.redirect_stdout(io.StringIO()):
            self.assertNotEqual(g.main([str(self.repo)]),0)
        self.assertEqual(seen,[self.head,self.head])

    def test_G094_real_discovery_opts_in_only_pinned_read_only_checks(self):
        found=[]
        def execute(s,*args):found.append(s);return g.CommandResult(s,0,0,'')
        with patch.object(g,'git_changed_files',return_value=(['README.md'],None)), \
             patch.object(g,'governance_steps',return_value=(self.repo/'absent',[])), \
             patch.object(g,'run_spec',side_effect=execute),patch.object(speed,'record_stats'), \
             contextlib.redirect_stdout(io.StringIO()):g.main([str(self.repo)])
        pure=[s for s in found if getattr(s,'cache_safe',False)]
        self.assertTrue(pure)
        with patch.object(speed,'CACHE_DIR',Path(self.tmp.name)/'cache'):
            tree=speed.tree_sha(self.repo)
            for s in pure:
                speed.record_pass(tree,s,0);self.assertTrue(speed.cached_pass(tree,s))
                self.git('config','core.whitespace','tab-in-indent')
                self.assertFalse(speed.cached_pass(tree,s))
                self.git('config','--unset','core.whitespace')
            for s in found:
                if 'prerequisite' in s.label:self.assertTrue(speed._produces_artifacts(s))


if __name__=='__main__':unittest.main()
