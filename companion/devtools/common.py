"""Shared, dependency-free repository discovery helpers for local tooling."""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from workflow_composites import has_local_uses, resolve_workflow, workflow_leaves


@dataclass(frozen=True)
class PackageManifest:
    path: Path
    scripts: dict[str, str]


@dataclass(frozen=True)
class WorkflowStep:
    job: str
    name: str
    command: str
    provenance: dict[str, Any] | None = None


def git_output(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )


def repository_root(path: Path) -> Path:
    result = git_output(path, "rev-parse", "--show-toplevel")
    if result.returncode:
        raise ValueError(result.stderr.strip() or f"not a Git worktree: {path}")
    return Path(result.stdout.strip()).resolve()


def package_manifests(repo: Path) -> list[PackageManifest]:
    paths = [repo / "package.json", repo / "apps" / "api" / "package.json"]
    paths.extend(sorted((repo / "packages").glob("*/package.json")))
    manifests: list[PackageManifest] = []
    for path in paths:
        if not path.is_file():
            continue
        data: Any = json.loads(path.read_text(encoding="utf-8"))
        scripts = data.get("scripts", {})
        if not isinstance(scripts, dict):
            raise ValueError(f"scripts is not an object in {path}")
        manifests.append(
            PackageManifest(
                path=path,
                scripts={str(key): str(value) for key, value in scripts.items()},
            )
        )
    return manifests


def parse_workflow_steps(text: str, repo: Path | None = None,
                         path: str | Path | None = None) -> list[WorkflowStep]:
    """Read resolved runs through the repository bridge when it is available.

    The legacy source-only fallback handles the existing inline subset:
    job headers, named steps, inline commands, and literal/folded run blocks.
    """
    if has_local_uses(text):
        try:
            if repo is None or path is None:
                raise ValueError('UNAVAILABLE local workflow action requires repository and workflow path')
            data = resolve_workflow(repo, path)
            if has_local_uses(text) and not data['dependencies']:
                raise ValueError('UNAVAILABLE local workflow action has no resolved dependencies')
            return [WorkflowStep(job, step.get('name', 'unnamed step'), step['run'].strip(), origin)
                    for job, step, origin in workflow_leaves(data) if 'run' in step]
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            return [WorkflowStep('governance-validators', 'UNAVAILABLE workflow', f'__UNAVAILABLE__: {exc}')]
    lines = text.splitlines()
    steps: list[WorkflowStep] = []
    in_jobs = False
    job: str | None = None
    index = 0
    while index < len(lines):
        line = lines[index]
        if line == "jobs:":
            in_jobs = True
            index += 1
            continue
        if not in_jobs:
            index += 1
            continue

        job_match = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
        if job_match:
            job = job_match.group(1)
            index += 1
            continue

        step_match = re.match(r"^      - name:\s*(.*?)\s*$", line)
        if not step_match or job is None:
            index += 1
            continue
        step_name = step_match.group(1)
        cursor = index + 1
        while cursor < len(lines):
            candidate = lines[cursor]
            if re.match(r"^      - name:", candidate) or re.match(
                r"^  [A-Za-z0-9_-]+:\s*$", candidate
            ):
                break
            run_match = re.match(r"^        run:\s*(.*?)\s*$", candidate)
            if not run_match:
                cursor += 1
                continue
            style = run_match.group(1)
            cursor += 1
            if style in {"|", "|-", "|+", ">", ">-", ">+"}:
                body: list[str] = []
                while cursor < len(lines):
                    body_line = lines[cursor]
                    if body_line and len(body_line) - len(body_line.lstrip(" ")) < 10:
                        break
                    body.append(body_line)
                    cursor += 1
                while body and not body[-1].strip():
                    body.pop()
                deindented = [line[10:] if line.startswith("          ") else line for line in body]
                if style.startswith(">"):
                    command = " ".join(part.strip() for part in deindented if part.strip())
                else:
                    command = "\n".join(deindented)
            else:
                command = style
            if command.strip():
                steps.append(WorkflowStep(job=job, name=step_name, command=command.strip()))
            break
        index = cursor if cursor > index else index + 1
    return steps


def governance_steps(repo: Path) -> tuple[Path, list[WorkflowStep]]:
    workflow = repo / ".github" / "workflows" / "baloot-governance-ci.yml"
    if not workflow.is_file():
        return workflow, []
    try:
        content = workflow.read_text(encoding="utf-8")
    except OSError as exc:
        return workflow, [
            WorkflowStep(
                job="governance-validators",
                name="UNAVAILABLE workflow",
                command=f"__UNAVAILABLE__: cannot read governance workflow: {exc}",
            )
        ]
    parsed = parse_workflow_steps(content, repo, workflow.relative_to(repo))
    selected_jobs = {"governance-validators", "game-protocol-contract-index"}
    parsed_selected = [step for step in parsed if step.job in selected_jobs]
    try:
        expected_run_count = workflow_run_count(content, selected_jobs, repo, workflow.relative_to(repo))
    except (OSError, ValueError, subprocess.SubprocessError):
        expected_run_count = -1
    if len(parsed_selected) != expected_run_count:
        parsed_selected.append(
            WorkflowStep(
                job="governance-validators",
                name="UNPARSED workflow run step",
                command="__UNAVAILABLE__: workflow parser did not account for every selected run step",
            )
        )
    selected = [
        step
        for step in parsed_selected
        if step.command.strip() not in {"npm ci", "git fetch --no-tags --prune origin +refs/heads/main:refs/remotes/origin/main"}
    ]
    return workflow, selected


def workflow_run_count(text: str, selected_jobs: set[str], repo: Path | None = None,
                       path: str | Path | None = None) -> int:
    """Count selected-job run keys so parser drift becomes an explicit failure."""
    if has_local_uses(text):
        if repo is None or path is None:
            raise ValueError('UNAVAILABLE expanded workflow count requires repository and path')
        return sum(job in selected_jobs and 'run' in step
                   for job, step, _ in workflow_leaves(resolve_workflow(repo, path)))
    in_jobs = False
    job: str | None = None
    count = 0
    for line in text.splitlines():
        if line == "jobs:":
            in_jobs = True
            continue
        if not in_jobs:
            continue
        job_match = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
        if job_match:
            job = job_match.group(1)
            continue
        if job in selected_jobs and (
            re.match(r"^        run:", line) or re.match(r"^      - run:", line)
        ):
            count += 1
    return count


def verifier_files(repo: Path) -> list[Path]:
    scripts = repo / "scripts"
    return sorted(scripts.glob("verify-*.mjs")) if scripts.is_dir() else []
