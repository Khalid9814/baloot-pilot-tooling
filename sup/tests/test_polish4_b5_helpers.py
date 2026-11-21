"""Regression pairs through real helper subprocesses with private state."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location('b5_'+name.replace('-', '_'), ROOT/'sup'/name)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def executable(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('#!/bin/bash\n'+body+'\n'); path.chmod(0o755)


class Helpers(unittest.TestCase):
    def test_G082_baloot_source_citations_and_missing_coordinate(self):
        guidance = load('guidance-check.py')
        with tempfile.TemporaryDirectory() as td:
            for suffix in ('dart', 'tsx', 'yaml', 'ts', 'jsx', 'sql', 'py', 'mjs'):
                text = 'The repository contract requires stale stateVersion rejection: apps/mobile/lib/x.'+suffix+':12'
                self.assertEqual(guidance.check('7', text, Path(td)), [], suffix)
            self.assertTrue(guidance.check('7', 'The repository contract requires stale stateVersion rejection', Path(td)))

    def test_G082_real_guidance_publisher_accepts_baloot_coordinates_and_refuses_uncited_claim(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); (root/'sup').mkdir(); state = root/'baloot-state'; state.mkdir()
            for name in ('guidance-check.py', 'publish-guidance.sh'):
                (root/'sup'/name).write_text((ROOT/'sup'/name).read_text().replace('/home/khalid/work/baloot-autopilot3', str(root)))
            draft = root/'draft.md'; published = state/'guidance-7.md'
            for suffix in ('dart', 'tsx', 'yaml'):
                draft.write_text('The repository contract requires stale stateVersion rejection: apps/mobile/lib/x.'+suffix+':12\n')
                result = subprocess.run(['bash', str(root/'sup/publish-guidance.sh'), '7', str(draft)], capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(published.read_bytes(), draft.read_bytes())
            before = published.read_bytes()
            draft.write_text('The repository contract requires stale stateVersion rejection.\n')
            self.assertNotEqual(subprocess.run(['bash', str(root/'sup/publish-guidance.sh'), '7', str(draft)], capture_output=True, timeout=10).returncode, 0)
            self.assertEqual(published.read_bytes(), before)

    def test_G089_credit_decimal_counter_and_code_injection_refusal(self):
        from sup.tests import repair_credit_fixture as fixture
        for value in ('5', '0005', '-1', '9'*200, 'PATH[$(touch SENTINEL)]'):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as td:
                root = Path(td); state = root/'baloot-state'; state.mkdir()
                fixture.install(root)
                sentinel = root/'executed'
                value=value.replace('SENTINEL',str(sentinel))
                counter = state/'fixcount-7'
                evidence = state/'evidence-7.md'; evidence.write_text('original\n')
                if value in ('5', '0005'):
                    attempts=fixture.seed(root)
                    counter.write_text(value+'\n')
                    proof,sha=fixture.credit_proof(root,attempts)
                    result=fixture.credit(root,proof,sha)
                else:
                    # Malformed legacy input is refused at explicit adoption;
                    # it cannot manufacture real creditable attempt identities.
                    counter.write_text(value+'\n')
                    proof,sha=fixture.proof(root,'adopt',baseline=3,
                        inventory=fixture.legacy_inventory(state,7),unknown=False)
                    result=subprocess.run(['python3',str(root/'sup/pr_lifecycle.py'),
                        '--maintenance',str(state),'7','adopt',str(proof),sha],
                        env=fixture.environment(state),capture_output=True,text=True,timeout=40)
                self.assertFalse(sentinel.exists(), 'counter bytes executed as Bash code')
                if value in ('5', '0005'):
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(counter.read_text(), '3\n')
                    self.assertTrue(fixture.load(state,7)['credit_regate'])
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertTrue(any(text in result.stderr for text in ('legacy fix counter','supported range','bounded repair record','byte limit')),result.stderr)
                    self.assertEqual(counter.read_text(), value+'\n')
                    self.assertEqual(evidence.read_text(), 'original\n')

    def test_G083_real_digest_and_lost_work_keep_the_selected_roots(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); pilot = root/'pilot'; selected = root/'selected'
            (pilot/'sup').mkdir(parents=True); (pilot/'baloot-state').mkdir()
            (selected/'state/priority-queue').mkdir(parents=True); (root/'bin').mkdir()
            (pilot/'baloot-log.txt').write_text('other history\n')
            protected = pilot/'baloot-state/unpushed-work.md'; protected.write_text('SENTINEL\n')
            (selected/'history.txt').write_text('')
            (pilot/'sup/digest.sh').write_text((ROOT/'sup/digest.sh').read_text())
            from sup.tests.health_fixture import install_health
            install_health(pilot)
            (pilot/'sup/lost-work.py').write_text((ROOT/'sup/lost-work.py').read_text().replace('/home/khalid/work/baloot-autopilot3', str(pilot)))
            executable(root/'bin/gh', 'exit 0')
            env = dict(os.environ, DIGEST_STATE=str(selected/'state'), DIGEST_LOG=str(selected/'history.txt'),
                       DIGEST_REPO=str(root), PATH=str(root/'bin')+':'+os.environ['PATH'])
            result = subprocess.run(['bash', str(pilot/'sup/digest.sh'), '--collect'], env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
            self.assertEqual(protected.read_text(), 'SENTINEL\n')
            self.assertTrue((selected/'state/unpushed-work.md').is_file())
            (selected/'history.txt').unlink()
            cursor = (selected/'state/sup-digest/log-offset').read_bytes()
            self.assertNotEqual(subprocess.run(['bash', str(pilot/'sup/digest.sh'), '--collect'], env=env, capture_output=True, timeout=10).returncode, 0)
            self.assertEqual((selected/'state/sup-digest/log-offset').read_bytes(), cursor)

    def test_G116_marker_writer_isolates_its_log_and_reports_write_failure(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); pilot = root/'pilot'; state = root/'selftest-state'
            (pilot/'sup').mkdir(parents=True); state.mkdir(); (root/'bin').mkdir()
            (pilot/'baloot-log.txt').write_text('SENTINEL\n')
            from shutil import copyfile
            for helper in ('decision-sync.sh','decision_inventory.py','pr_lifecycle.py'):
                copyfile(ROOT/'sup'/helper,pilot/'sup'/helper)
            from sup.tests.c2_fixture_runtime import install
            install(pilot/'sup')
            script = pilot/'sup/light-gate-sync.sh'
            script.write_text((ROOT/'sup/light-gate-sync.sh').read_text().replace('/home/khalid/work/baloot-autopilot3', str(pilot)))
            executable(root/'bin/gh', 'printf "7\\tapp/dependabot\\tfixture\\n"')
            env = dict(os.environ, BALOOT_STATE=str(state), PILOT_TEST_ROOT=str(root), PATH=str(root/'bin')+':'+os.environ['PATH'])
            run = lambda: subprocess.run(['bash', str(script)], env=env, capture_output=True, text=True, timeout=10)
            result = run(); self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((pilot/'baloot-log.txt').read_text(), 'SENTINEL\n')
            self.assertTrue((state/'github-ci-only-7').is_file())
            self.assertTrue((state/'light-gate-sync.log').is_file())
            (state/'github-ci-only-7').unlink()
            (state/'light-gate-sync.log').unlink(); (state/'light-gate-sync.log').mkdir()
            self.assertNotEqual(run().returncode, 0, 'required log write must not be swallowed')
            (state/'github-ci-only-7').unlink(missing_ok=True)
            (state/'light-gate-sync.log').rmdir()
            (state/'github-ci-only-7.tmp').mkdir()
            self.assertNotEqual(run().returncode, 0, 'required marker write must not be swallowed')

    def test_G116_real_selftest_subprocess_reaches_marker_writer_without_live_log_write(self):
        # Run the real orchestration; external services and the full-suite
        # entrypoint are fixture stand-ins, so this stays a focused offline test.
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); pilot = root/'pilot'; sup = pilot/'sup'; sup.mkdir(parents=True)
            (pilot/'baloot-state').mkdir(); (root/'bin').mkdir()
            live_log = pilot/'baloot-log.txt'; live_log.write_text('PRODUCTION SENTINEL\n')
            for name in ('selftest.sh', 'light-gate-sync.sh', 'decision_inventory.py'):
                source = ROOT/'sup'/name
                target = sup/name
                if name == 'decision_inventory.py':
                    from shutil import copyfile
                    copyfile(source, target)
                    continue
                text = source.read_text().replace('/home/khalid/work/baloot-autopilot3', str(pilot))
                text = text.replace('/home/khalid/work/codex-tasks', str(root/'tools'))
                (sup/name).write_text(text)
            tools = root/'tools'; (tools/'devtools').mkdir(parents=True); (tools/'sknana-tools').mkdir()
            (tools/'sknana-tools/cmdlink.sh').write_text('exit 0\n')
            for path in (pilot/'watchdog.py', pilot/'governor.py', tools/'devtools/gate.py', tools/'devtools/overlapcheck.py'):
                path.write_text('')
            for name in ('checks-judge.sh', 'claim.sh', 'fair-order.sh', 'test-gpush.sh',
                         'test-guidance-check.sh', 'test-block-sig.sh', 'enforcement-selftest.sh'):
                executable(sup/name, 'exit 0')
            executable(sup/'final-state-body.sh', 'exit 1')
            executable(root/'bin/gh', 'case "$*" in *number,title,author*) printf "7\\tapp/dependabot\\tfixture\\n";; *unique*) echo "[]";; esac\nexit 0')
            env = dict(os.environ, PILOT_TREE=str(pilot), PILOT_TEST_TOOLS_ROOT=str(tools),
                       CODEX_TASKS_DEVTOOLS=str(tools/'devtools'), PILOT_TEST_ROOT=str(root/'isolated'),
                       PATH=str(root/'bin')+':'+os.environ['PATH'])
            from sup.tests.support.size_policy import policy_parent
            # Seal this fixture's actual tools before its trusted parent commit.
            import hashlib,json,shutil
            sealed=pilot/'companion';shutil.copytree(tools,sealed)
            members={p.relative_to(tools).as_posix():dict(sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
                     executable=bool(p.stat().st_mode&0o111)) for p in tools.rglob('*') if p.is_file()}
            (sealed/'manifest.json').write_text(json.dumps(dict(schema=1,files=members)))
            env.update(policy_parent(pilot, ROOT))
            # An isolated caller has no implicit parent, even if the outer
            # suite supplied one. Missing input must refuse before any marker.
            missing = dict(env); missing.pop('TRUSTED_PR_BASE')
            refused = subprocess.run(['bash', str(sup/'selftest.sh')], env=missing,
                                     capture_output=True, text=True, timeout=15)
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn('set the reviewed parent commit', refused.stderr)
            self.assertFalse((root/'isolated/selftest-state/github-ci-only-7').exists())
            result = subprocess.run(['bash', str(sup/'selftest.sh')], env=env, capture_output=True, text=True, timeout=15)
            self.assertIn('PASS  syntax of every pilot script; size ratchet', result.stdout,
                          result.stdout + result.stderr)
            # Other historical GitHub selftests intentionally lack their online
            # fixtures here; only the real selftest -> marker boundary is judged.
            self.assertIn('light-gate markers present', result.stdout)
            self.assertEqual(live_log.read_text(), 'PRODUCTION SENTINEL\n')
            state = root/'isolated/selftest-state'
            self.assertTrue((state/'github-ci-only-7').is_file())
            self.assertIn('PR #7', (state/'light-gate-sync.log').read_text())


if __name__ == '__main__': unittest.main()
