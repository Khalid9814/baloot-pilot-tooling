"""Composite bridge contracts; all candidate writes stay in disposable fixtures."""

import contextlib
import io
import inspect
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from common import PackageManifest, governance_steps, parse_workflow_steps
from gate import run_spec, workflow_specs, workflow_test_coverage


WORKTREE = Path(os.environ.get('COMPOSITE_TEST_WORKTREE', '/home/khalid/work/wt-localci-build'))
WORKFLOW = '.github/workflows/fixture.yml'
ACTION = '.github/actions/preflight/action.yml'


def fixture_repository(root):
    """Transport double only: reuse the real finite YAML parser, never execute runs.

    The production resolver is supplied by WF-SPLIT-P0. This fixture exercises its
    documented CLI wire contract independently of the machine's bridge.
    """
    def write(name, content):
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding='utf-8')
        return target

    parser = (WORKTREE / 'scripts/verify-status-ledger.mjs').as_uri()
    write('scripts/ci/workflow-composite-steps.mjs', f"import {{ parseCanonicalWorkflowYaml as parse }} from {json.dumps(parser)};\n" + r'''
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
const file = process.argv[3], ref = process.argv[5], dependencies = new Set(), provenance = {};
const read = (p) => ref ? execFileSync('git', ['show', `${ref}:${p}`], {encoding:'utf8',stdio:['ignore','pipe','pipe']}) : fs.readFileSync(p, 'utf8');
const exists = (p) => { try { read(p); return true; } catch { return false; } };
function expand(steps, source, chain = []) {
  if (!Array.isArray(steps) || !steps.length) throw Error('ERR_LOCAL_ACTION_STEPS');
  return steps.flatMap((step) => {
    if (!step.uses || (!step.uses.startsWith('.') && !step.uses.includes('${{'))) return [{step, provenance:{source, chain}}];
    const directory = path.posix.normalize(step.uses);
    if (!step.uses.startsWith('./') || directory.startsWith('..') || step.uses.includes('${{')) throw Error('ERR_LOCAL_ACTION_ESCAPE');
    const options = ['action.yml','action.yaml'].map((name) => `${directory}/${name}`).filter(exists);
    if (options.length !== 1) throw Error('ERR_LOCAL_ACTION_METADATA');
    const target = options[0];
    if (!ref && !fs.realpathSync(target).startsWith(fs.realpathSync('.') + path.sep)) throw Error('ERR_LOCAL_ACTION_ESCAPE');
    if (chain.includes(target)) throw Error('ERR_LOCAL_ACTION_CYCLE');
    dependencies.add(target);
    const action = parse(read(target));
    if (action.runs?.using !== 'composite') throw Error('ERR_LOCAL_ACTION_UNSUPPORTED');
    if (Object.keys(step).some((key) => !['name','uses'].includes(key))) throw Error('ERR_LOCAL_ACTION_WRAPPER');
    return expand(action.runs.steps, target, [...chain,target]);
  });
}
try {
  const workflow = parse(read(file)), jobs = {};
  for (const [job, value] of Object.entries(workflow.jobs)) {
    const leaves = expand(value.steps, file);
    value.steps = leaves.map((leaf) => leaf.step);
    provenance[job] = leaves.map((leaf) => leaf.provenance);
    jobs[job] = {leaves};
  }
  process.stdout.write(JSON.stringify({workflow, expanded:workflow, jobs, dependencies:[...dependencies]}));
} catch (error) { console.error(error.message); process.exit(1); }
''')
    resolver = WORKTREE / 'scripts/ci/workflow-composite-steps.mjs'
    if resolver.is_file():
        shutil.copyfile(resolver, root / 'scripts/ci/workflow-composite-steps.mjs')
        write('scripts/verify-status-ledger.mjs', f'export {{ parseCanonicalWorkflowYaml }} from {json.dumps(parser)};\n')
    write('package.json', '{}')
    write('apps/api/package.json', '{}')
    (root / 'node_modules').mkdir()
    (root / 'node_modules/typescript').symlink_to(WORKTREE / 'node_modules/typescript', target_is_directory=True)
    write(WORKFLOW, 'name: fixture\non: push\njobs:\n  governance-validators:\n    steps:\n'
          '      - name: Before\n        run: echo before\n'
          '      - name: Preflight\n        uses: ./.github/actions/preflight\n'
          '      - name: After\n        run: echo after\n')
    write(ACTION, 'name: preflight\nruns:\n  using: composite\n  steps:\n'
          '    - name: Moved test\n      shell: bash\n      working-directory: apps/api\n'
          '      env:\n        FIXTURE: preserved\n      if: always()\n'
          '      run: node --test ../../scripts/moved.test.mjs\n')
    write('scripts/moved.test.mjs', "import test from 'node:test';\ntest('moved red', () => { throw Error('ERR_MOVED_RED'); });\n")
    write('scripts/verify-draft-pr-workflows.mjs', "export const directory = '.github/workflows';\n")
    write('scripts/workflow.test.mjs', "import test from 'node:test';\nconst workflow = '.github/workflows/fixture.yml';\n")
    return write


class CompositeBridgeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.write = fixture_repository(self.repo)

    def steps(self):
        source = (self.repo / WORKFLOW).read_text()
        # Exercise the old reader's behavior too, rather than failing on its old signature.
        if 'repo' not in inspect.signature(parse_workflow_steps).parameters:
            return parse_workflow_steps(source)
        return parse_workflow_steps(source, self.repo, WORKFLOW)

    def test_resolved_order_names_commands_and_provenance(self):
        steps = self.steps()
        self.assertEqual([step.name for step in steps], ['Before', 'Moved test', 'After'])
        self.assertEqual(steps[1].command, 'node --test ../../scripts/moved.test.mjs')
        self.assertEqual(steps[1].provenance.get('path', steps[1].provenance.get('source')), ACTION)

    def test_source_only_local_uses_is_unavailable_including_unnamed_and_quoted(self):
        for uses in ['./action', "'./action'", '"./action"', '${{ inputs.action }}', '../escape',
                     '>\n          ./action', '*local', '!unsupported']:
            with self.subTest(uses=uses):
                text = f'jobs:\n  job:\n    steps:\n      - uses: {uses}\n'
                steps = parse_workflow_steps(text)
                self.assertTrue(any(step.command.startswith('__UNAVAILABLE__:') for step in steps), steps)

    def test_invalid_graphs_are_unavailable_and_never_empty(self):
        original = (self.repo / ACTION).read_text()
        cases = [None, original.replace('composite', 'node24'), 'runs:\n  using: composite\n  steps: []\n',
                 original.replace('      run: node --test ../../scripts/moved.test.mjs',
                                  '      uses: ./.github/actions/preflight'),
                 original.replace('      run: node --test ../../scripts/moved.test.mjs', '      uses: ./../escape')]
        for content in cases:
            with self.subTest(content=content):
                if content is None:
                    (self.repo / ACTION).unlink()
                else:
                    self.write(ACTION, content)
                self.assertTrue(any(step.command.startswith('__UNAVAILABLE__:') for step in self.steps()))

    def test_missing_resolver_and_invalid_json_are_unavailable(self):
        resolver = self.repo / 'scripts/ci/workflow-composite-steps.mjs'
        for content in [None, 'console.log("not-json");', 'console.log("{}");',
                        'console.log(JSON.stringify({workflow:{jobs:{}},dependencies:[]}));']:
            with self.subTest(content=content):
                if content is None:
                    resolver.unlink()
                else:
                    resolver.write_text(content)
                self.assertTrue(any(step.command.startswith('__UNAVAILABLE__:') for step in self.steps()))

    def test_symlink_escaping_action_is_unavailable_without_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            outside = Path(directory) / 'action.yml'
            outside.write_text((self.repo / ACTION).read_text())
            (self.repo / ACTION).unlink()
            (self.repo / ACTION).symlink_to(outside)
            self.assertTrue(any(s.command.startswith('__UNAVAILABLE__:') for s in self.steps()))

    def test_unresolved_leaf_or_bad_dependency_cannot_forge_an_empty_pass(self):
        resolver = self.repo / 'scripts/ci/workflow-composite-steps.mjs'
        for leaf, dependencies, origins in [({'uses': './unresolved'}, [], [{}]),
                                            ({'run': ''}, [], [{}]), ({'run': 'true'}, ['../action.yml'], [{}]),
                                            ({'run': 'true'}, [ACTION], []), ({'run': 'true'}, [ACTION], [None])]:
            with self.subTest(leaf=leaf, dependencies=dependencies, origins=origins):
                data = {'expanded': {'jobs': {'job': {'steps': [leaf]}}}, 'dependencies': dependencies,
                        'jobs': {'job': {'leaves': [{'step': leaf, 'provenance': origin} for origin in origins]}}}
                resolver.write_text(f'console.log({json.dumps(json.dumps(data))});')
                self.assertTrue(any(s.command.startswith('__UNAVAILABLE__:') for s in self.steps()))

    def test_governance_expanded_count_and_existing_filtering(self):
        text = (self.repo / WORKFLOW).read_text().replace('echo before', 'npm ci')
        self.write('.github/workflows/baloot-governance-ci.yml', text)
        _, steps = governance_steps(self.repo)
        self.assertEqual([step.name for step in steps], ['Moved test', 'After'])
        self.assertFalse(any('__UNAVAILABLE__' in step.command for step in steps))

    def test_inline_governance_preserves_legacy_parser_and_filters(self):
        self.write('scripts/ci/workflow-composite-steps.mjs', 'process.exit(23);')
        self.write('.github/workflows/baloot-governance-ci.yml',
                   'jobs:\n  governance-validators:\n    steps:\n'
                   '      - name: Install\n        run: npm ci\n'
                   '      - name: Check\n        run: echo check\n')
        _, steps = governance_steps(self.repo)
        self.assertEqual([(s.name, s.command) for s in steps], [('Check', 'echo check')])

    def test_non_neutral_wrapper_cannot_become_an_unconditional_run(self):
        self.write(WORKFLOW, (self.repo / WORKFLOW).read_text().replace(
            '        uses: ./.github/actions/preflight',
            '        uses: ./.github/actions/preflight\n        if: false'))
        self.assertTrue(any(s.command.startswith('__UNAVAILABLE__:') for s in self.steps()))

    def test_expanded_workflow_test_coverage_reaches_moved_test(self):
        # A root-relative command fits the gate's existing command-to-test mapper.
        self.write(ACTION, (self.repo / ACTION).read_text().replace('../../scripts/', 'scripts/'))
        manifest = PackageManifest(self.repo / 'package.json', {})
        covered = workflow_test_coverage(self.repo, [manifest], self.steps())
        self.assertIn(self.repo / 'scripts/moved.test.mjs', covered)

    def test_deliberately_red_moved_command_retains_real_failure(self):
        self.write(ACTION, (self.repo / ACTION).read_text().replace('../../scripts/', 'scripts/'))
        moved = next((step for step in self.steps() if step.name == 'Moved test'), None)
        self.assertIsNotNone(moved, 'the executable moved leaf must reach the gate')
        spec = workflow_specs(self.repo, self.repo / WORKFLOW, [moved], '', '', Path('/unused/heavy.sh'))[0]
        with contextlib.redirect_stdout(io.StringIO()):
            result = run_spec(spec, self.repo)
        self.assertEqual(result.exit_code, 1)
        self.assertIn('ERR_MOVED_RED', result.output)

    def test_inline_p0_matches_expanded_28_run_leaves(self):
        workflow = '.github/workflows/p0-gameplay-recovery-real-postgres-e2e-ci.yml'
        source = (WORKTREE / workflow).read_text()
        marker = '      - name: Assert the enforced denominator and target match the registry declaration\n'
        if marker not in source:
            output = subprocess.check_output(['node', 'scripts/ci/workflow-composite-steps.mjs', '--json', workflow], cwd=WORKTREE)
            data = json.loads(output)
            self.write(WORKFLOW, source)
            for dependency in data['dependencies']:
                self.write(dependency, (WORKTREE / dependency).read_text())
            before = [(s.get('name', 'unnamed step'), s['run'].strip())
                      for s in data['expanded']['jobs']['p0-real-postgres-e2e']['steps'] if 'run' in s]
            after = [(s.name, s.command) for s in self.steps() if s.job == 'p0-real-postgres-e2e']
            self.assertEqual(len(before), 28)
            self.assertEqual(before, after)
            return
        first = source.index(marker)
        end = source.index('      - name: Generate Prisma client\n', first)
        moved = source[first:end]
        action = 'name: preflight\nruns:\n  using: composite\n  steps:\n' + '\n'.join(line[2:] if line.startswith('  ') else line for line in moved.split('\n'))
        self.write(ACTION, action)
        self.write(WORKFLOW, source[:first] + '      - name: Preflight\n        uses: ./.github/actions/preflight\n\n' + source[end:])
        before = [step for step in parse_workflow_steps(source) if step.job == 'p0-real-postgres-e2e']
        after = [step for step in self.steps() if step.job == 'p0-real-postgres-e2e']
        self.assertEqual(len(before), 28)
        self.assertEqual([(s.name, s.command) for s in before], [(s.name, s.command) for s in after])


if __name__ == '__main__':
    unittest.main()
