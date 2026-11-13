#!/usr/bin/env python3
"""Run workflow-defined heavy PostgreSQL lanes locally, one disposable DB at a time."""

from __future__ import annotations

import re
import subprocess
import json
import textwrap
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from lane_ports import _port_5432_evidence

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'devtools'))
from workflow_composites import has_local_uses, resolve_workflow, workflow_leaves


class LaneError(RuntimeError):
    pass


# These are the PostgreSQL, smoke, qualification and SEC-04 heavy jobs that
# replace draft-PR heavy CI. Aggregator and docs-only gate jobs are not test lanes.
LANE_SPECS: tuple[tuple[str, str, str], ...] = (
    ("api-idempotency-protocol-chaos-ci.yml", "api-chaos-worker", "api-idempotency-chaos"),
    ("otp-attempt-budget-real-postgres-ci.yml", "otp-attempt-budget-real-postgres", "otp-attempt-budget"),
    ("p0-gameplay-recovery-real-postgres-e2e-ci.yml", "p0-real-postgres-e2e", "p0-gameplay-recovery-e2e"),
    ("prisma-bot-runtime-recovery-real-postgres-ci.yml", "prisma-bot-runtime-recovery-real-postgres", "prisma-bot-runtime-recovery"),
    ("rec-01a-real-postgres-ci.yml", "rec-01a-real-postgres", "rec-01a"),
    ("s17a-waiting-room-release-postgres16-ci.yml", "s17a-waiting-room-release-postgres16", "s17a"),
    ("stab-001a-qualification-ci.yml", "stab-001a-qualification", "stab-001a-qualification"),
    ("stab-001a-real-postgres-ci.yml", "stab-001a-storage", "stab-001a-storage"),
    ("runtime-recovery-007g-multi-instance-smoke-ci.yml", "runtime-recovery-007g-smoke", "runtime-recovery-007g-smoke"),
    ("sec04-private-delivery-real-postgres-ci.yml", "sec04-private-delivery-real-postgres", "sec04-private-delivery-real-postgres"),
    ("sec04-private-delivery-r-lane-ci.yml", "sec04-private-delivery-r-lane", "sec04-r-lane"),
    ("sec04-private-delivery-h-lane-ci.yml", "sec04-private-delivery-h-lane", "sec04-h-lane"),
    ("sec04-private-delivery-s-lane-ci.yml", "sec04-private-delivery-s-lane", "sec04-s-lane"),
)

TEST_COMMAND = re.compile(
    r"\bvitest\b|\bnpm\s+(?:test|run\s+test(?::[\w.-]+)?)\b|\bnode\s+--test\b|--spec\s+\S+",
    re.IGNORECASE,
)
TEST_STEP_NAME = re.compile(r"\b(test|verify|assert|gate|qualification|smoke)\b", re.IGNORECASE)
FOLLOWUP_STEP_NAME = re.compile(r"\b(verify|assert|gate|report|result|summary|count)\b", re.IGNORECASE)
DATABASE_SETUP_STEP = re.compile(r"\b(create|initialize|apply|migrate|setup)\b.*\bdatabase\b|\bdatabase\b.*\b(create|initialize|apply|migrate|setup)\b", re.IGNORECASE)
FAIL_LINE = re.compile(r"^\s*(?:FAIL|❯|×|✘|✖|●|SEC04_RESULTS_FAIL:)\s*(.+?)\s*$")
EXPR = re.compile(r"\$\{\{\s*(.*?)\s*\}\}")


@dataclass
class Trigger:
    event: str
    paths: list[str] | None = None
    paths_ignore: list[str] | None = None
    branches: list[str] | None = None


@dataclass
class Step:
    name: str
    run: str = ""
    env: dict[str, str] = field(default_factory=dict)
    working_directory: str | None = None
    shell: str | None = None
    step_id: str | None = None
    uses: str | None = None
    with_values: dict[str, str] = field(default_factory=dict)
    condition: str | None = None


@dataclass
class Job:
    job_id: str
    name: str
    timeout_minutes: int | None
    env: dict[str, str]
    working_directory: str | None
    steps: list[Step]
    postgres_service_env: dict[str, str] = field(default_factory=dict)
    required_pg_major: int | None = None
    pg_major_error: str | None = None


@dataclass
class Workflow:
    path: Path
    triggers: dict[str, Trigger]
    env: dict[str, str]
    jobs: dict[str, Job]


@dataclass
class Lane:
    lane_id: str
    workflow: Workflow
    job: Job
    test_steps: list[Step]
    path_filters: dict[str, dict[str, Any]]
    requires_5432: bool = False
    port_evidence: list[str] = field(default_factory=list)

    @property
    def timeout_minutes(self) -> int:
        assert self.job.timeout_minutes is not None
        return self.job.timeout_minutes

    @property
    def display_name(self) -> str:
        return self.job.name or self.lane_id


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _without_comment(value: str) -> str:
    quote: str | None = None
    escaped = False
    for index, char in enumerate(value):
        if escaped:
            escaped = False
            continue
        if char == "\\" and quote == '"':
            escaped = True
        elif quote:
            if char == quote:
                quote = None
        elif char in "'\"":
            quote = char
        elif char == "#" and (index == 0 or value[index - 1].isspace()):
            return value[:index].rstrip()
    return value.rstrip()


def _key_value(text: str) -> tuple[str, str] | None:
    line = _without_comment(text.strip())
    if not line or line.startswith("#"):
        return None
    quote: str | None = None
    for index, char in enumerate(line):
        if quote:
            if char == quote and (index == 0 or line[index - 1] != "\\"):
                quote = None
        elif char in "'\"":
            quote = char
        elif char == ":":
            return line[:index].strip(), line[index + 1 :].strip()
    return None


def _scalar(value: str) -> str:
    value = _without_comment(value.strip())
    if len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    if len(value) >= 2 and value[0] == value[-1] == '"':
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value[1:-1]
    return value


def _inline_list(value: str) -> list[str]:
    value = value.strip()
    if not (value.startswith("[") and value.endswith("]")):
        return [_scalar(value)] if value else []
    body = value[1:-1]
    items: list[str] = []
    quote: str | None = None
    start = 0
    for index, char in enumerate(body):
        if quote:
            if char == quote and body[index - 1] != "\\":
                quote = None
        elif char in "'\"":
            quote = char
        elif char == ",":
            if body[start:index].strip():
                items.append(_scalar(body[start:index]))
            start = index + 1
    if body[start:].strip():
        items.append(_scalar(body[start:]))
    return items


def _block_text(lines: list[str], start: int, parent_indent: int, folded: bool) -> tuple[str, int]:
    end = start
    content: list[str] = []
    while end < len(lines):
        line = lines[end]
        if line.strip() and _indent(line) <= parent_indent:
            break
        content.append(line)
        end += 1
    value = textwrap.dedent("\n".join(content)).strip("\n")
    if folded:
        value = " ".join(part.strip() for part in value.splitlines() if part.strip())
    return value, end


def _mapping(lines: list[str], start: int, parent_indent: int) -> tuple[dict[str, str], int]:
    result: dict[str, str] = {}
    index = start + 1
    while index < len(lines):
        line = lines[index]
        if line.strip() and _indent(line) <= parent_indent:
            break
        if not line.strip() or _indent(line) != parent_indent + 2:
            index += 1
            continue
        pair = _key_value(line)
        if not pair:
            index += 1
            continue
        key, value = pair
        if value in {"|", "|-", ">", ">-", "|+", ">+"}:
            block, index = _block_text(lines, index + 1, parent_indent + 2, value.startswith(">"))
            result[key] = block
        else:
            result[key] = _scalar(value)
            index += 1
    return result, index


def _parse_triggers(lines: list[str], jobs_index: int) -> dict[str, Trigger]:
    on_index = next((i for i, line in enumerate(lines[:jobs_index]) if _indent(line) == 0 and _key_value(line) and _key_value(line)[0] == "on"), None)
    if on_index is None:
        return {}
    triggers: dict[str, Trigger] = {}
    current: Trigger | None = None
    index = on_index + 1
    while index < jobs_index:
        line = lines[index]
        if line.strip() and _indent(line) == 0:
            break
        if not line.strip() or line.lstrip().startswith("#"):
            index += 1
            continue
        pair = _key_value(line)
        if _indent(line) == 2 and pair:
            event, value = pair
            current = Trigger(event)
            triggers[event] = current
            if value.startswith("{") and "paths" in value:
                raise LaneError(f"inline trigger mapping requires review: {line.strip()}")
            index += 1
            continue
        if _indent(line) == 4 and pair and current:
            key, value = pair
            if key in {"paths", "paths-ignore", "branches"}:
                attr = "paths_ignore" if key == "paths-ignore" else key
                if value:
                    parsed = _inline_list(value)
                    setattr(current, attr, parsed)
                    index += 1
                else:
                    values: list[str] = []
                    index += 1
                    while index < jobs_index:
                        candidate = lines[index]
                        if candidate.strip() and _indent(candidate) <= 4:
                            break
                        item = candidate.strip()
                        if item.startswith("-"):
                            values.append(_scalar(item[1:].strip()))
                        index += 1
                    setattr(current, attr, values)
                continue
        index += 1
    return triggers


def _parse_steps(lines: list[str], start: int, end: int, job_workdir: str | None) -> list[Step]:
    steps: list[Step] = []
    index = start + 1
    current: dict[str, Any] | None = None
    while index < end:
        line = lines[index]
        indent = _indent(line)
        stripped = line.strip()
        if stripped and indent < 6:
            break
        if indent == 6 and stripped.startswith("-"):
            if current is not None and (current.get("run") or current.get("uses")):
                steps.append(_make_step(current, job_workdir))
            current = {"name": "unnamed step", "run": "", "env": {}, "with": {}}
            item = stripped[1:].strip()
            pair = _key_value(item)
            if pair:
                key, value = pair
                current[key] = _scalar(value)
            index += 1
            continue
        if current is None or indent != 8:
            index += 1
            continue
        pair = _key_value(line)
        if not pair:
            index += 1
            continue
        key, value = pair
        if key == "run" and value in {"|", "|-", ">", ">-", "|+", ">+"}:
            current["run"], index = _block_text(lines, index + 1, 8, value.startswith(">"))
        elif key == "env":
            current["env"], index = _mapping(lines, index, 8)
        elif key == "with":
            current["with"], index = _mapping(lines, index, 8)
        else:
            current[key] = _scalar(value)
            index += 1
    if current is not None and (current.get("run") or current.get("uses")):
        steps.append(_make_step(current, job_workdir))
    return steps


def _make_step(current: dict[str, Any], job_workdir: str | None) -> Step:
    return Step(
        name=current.get("name", "unnamed step"),
        run=current.get("run", ""),
        env=current.get("env", {}),
        working_directory=current.get("working-directory", job_workdir),
        shell=current.get("shell"),
        step_id=current.get("id"),
        uses=current.get("uses"),
        with_values=current.get("with", {}),
        condition=current.get("if"),
    )


def _postgres_service_env(lines: list[str], start: int, end: int) -> dict[str, str]:
    services = next((i for i in range(start + 1, end)
                     if _indent(lines[i]) == 4 and _key_value(lines[i]) == ("services", "")), None)
    if services is None:
        return {}
    services_end = next((i for i in range(services + 1, end)
                         if lines[i].strip() and _indent(lines[i]) <= 4), end)
    postgres = next((i for i in range(services + 1, services_end)
                     if _indent(lines[i]) == 6 and _key_value(lines[i]) == ("postgres", "")), None)
    if postgres is None:
        return {}
    postgres_end = next((i for i in range(postgres + 1, services_end)
                         if lines[i].strip() and _indent(lines[i]) <= 6), services_end)
    env_index = next((i for i in range(postgres + 1, postgres_end)
                      if _indent(lines[i]) == 8 and _key_value(lines[i]) == ("env", "")), None)
    return _mapping(lines, env_index, 8)[0] if env_index is not None else {}


def parse_workflow(path: Path) -> Workflow:
    lines = path.read_text(encoding="utf-8").splitlines()
    jobs_index = next((i for i, line in enumerate(lines) if _indent(line) == 0 and line.strip() == "jobs:"), None)
    if jobs_index is None:
        raise LaneError(f"workflow has no jobs block: {path.name}")
    triggers = _parse_triggers(lines, jobs_index)
    workflow_env: dict[str, str] = {}
    env_index = next((i for i, line in enumerate(lines[:jobs_index]) if _indent(line) == 0 and _key_value(line) and _key_value(line)[0] == "env"), None)
    if env_index is not None:
        workflow_env, _ = _mapping(lines, env_index, 0)
    starts: list[int] = []
    for index in range(jobs_index + 1, len(lines)):
        pair = _key_value(lines[index])
        if _indent(lines[index]) == 2 and pair and not pair[1]:
            starts.append(index)
    jobs: dict[str, Job] = {}
    for ordinal, start in enumerate(starts):
        end = starts[ordinal + 1] if ordinal + 1 < len(starts) else len(lines)
        job_id = _key_value(lines[start])[0]  # type: ignore[index]
        job_name = job_id
        timeout: int | None = None
        job_env: dict[str, str] = {}
        job_workdir: str | None = None
        steps_index: int | None = None
        job_text = "\n".join(lines[start:end])
        postgres_service_env = _postgres_service_env(lines, start, end)
        major_candidates = {int(value) for value in re.findall(r"\bpostgres:(\d+)\b", job_text, re.IGNORECASE)}
        major_candidates.update(int(value) for value in re.findall(r"\bpostgresql-(\d+)\b", job_text, re.IGNORECASE))
        major_candidates.update(int(value) for value in re.findall(
            r"\bpostgres(?:ql)?[-_ ](?:major|version)\s*:\s*['\"]?(\d+)\b", job_text, re.IGNORECASE,
        ))
        major_candidates.update(int(value) for value in re.findall(
            r"\bPG_MAJOR\s*[:=]\s*['\"]?(\d+)\b", job_text, re.IGNORECASE,
        ))
        for key, value in job_env.items():
            required = re.search(r"REQUIRE_PG(\d+)", key)
            if required and value.strip("'\"").lower() not in {"", "0", "false"}:
                major_candidates.add(int(required.group(1)))
        required_pg_major = next(iter(major_candidates)) if len(major_candidates) == 1 else None
        pg_major_error = None
        if len(major_candidates) > 1:
            pg_major_error = "workflow declares conflicting PostgreSQL majors: " + ", ".join(map(str, sorted(major_candidates)))
        for index in range(start + 1, end):
            if _indent(lines[index]) != 4:
                continue
            pair = _key_value(lines[index])
            if not pair:
                continue
            key, value = pair
            if key == "name":
                job_name = _scalar(value)
            elif key == "timeout-minutes":
                try:
                    timeout = int(_scalar(value))
                except ValueError:
                    timeout = None
            elif key == "env":
                job_env, _ = _mapping(lines, index, 4)
            elif key == "steps":
                steps_index = index
            elif key == "defaults":
                for subindex in range(index + 1, end):
                    if lines[subindex].strip() and _indent(lines[subindex]) <= 4:
                        break
                    if _indent(lines[subindex]) == 8:
                        default_pair = _key_value(lines[subindex])
                        if default_pair and default_pair[0] == "working-directory":
                            job_workdir = _scalar(default_pair[1])
        steps = _parse_steps(lines, steps_index, end, job_workdir) if steps_index is not None else []
        repo = path.resolve().parent.parent.parent
        if has_local_uses('\n'.join(lines)):
            try:
                resolved = resolve_workflow(repo, path.resolve().relative_to(repo))
                steps = [_make_step(step, job_workdir) for job, step, _ in workflow_leaves(resolved) if job == job_id]
            except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
                raise LaneError(f'UNAVAILABLE workflow composite: {exc}') from exc
        if required_pg_major is None and not pg_major_error:
            pg_major_error = "workflow PostgreSQL major could not be determined"
        jobs[job_id] = Job(job_id, job_name, timeout, job_env, job_workdir, steps,
                           postgres_service_env, required_pg_major, pg_major_error)
    return Workflow(path, triggers, workflow_env, jobs)


def _select_test_steps(job: Job) -> list[Step]:
    selected: list[Step] = []
    last_test = False
    for step in job.steps:
        run = step.run.strip()
        if DATABASE_SETUP_STEP.search(step.name):
            last_test = False
            continue
        primary = bool(TEST_COMMAND.search(run)) or (bool(TEST_STEP_NAME.search(step.name)) and run.startswith("node "))
        followup = last_test and bool(FOLLOWUP_STEP_NAME.search(step.name)) and ("RUNNER_TEMP" in run or ".json" in run.lower())
        if primary or followup:
            selected.append(step)
            last_test = True
        elif run:
            last_test = False
    return selected


PATH_EVENTS = ("pull_request", "push")
REUSABLE_CALL = re.compile(r"^\s{4}uses:\s*['\"]?\./\.github/workflows/([^'\"\s@#]+)['\"]?\s*(?:#.*)?$")


def _workflow_triggers(path: Path) -> dict[str, Trigger]:
    lines = path.read_text(encoding="utf-8").splitlines()
    jobs_index = next((i for i, line in enumerate(lines) if _indent(line) == 0 and line.strip() == "jobs:"), len(lines))
    return _parse_triggers(lines, jobs_index)


def _merge_trigger(existing: Trigger | None, incoming: Trigger) -> Trigger:
    """Union of two path filters for one event, over-approximated fail-closed.

    Identical filters are kept; any other combination cannot be represented
    as one GitHub filter, so it widens to an unfiltered trigger (selects more).
    """
    if existing is None:
        return Trigger(incoming.event, incoming.paths, incoming.paths_ignore, incoming.branches)
    if (existing.paths, existing.paths_ignore) == (incoming.paths, incoming.paths_ignore):
        return existing
    return Trigger(existing.event)


def effective_triggers(workflow_dir: Path, path: Path, triggers: dict[str, Trigger],
                       seen: frozenset[str] = frozenset()) -> dict[str, Trigger]:
    """Add the pull_request/push triggers of every workflow that calls `path`.

    A reusable workflow (on: workflow_call) runs whenever a caller's job-level
    `uses: ./.github/workflows/<file>` runs, so its own `on:` block is not the
    whole trigger set. Caller job `if:` gates (for example the Ready
    classifier) are not modelled; ignoring them selects more lanes, never fewer.
    Callers are followed transitively.
    """
    result = dict(triggers)
    if "workflow_call" not in triggers:
        return result
    seen = seen | {path.name}
    for caller in sorted(workflow_dir.glob("*.y*ml")):
        if caller.name in seen or not caller.is_file():
            continue
        lines = caller.read_text(encoding="utf-8").splitlines()
        if not any((match := REUSABLE_CALL.match(line)) and match.group(1) == path.name for line in lines):
            continue
        caller_triggers = effective_triggers(workflow_dir, caller, _workflow_triggers(caller), seen)
        for event in PATH_EVENTS:
            if event in caller_triggers:
                result[event] = _merge_trigger(result.get(event), caller_triggers[event])
    return result


def discover_lanes(worktree: Path) -> list[Lane]:
    workflow_dir = worktree / ".github" / "workflows"
    if not workflow_dir.is_dir():
        raise LaneError(f"worktree has no .github/workflows directory: {worktree}")
    lanes: list[Lane] = []
    for filename, job_id, lane_id in LANE_SPECS:
        path = workflow_dir / filename
        if not path.is_file():
            raise LaneError(f"required heavy workflow is missing: {filename}")
        workflow = parse_workflow(path)
        workflow = replace(workflow, triggers=effective_triggers(workflow_dir, path, workflow.triggers))
        job = workflow.jobs.get(job_id)
        if job is None:
            raise LaneError(f"job {job_id} is missing from {filename}")
        if not job.timeout_minutes or job.timeout_minutes <= 0:
            raise LaneError(f"job {job_id} has no valid timeout-minutes in {filename}")
        tests = _select_test_steps(job)
        if not tests:
            raise LaneError(f"no test command extracted from {filename}:{job_id}; review the workflow reader")
        filters = {
            event: {"paths": trigger.paths, "paths_ignore": trigger.paths_ignore, "branches": trigger.branches}
            for event, trigger in workflow.triggers.items()
        }
        port_evidence = _port_5432_evidence(worktree, tests, job.env)
        lanes.append(Lane(lane_id, workflow, job, tests, filters, bool(port_evidence), port_evidence))
    return lanes


def _glob_regex(pattern: str) -> re.Pattern[str]:
    pattern = pattern.replace("\\", "/")
    out = ["^"]
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if char == "*":
            if index + 1 < len(pattern) and pattern[index + 1] == "*":
                index += 2
                if index < len(pattern) and pattern[index] == "/":
                    out.append("(?:.*/)?")
                    index += 1
                else:
                    out.append(".*")
                continue
            out.append("[^/]*")
        elif char == "?":
            out.append("[^/]")
        elif char == "[":
            end = pattern.find("]", index + 1)
            if end == -1:
                out.append(r"\[")
            else:
                chunk = pattern[index + 1 : end]
                if chunk.startswith("!"):
                    chunk = "^" + chunk[1:]
                out.append("[" + chunk + "]")
                index = end
        else:
            out.append(re.escape(char))
        index += 1
    out.append("$")
    return re.compile("".join(out))


def path_matches(path: str, pattern: str) -> bool:
    return bool(_glob_regex(pattern.lstrip("!")).match(path.replace("\\", "/")))


def _path_set_matches(path: str, patterns: list[str] | None) -> bool:
    if patterns is None:
        return True
    included = False
    for pattern in patterns:
        negative = pattern.startswith("!")
        if path_matches(path, pattern):
            included = not negative
    return included


def _trigger_matches(path: str, lane: Lane, event: str) -> bool:
    trigger = lane.workflow.triggers.get(event)
    if trigger is None:
        return False
    if trigger.paths is not None:
        return _path_set_matches(path, trigger.paths)
    if trigger.paths_ignore is not None:
        return not any(path_matches(path, pattern) for pattern in trigger.paths_ignore)
    return True


GLOBAL_ALL_PATTERNS = (
    ".github/**", "packages/**", "scripts/**", "package.json", "package-lock.json",
    "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "tsconfig*.json", "turbo.json",
    "eslint.config.*", "vitest.config.*", "vite.config.*", "apps/*/package.json",
    "apps/*/package-lock.json", "apps/api/prisma/**", "apps/api/vitest*.mts",
    "apps/api/vitest*.ts", "apps/api/src/common/**", "apps/api/src/db/**", ".env*",
)


def _diff_base(worktree: Path, base: str) -> tuple[str | None, str | None, list[str]]:
    head_result = subprocess.run(["git", "-C", str(worktree), "rev-parse", "--verify", "HEAD"], capture_output=True, text=True)
    head = head_result.stdout.strip() if head_result.returncode == 0 else None
    base_result = subprocess.run(["git", "-C", str(worktree), "rev-parse", "--verify", f"{base}^{{commit}}"], capture_output=True, text=True)
    if not head or base_result.returncode:
        return head, None, []
    merge_base = subprocess.run(["git", "-C", str(worktree), "merge-base", base, "HEAD"], capture_output=True, text=True)
    if merge_base.returncode:
        return head, None, []
    ref = merge_base.stdout.strip()
    tracked = subprocess.run(["git", "-C", str(worktree), "diff", "--name-only", "-z", ref, "--"], capture_output=True)
    untracked = subprocess.run(["git", "-C", str(worktree), "ls-files", "--others", "--exclude-standard", "-z"], capture_output=True)
    if tracked.returncode or untracked.returncode:
        return head, None, []
    paths = set(part.decode("utf-8", "replace") for part in tracked.stdout.split(b"\0") if part)
    paths.update(part.decode("utf-8", "replace") for part in untracked.stdout.split(b"\0") if part)
    return head, ref, sorted(paths)


def _path_triggers_diff(lane: Lane) -> bool:
    if "pull_request" in lane.workflow.triggers:
        return True
    return "push" in lane.workflow.triggers


def select_lanes(lanes: list[Lane], changed_paths: list[str]) -> tuple[list[Lane], str]:
    if not changed_paths:
        return [], "no changed files"
    if any(_path_set_matches(path, list(GLOBAL_ALL_PATTERNS)) for path in changed_paths):
        return list(lanes), "shared, package, workflow, or configuration path changed"
    eligible = [lane for lane in lanes if _path_triggers_diff(lane)]
    unknown = [path for path in changed_paths if not any(
        _trigger_matches(path, lane, "pull_request" if "pull_request" in lane.workflow.triggers else "push")
        for lane in eligible
    )]
    if unknown:
        return list(lanes), "unknown changed path; selecting all lanes: " + ", ".join(unknown)
    selected = [lane for lane in eligible if any(
        _trigger_matches(path, lane, "pull_request" if "pull_request" in lane.workflow.triggers else "push")
        for path in changed_paths
    )]
    return selected, "matched workflow triggering paths"


