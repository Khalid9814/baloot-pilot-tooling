"""Exercise the production shell comparators with complete runner outputs."""
import copy
import json
import os
import re
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


def source():
    return (ROOT/'gate.sh').read_text().replace('. /home/khalid/work/baloot-autopilot3/gate-summary.sh', '. '+str(ROOT/'gate-summary.sh'))


def shell(root, code):
    return subprocess.run(['bash', '-c', source()+'\n'+code], cwd=root, capture_output=True, text=True, timeout=15)


class Comparisons(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def tap(self, path, failures, duplicate=False):
        tests = "const {describe,it}=require('node:test'); const a=require('node:assert/strict'); describe('outer',()=>{"
        tests += ''.join("it('"+('same' if duplicate else name)+"',()=>a.equal(1,"+('2' if name in failures else '1')+"));" for name in ['A', 'B'])+'});'
        p = subprocess.run(['node', '--test-reporter=tap', '-e', tests], text=True, capture_output=True)
        self.assertEqual(p.returncode, 1)
        (self.root/path).write_text(p.stdout)

    def test_g096_partial_base_repair_accepts_remaining_identical_failure(self):
        self.tap('base', ['A', 'B'])
        self.tap('head', ['B'])
        p = shell(self.root, 'gate_tap_same_failures head base')
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_g096_multiset_and_diagnostics_and_nested_identity_stay_strict(self):
        self.tap('base', ['B'], duplicate=True)
        self.tap('head', ['A', 'B'], duplicate=True)
        self.assertNotEqual(shell(self.root, 'gate_tap_same_failures head base').returncode, 0)
        self.tap('base', ['B'])
        self.tap('head', ['B'])
        original = (self.root/'head').read_text()
        for mutate in [lambda t: t.replace('expected: 2', 'expected: 3'),
                       lambda t: t.replace('outer', 'another suite'),
                       lambda t: re.sub(r'# fail \d+', '# fail 99', t),
                       lambda t: t+'\nError: loader failed\n', lambda t: t[:t.index('1..1\n# tests')]]:
            (self.root/'head').write_text(mutate(original))
            self.assertNotEqual(shell(self.root, 'gate_tap_same_failures head base').returncode, 0)

    def vitest(self, failures, root, duplicate=False):
        assertions = [dict(fullName='outer '+('same' if duplicate else name), status='failed' if name in failures else 'passed',
                           failureMessages=['AssertionError: expected 1 to be 2\n at '+root+'/apps/api/src/pin.ci.spec.ts:5:7'] if name in failures else []) for name in ['A', 'B']]
        return dict(success=False, numTotalTests=2, numPassedTests=2-len(failures), numFailedTests=len(failures),
                    numPendingTests=0, numTodoTests=0, numTotalTestSuites=2, numFailedTestSuites=2,
                    numPassedTestSuites=0, numPendingTestSuites=0,
                    numRuntimeErrorTestSuites=0,
                    testResults=[dict(name=root+'/apps/api/src/pin.ci.spec.ts', status='failed', message='', assertionResults=assertions)])

    def compare_json(self, head, base):
        (self.root/'head.json').write_text(json.dumps(head))
        (self.root/'base.json').write_text(json.dumps(base))
        return shell(self.root, 'gate_vitest_same_failures head.json base.json /head /base src/pin.ci.spec.ts')

    def test_g097_structured_api_comparison_retains_failures_and_rejects_loader_errors(self):
        head, base = self.vitest(['B'], '/head'), self.vitest(['A', 'B'], '/base')
        p = self.compare_json(head, base)
        self.assertEqual(p.returncode, 0, p.stderr)
        for mutate in [lambda v: v.update(numFailedTests=8),
                       lambda v: v.update(numRuntimeErrorTestSuites=1),
                       lambda v: v.update(unhandledErrors=['loader error']),
                       lambda v: v['testResults'][0].update(message='new beforeAll/loader error'),
                       lambda v: v['testResults'][0].update(assertionResults=[]),
                       lambda v: v['testResults'][0]['assertionResults'][1].update(failureMessages=['new assertion']),
                       lambda v: v['testResults'][0].update(name='/head/apps/api/src/other.ci.spec.ts')]:
            changed = copy.deepcopy(head)
            mutate(changed)
            self.assertNotEqual(self.compare_json(changed, base).returncode, 0)
        self.assertNotEqual(self.compare_json(self.vitest(['A', 'B'], '/head', True), self.vitest(['B'], '/base', True)).returncode, 0)

    def test_g097_api_baseline_has_independent_installs_and_propagates_failure(self):
        (self.root/'apps/api').mkdir(parents=True)
        (self.root/'apps/api/package.json').write_text('{}')
        tools = self.root/'tools'
        tools.mkdir()
        (tools/'nm-cache.sh').write_text('mkdir -p "$1/node_modules"; touch "$1/node_modules/installed"\n')
        out = self.root/'report.json'
        p = shell(self.root, f'''D={tools}; W={self.root}
gate_api_specs() {{
  test -f node_modules/installed && test -f apps/api/node_modules/installed || return 88
  test ! -L node_modules && test ! -L apps/api/node_modules || return 89
  printf '{{"runner":"executed"}}' > "{out}"
  return 1
}}
gate_api_baseline_record "{out}" src/pin.ci.spec.ts
''')
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(json.loads(out.read_text()), dict(runner='executed'))

    def test_g097_exit_zero_without_a_complete_report_cannot_bypass_the_lane(self):
        p = shell(self.root, f'''W={self.root}
gate_api_specs() {{ return 0; }}
gate_api_pinned base src/pin.ci.spec.ts
''')
        self.assertNotEqual(p.returncode, 0)

    def test_g097_unhandled_errors_are_not_hidden_by_identical_json_assertions(self):
        report = self.vitest(['B'], str(self.root))
        (self.root/'fixture.json').write_text(json.dumps(report))
        p = shell(self.root, f'''W={self.root}
gate_api_specs() {{ cp "$W/fixture.json" "$W/pin-api-head.json"; echo 'Unhandled Rejection: new runtime defect'; return 1; }}
gate_base_run() {{ cp "$W/fixture.json" "$W/pin-api-base.json"; echo "$PWD" > "$W/pin-api-base.json.root"; return 1; }}
gate_api_pinned base src/pin.ci.spec.ts
''')
        self.assertNotEqual(p.returncode, 0)


if __name__ == '__main__': unittest.main()
