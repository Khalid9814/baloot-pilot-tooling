"""JSON transport for the repository's workflow resolver; no YAML parsing here.

The CLI is `node scripts/ci/workflow-composite-steps.mjs --json PATH
[--git-ref REF]`. Its `expanded`, `jobs[*].leaves` and `dependencies` fields
come from one snapshot. The bridge exposes expanded steps plus provenance.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path


RESOLVER = 'scripts/ci/workflow-composite-steps.mjs'
WORKFLOWS = Path('.github/workflows')


def has_local_uses(text: str) -> bool:
    """Conservative refusal trigger for legacy source-only readers, not a parser."""
    return bool(re.search(r'''\buses:\s*(?:['"]?(?:\.|/|\\|\$\{\{)|[>|*&!])''', text))


def _relative(value: str) -> str:
    path = Path(value)
    if not value or path.is_absolute() or '..' in path.parts or '\\' in value:
        raise ValueError(f'UNAVAILABLE workflow path: {value!r}')
    return path.as_posix()


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(['git', '-C', str(repo), *args], text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, timeout=30)
    if result.returncode:
        raise ValueError(f'UNAVAILABLE workflow snapshot: git {args[0]}: {result.stderr.strip()}')
    return result.stdout


def resolve_workflow(repo: Path, workflow: str | Path, git_ref: str | None = None) -> dict:
    """Resolve and validate the wire envelope; resolver owns YAML/action policy."""
    repo = repo.resolve()
    name = _relative(str(workflow))
    resolver = repo / RESOLVER
    if not resolver.is_file() or not resolver.resolve().is_relative_to(repo):
        raise ValueError('UNAVAILABLE workflow composite resolver is missing or outside the repository')
    if git_ref is None and not (repo / name).resolve().is_relative_to(repo):
        raise ValueError(f'UNAVAILABLE workflow outside repository: {name}')
    argv = ['node', str(resolver), '--json', name]
    if git_ref is not None:
        argv.extend(['--git-ref', git_ref])
    result = subprocess.run(argv, cwd=repo, text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, check=False, timeout=60)
    if result.returncode:
        raise ValueError(f'UNAVAILABLE workflow {name}: resolver exited {result.returncode}: {result.stderr.strip()}')
    data = json.loads(result.stdout)
    if not isinstance(data, dict) or not isinstance(data.get('expanded'), dict) or not isinstance(data.get('jobs'), dict):
        raise ValueError(f'UNAVAILABLE workflow {name}: invalid resolver envelope')
    expanded_jobs = data['expanded'].get('jobs')
    if not isinstance(expanded_jobs, dict) or set(expanded_jobs) != set(data['jobs']):
        raise ValueError(f'UNAVAILABLE workflow {name}: incomplete resolved jobs')
    provenance = {}
    for job, resolved in data['jobs'].items():
        leaves = resolved.get('leaves') if isinstance(resolved, dict) else None
        expanded = expanded_jobs[job]
        if not isinstance(leaves, list) or any(not isinstance(leaf, dict) for leaf in leaves):
            raise ValueError(f'UNAVAILABLE workflow {name}: invalid resolved leaves')
        if not isinstance(expanded, dict) or expanded.get('steps') != [leaf.get('step') for leaf in leaves]:
            raise ValueError(f'UNAVAILABLE workflow {name}: inconsistent expanded leaves')
        provenance[job] = [leaf.get('provenance') for leaf in leaves]
    data = {'workflow': data['expanded'], 'dependencies': data.get('dependencies'), 'provenance': provenance}
    jobs, dependencies = data['workflow'].get('jobs'), data.get('dependencies')
    if not isinstance(jobs, dict) or not jobs or not isinstance(dependencies, list):
        raise ValueError(f'UNAVAILABLE workflow {name}: missing jobs or dependencies')
    for dependency in dependencies:
        if not isinstance(dependency, str) or Path(_relative(dependency)).name not in {'action.yml', 'action.yaml'}:
            raise ValueError(f'UNAVAILABLE workflow {name}: invalid action dependency')
        if git_ref is None and (not (repo / dependency).is_file()
                                or not (repo / dependency).resolve().is_relative_to(repo)):
            raise ValueError(f'UNAVAILABLE workflow {name}: missing or escaping action dependency')
    data['dependencies'] = [_relative(dependency) for dependency in dependencies]
    provenance = data.get('provenance', {})
    if not isinstance(provenance, dict):
        raise ValueError(f'UNAVAILABLE workflow {name}: invalid provenance')
    for job, envelope in jobs.items():
        if not isinstance(envelope, dict) or not isinstance(envelope.get('steps'), list) or not envelope['steps']:
            raise ValueError(f'UNAVAILABLE workflow {name}: missing steps for {job}')
        origins = provenance.get(job)
        if dependencies and (not isinstance(origins, list) or len(origins) != len(envelope['steps'])):
            raise ValueError(f'UNAVAILABLE workflow {name}: incomplete leaf provenance for {job}')
        if origins is not None and (not isinstance(origins, list) or any(not isinstance(origin, dict) for origin in origins)):
            raise ValueError(f'UNAVAILABLE workflow {name}: invalid leaf provenance for {job}')
        for step in envelope['steps']:
            if not isinstance(step, dict) or ('run' in step) == ('uses' in step):
                raise ValueError(f'UNAVAILABLE workflow {name}: invalid executable leaf')
            value = step.get('run', step.get('uses'))
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f'UNAVAILABLE workflow {name}: empty executable leaf')
            if 'uses' in step and (value.startswith(('.', '/', '\\')) or '${{' in value):
                raise ValueError(f'UNAVAILABLE workflow {name}: unresolved local action {value}')
    return data


def workflow_leaves(data: dict):
    for job, envelope in data['workflow']['jobs'].items():
        origins = data.get('provenance', {}).get(job, [])
        for index, step in enumerate(envelope['steps']):
            origin = origins[index] if origins else None
            wrappers = origin.get('wrappers', []) if origin else []
            if not isinstance(wrappers, list) or any(not isinstance(wrapper, dict)
                    or not isinstance(wrapper.get('step'), dict)
                    or set(wrapper['step']) - {'name', 'uses'} for wrapper in wrappers):
                raise ValueError('UNAVAILABLE workflow composite wrapper has unsupported execution semantics')
            yield job, step, origin


def _snapshot_workflows(repo: Path, ref: str | None) -> dict[str, str]:
    if ref is None:
        paths = sorted((repo / WORKFLOWS).glob('*'))
        return {path.relative_to(repo).as_posix(): path.read_text(encoding='utf-8')
                for path in paths if path.suffix in {'.yml', '.yaml'} and path.is_file()}
    names = _git(repo, 'ls-tree', '-r', '--name-only', ref, '--', str(WORKFLOWS)).splitlines()
    return {name: _git(repo, 'show', f'{ref}:{name}') for name in names
            if Path(name).parent == WORKFLOWS and Path(name).suffix in {'.yml', '.yaml'}}


def affected_workflows(repo: Path, changed: list[str]) -> tuple[list[str], dict[str, list[str]]]:
    """Union direct changes with reverse action closure in base, HEAD and disk."""
    direct = {name for name in changed if Path(name).parent == WORKFLOWS
              and Path(name).suffix in {'.yml', '.yaml'}}
    actions = {_relative(name) for name in changed if Path(name).name in {'action.yml', 'action.yaml'}}
    if not direct and not actions:
        return [], {}
    refs: list[str | None] = [None]
    if actions:
        head = _git(repo, 'rev-parse', '--verify', 'HEAD').strip()
        base = _git(repo, 'merge-base', 'origin/main', 'HEAD').strip()
        refs.extend(dict.fromkeys([head, base]))
    dependencies: dict[str, set[str]] = {}
    for ref in refs:
        for name, source in _snapshot_workflows(repo, ref).items():
            if (actions or name in direct) and has_local_uses(source):
                data = resolve_workflow(repo, name, ref)
                if not data['dependencies']:
                    raise ValueError(f'UNAVAILABLE workflow {name}: local action dependencies were not resolved')
                dependencies.setdefault(name, set()).update(data['dependencies'])
    for action in actions:
        callers = {name for name, targets in dependencies.items() if action in targets}
        if not callers:
            raise ValueError(f'UNAVAILABLE workflow callers for changed action: {action}')
        direct.update(callers)
        if not (repo / action).is_file():
            raise ValueError(f'UNAVAILABLE workflow action deleted: {action}; callers: {", ".join(sorted(callers))}')
    return sorted(direct), {name: sorted(targets) for name, targets in dependencies.items()}
