"""Select workflow regression checks from repository contracts and localci's inventory."""

from __future__ import annotations

import ast
import json
import shlex
import subprocess
import sys
from pathlib import Path

from gate_test_inputs import discover_node_test_files
from workflow_composites import affected_workflows


WORKFLOW_DIR = Path('.github/workflows')
LOCALCI_DIR = Path(__file__).resolve().parents[1] / 'localci'


def localci_workflows() -> set[str]:
    """Read the same LANE_SPECS used by lanes.py; never execute the inventory."""
    source = LOCALCI_DIR / 'lane_workflow.py'
    tree = ast.parse(source.read_text(encoding='utf-8'), filename=str(source))
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        if any(isinstance(target, ast.Name) and target.id == 'LANE_SPECS' for target in targets):
            specs = ast.literal_eval(node.value)
            if not isinstance(specs, (tuple, list)) or not specs:
                raise ValueError('localci LANE_SPECS is empty or unsupported')
            workflows = set()
            for spec in specs:
                if not isinstance(spec, (tuple, list)) or len(spec) != 3 or not all(isinstance(item, str) for item in spec):
                    raise ValueError('localci LANE_SPECS contains an unsupported entry')
                filename = Path(spec[0])
                if filename.name != spec[0] or filename.suffix not in {'.yml', '.yaml'}:
                    raise ValueError('localci LANE_SPECS contains an invalid workflow filename')
                workflows.add((WORKFLOW_DIR / filename).as_posix())
            return workflows
    raise ValueError('localci LANE_SPECS inventory was not found')


def workflow_test_inputs(repo: Path, changed: list[str]) -> tuple[set[Path], list[dict]]:
    workflows, dependencies = affected_workflows(repo, changed)
    if not workflows:
        return set(), []
    cli = repo / 'scripts/verify-draft-pr-workflows.mjs'
    if not cli.is_file() or not cli.resolve().is_relative_to(repo):
        raise ValueError('required workflow draft-gate CLI is missing or outside the repository')
    entries = {entry.relative_to(repo).as_posix() for entry in discover_node_test_files(repo, include_indirect=True)}
    result = subprocess.run(
        ['node', str(Path(__file__).with_name('gate_workflow_refs.cjs')), str(repo)],
        input=json.dumps({'workflows': workflows, 'entries': sorted(entries), 'dependencies': dependencies}),
        cwd=repo, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, timeout=60,
    )
    if result.returncode:
        raise ValueError(f'workflow coverage discovery exited {result.returncode}: {result.stderr.strip()}')
    coverage = json.loads(result.stdout)
    selected = set()
    for workflow in workflows:
        tests = coverage.get(workflow) if isinstance(coverage, dict) else None
        if not isinstance(tests, list) or not tests or any(not isinstance(test, str) or test not in entries for test in tests):
            raise ValueError(f'no proven workflow test coverage for {workflow}')
        selected.update(repo / test for test in tests)

    def command(label, argv, cwd, env=None):
        return dict(label=label, display=shlex.join(argv), argv=argv, cwd=cwd, env=env or {})

    checks = [command('affected workflow draft gates', ['node', cli.relative_to(repo).as_posix()], repo)]
    if set(workflows) & localci_workflows():
        if not (LOCALCI_DIR / 'test_lanes.py').is_file():
            raise ValueError('required localci workflow coverage tests are missing')
        checks.append(command(
            'affected localci workflow tests',
            [sys.executable, '-m', 'unittest', 'discover', '-s', str(LOCALCI_DIR), '-p', 'test_lanes.py'],
            LOCALCI_DIR, {'LOCALCI_TEST_WORKTREE': str(repo), 'PYTHONDONTWRITEBYTECODE': '1'},
        ))
    return selected, checks
