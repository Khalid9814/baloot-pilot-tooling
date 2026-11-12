"""B4 gate regressions. All shell execution uses temporary fake policy/tools."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from sup.tests.owner_fixture import write as owner_fixture
from sup.tests import test_owner_ledger_chain as owner_chain_fixture

ROOT = Path(__file__).resolve().parents[2]


def shell(code, cwd, env=None):
    return subprocess.run(['bash', '-c', code], cwd=cwd,
                          env=dict(os.environ, **(env or {})), text=True, capture_output=True)


def source_gate():
    # Source the full effective production chain, replacing only its absolute source location.
    return ROOT.joinpath('gate.sh').read_text().replace(
        '. /home/khalid/work/baloot-autopilot3/gate-summary.sh',
        f'. {ROOT}/gate-summary.sh')


class GateTests(unittest.TestCase):
    def test_f088_all_61_pins_are_selected(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d); (p/'scripts').mkdir()
            for i in range(61): (p/f'scripts/t{i:02}.test.mjs').touch()
            r = shell(source_gate() + '\ngit() { if [ "$1" = diff ]; then echo scripts/shared.mjs; elif [ "$1" = grep ]; then printf "%s\\n" scripts/*.test.mjs; fi; }; gate_pinned_tests base', p)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(len(r.stdout.splitlines()), 61)

    def test_f084_tap_assertions_compare_diagnostics_and_nested_names(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            # Real node:test TAP includes ERR_TEST_FAILURE for an ordinary assertion.
            script = "const {test}=require('node:test'); const a=require('node:assert/strict'); test('parent',async t=>{await t.test('child',()=>a.equal(1,2));});"
            r = subprocess.run(['node', '--test-reporter=tap', '-e', script], capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            (p/'a').write_text(r.stdout); (p/'b').write_text(r.stdout)
            r = shell(source_gate() + f'\ngate_tap_same_failures {p}/a {p}/b', p)
            self.assertEqual(r.returncode, 0, r.stderr)
            for change in (lambda t: t.replace('expected: 2', 'expected: 3'),
                           lambda t: t.replace('parent', 'different parent'),
                           lambda t: t.replace('# fail 2', '# fail 3'),
                           lambda t: t + '\nError: loader failed\n',
                           lambda t: t[:t.index('1..1\n# tests')]):
                (p/'b').write_text(change((p/'a').read_text()))
                r = shell(source_gate() + f'\ngate_tap_same_failures {p}/a {p}/b', p)
                self.assertNotEqual(r.returncode, 0, (p/'b').read_text())

    def test_f084_describe_suite_failure_is_ordinary_assertion_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            script="const {describe,it}=require('node:test'); const a=require('node:assert/strict'); describe('suite',()=>it('case',()=>a.equal(1,2)));"
            r=subprocess.run(['node','--test-reporter=tap','-e',script],capture_output=True,text=True)
            self.assertNotEqual(r.returncode,0)
            (p/'a').write_text(r.stdout)
            r=shell(source_gate()+f'\ngate_tap_same_failures {p}/a {p}/a',p)
            self.assertEqual(r.returncode,0,r.stderr)

    def policy(self, code, task='SERVER-SPLIT-1', title='fix (SERVER-SPLIT-1)', author='worker', global_yes=True, revoked=False):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d); (p/'state').mkdir(); (p/'task.md').write_text('TASK_CODE: '+task+'\n')
            (p/'state/no-light-gate-codes').write_text('SERVER-SPLIT\n')
            # G038/G024: only the exact adopted global question, chained, grants light mode.
            seed = owner_chain_fixture.OwnerChain(); seed.setUp()
            adopted = next(row['block'] for row in json.loads(
                (ROOT/'sup/tests/fixtures/owner-chain-seed.json').read_text())['blocks']
                if ' OWNER chat LIGHT-GATE Question:' in row['block'])
            question = adopted.split('Question: «',1)[1].split('» Answer verbatim:',1)[0]
            extra = '' if global_yes else f'- 2026-11-12T05:00:00Z OWNER chat LIGHT-GATE Question: «{question}» Answer verbatim: «لا»\n'
            if revoked:
                extra += f'- 2026-11-12T06:19:22Z OWNER chat LIGHT-GATE Question: «{question}» Answer verbatim: «لا»\n'
            authority = owner_fixture(p, extra)
            if author == 'app/dependabot':
                # Retain the independently pinned historical waiver at its original coordinate.
                lines = (p/'ledger').read_text().splitlines()
                lines[2241] = (ROOT/'sup/tests/fixtures/enforce5/claude-ledger.md').read_text().splitlines()[2241]
                ledger = '\n'.join(lines)+'\n'
                (p/'ledger').write_text(ledger)
                (p/'chain.tsv').write_text(owner_chain_fixture.CHAIN.encode(owner_chain_fixture.CHAIN.inventory(ledger, seed.plan)))
            (p/'state/github-ci-only-7').touch(); (p/f'state/github-ci-only-task-{task}').touch()
            env = dict(TITLE=title, AUTHOR=author, BALOOT_OWNER_LEDGER=str(p/'ledger'), **authority)
            r = shell(source_gate()+f'\nD={ROOT}; S={p}/state; W={p}; gh() {{ printf "%s\\t%s\\n" "$AUTHOR" "$TITLE"; }}; '+code, p, env)
            return r

    def test_f086_stale_pr_and_task_markers_cannot_override_exclusions_or_revocation(self):
        for code in ('gate_light_authorized 7', 'gate_light_authorized ""'):
            self.assertNotEqual(self.policy(code).returncode, 0)
            self.assertNotEqual(self.policy(code, task='SAFE', title='fix (SAFE)', global_yes=False).returncode, 0)
            self.assertNotEqual(self.policy(code, task='SAFE', title='fix (SAFE)', revoked=True).returncode, 0)
        self.assertEqual(self.policy('gate_light_authorized 7', task='SAFE', title='fix (SAFE)').returncode, 0)
        self.assertEqual(self.policy('gate_light_authorized ""', task='SAFE', title='fix (SAFE)').returncode, 0)
        # G038/G024: Dependabot also needs current verified owner authority.
        self.assertEqual(self.policy('gate_light_authorized 7', task='SAFE', title='deps', author='app/dependabot').returncode, 0)
        self.assertNotEqual(self.policy('gate_light_authorized 7', task='SAFE', title='deps', author='app/dependabot', global_yes=False).returncode, 0)

    def test_f087_light_checks_keep_protection_metadata_and_all_whitespace_guards(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            r=shell(source_gate()+'''\nD=fixture; W=.;
python3() { echo "$*" >> calls; [[ "$*" != *removed-tests.py* ]]; }
/usr/bin/true  # no absolute Python command is launched by this fixture
git() { echo "$*" >> calls; return 0; }
gate_fast_checks base log
''',p)
            self.assertNotEqual(r.returncode, 0)
            calls=(p/'calls').read_text()
            for s in ('removed-tests.py', 'removed-refs.py', 'pr-size.py', 'commit-trailers', 'diff --check base HEAD', 'diff --check', 'diff --cached --check'):
                self.assertIn(s,calls)
            # Production light branch must invoke the shared fast guards before any pin.
            body=source_gate().split('local_gate() { # owner',1)[1]
            self.assertLess(body.index('gate_fast_checks'), body.index('gate_pinned_tests'))

    def test_f087_dependabot_keeps_the_recorded_owner_identity_waiver(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            r=shell(source_gate()+'''\nD=fixture; W=.; GATE_LIGHT_AUTHOR=app/dependabot
python3() { echo "$*" >> calls; [[ "$*" != *'/gate.py commit-trailers'* ]]; }
git() { return 0; }
gate_fast_checks base log
''',p)
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertNotIn('/gate.py commit-trailers',(p/'calls').read_text())
            self.assertIn('owner Dependabot identity waiver',(p/'log').read_text())

    def test_f089_api_specs_run_inside_api_with_worker_bound(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); (p/'apps/api').mkdir(parents=True)
            (p/'npm').write_text('#!/bin/bash\nprintf \'%s\\n\' \"$PWD\" \"$*\"\n'); (p/'npm').chmod(0o755)
            r=shell(source_gate()+'\ngate_api_specs src/x.ci.spec.ts',p,dict(PATH=str(p)+':'+os.environ['PATH']))
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertEqual(r.stdout.splitlines()[0],str(p/'apps/api'))
            self.assertIn('--maxWorkers',r.stdout)

if __name__ == '__main__': unittest.main()
