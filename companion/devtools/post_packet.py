#!/usr/bin/env python3
"""Validate, admit, render, and publish a structured #1527 packet candidate."""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator, ValidationError

from overlapcheck import ClaimParseError, ClosedError, exact_path, jlist


REPO = "Khalid9814/baloot-platform"
ISSUE = 1527
VERSION = "v1"
TASK_CODE = {"type": "string", "pattern": r"^[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*\Z"}
PACKET_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["TASK_CODE", "STATUS", "ISSUE", "EXPECTED_FILES", "SAFETY_CHECK", "README_IMPACT"],
    "properties": {
        "TASK_CODE": TASK_CODE,
        "STATUS": {"enum": ["READY-NOW", "READY NOW", "ADMITTED", "APPROVED"]},
        "ISSUE": {"type": ["integer", "string"], "const": ISSUE},
        "EXPECTED_FILES": {"type": "array", "items": {"type": "string"}, "uniqueItems": True},
        "SAFETY_CHECK": {"type": "string", "minLength": 1, "pattern": r"\S"},
        "README_IMPACT": {"type": "string", "minLength": 1, "pattern": r"\S"},
        "SUMMARY": {"type": "string"},
        "DETAILS": {"type": "object"},
    },
    "additionalProperties": True,
}
DECISION_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["TASK_CODE", "STATUS", "ISSUE", "DECISION"],
    "properties": {
        "TASK_CODE": TASK_CODE,
        "STATUS": {"type": "string", "minLength": 1, "pattern": r"^[^\r\n]+\Z"},
        "ISSUE": {"type": ["integer", "string"], "const": ISSUE},
        "DECISION": {"type": "string", "minLength": 1},
        "RATIONALE": {"type": "string"},
    },
    "not": {"required": ["EXPECTED_FILES"]},
    "additionalProperties": True,
}


class PacketError(ValueError):
    pass


def load_record(path: Path, decision: bool = False) -> dict:
    try:
        text = path.read_text(encoding="utf-8")
        if path.suffix.lower() == ".json":
            record = json.loads(text)
        elif path.suffix.lower() in {".yaml", ".yml"}:
            record = yaml.safe_load(text)
        else:
            raise PacketError("input extension must be .json, .yaml, or .yml")
    except (OSError, UnicodeError, ValueError, yaml.YAMLError, RecursionError) as exc:
        raise PacketError(f"cannot parse packet: {exc}") from exc
    try:
        json.dumps(record, ensure_ascii=False, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError, RecursionError) as exc:
        raise PacketError("packet must contain only finite JSON-compatible values and keys") from exc
    schema = DECISION_SCHEMA if decision else PACKET_SCHEMA
    try:
        Draft202012Validator(schema).validate(record)
    except ValidationError as exc:
        raise PacketError(f"packet schema validation failed: {exc.message}") from exc
    except RecursionError as exc:
        raise PacketError("packet schema nesting is too deep") from exc
    if not decision:
        try:
            record["EXPECTED_FILES"] = [exact_path(item) for item in record["EXPECTED_FILES"]]
        except ClaimParseError as exc:
            raise PacketError(f"invalid EXPECTED_FILES path: {exc}") from exc
        if not record["EXPECTED_FILES"]:
            raise PacketError("implementation packets must declare at least one exact path")
    return record


def render_comment(record: dict, decision: bool = False) -> str:
    if decision:
        fields = {key: value for key, value in record.items()
                  if key not in {"TASK_CODE", "STATUS", "EXPECTED_FILES"}}
        lines = ["<!-- baloot-decision:v1 -->", f"## Decision — {record['TASK_CODE']}", "",
                 "```json", json.dumps(fields, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False), "```"]
        return "\n".join(lines)

    marker = {"task": record["TASK_CODE"], "expected_files": record["EXPECTED_FILES"]}
    if record["STATUS"] in {"READY-NOW", "READY NOW"}:
        title = f"## READY-NOW — {record['TASK_CODE']}"
    else:
        title = f"## PACKET: {record['STATUS']} — {record['TASK_CODE']}"
    fields = {key: value for key, value in record.items()
              if key not in {"TASK_CODE", "STATUS", "EXPECTED_FILES"}}
    lines = [f"<!-- baloot-packet:v1 {json.dumps(marker, ensure_ascii=False, separators=(',', ':'))} -->",
             title, f"**Status:** {record['STATUS']}",
             f"EXPECTED_FILES: {json.dumps(record['EXPECTED_FILES'], ensure_ascii=False)}", "",
             "```json", json.dumps(fields, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False), "```"]
    return "\n".join(lines)


STACKS_PATH = Path(__file__).with_name("overlap-stacks.json")


def stack_siblings(pr: int | None, stacks_path: Path = STACKS_PATH, task: str | None = None) -> tuple[list[int], list[str]]:
    """Supervisor-controlled stacked splits (Claude 2026-11-06, #1558/#1675): a PR listed in a recorded stack
    treats its sibling PRs/tasks as self for overlapcheck. Packets cannot declare this themselves.
    Missing file = no stacks; any malformed entry fails closed."""
    if not stacks_path.exists():
        return [], []
    try:
        data = json.loads(stacks_path.read_text(encoding="utf-8"))
        stacks = data["stacks"]
        if not isinstance(stacks, list):
            raise TypeError("stacks must be a list")
        prs_out, tasks_out = [], []
        for stack in stacks:
            prs, tasks, decision = stack["prs"], stack["tasks"], stack["decision"]
            if (not isinstance(prs, list) or len(prs) < 1 or (len(prs) < 2 and (not isinstance(tasks, list) or len(tasks) < 2))
                    or any(isinstance(x, bool) or not isinstance(x, int) or x <= 0 for x in prs)
                    or not isinstance(tasks, list) or any(not isinstance(t, str) or not t or t.startswith("-") for t in tasks)
                    or not isinstance(decision, str) or "/issues/1527#issuecomment-" not in decision):
                raise ValueError(f"malformed stack entry: {stack!r}")
            # Claude 2026-11-07: match by PR or by the packet's own TASK_CODE (a split part without a PR yet)
            if (pr is not None and pr in prs) or (task is not None and task in tasks):
                prs_out += [x for x in prs if x != pr and x not in prs_out]
                tasks_out += [t for t in tasks if t != task and t not in tasks_out]
        return prs_out, tasks_out
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise PacketError(f"overlap-stacks.json unreadable or malformed: {exc}") from exc


def run_overlapcheck(record: dict, overlapcheck_path: Path, repo: Path,
                    runner=subprocess.run, stacks_path: Path = STACKS_PATH) -> subprocess.CompletedProcess:
    if any(path.startswith("--") for path in record["EXPECTED_FILES"]):
        raise PacketError("EXPECTED_FILES path beginning with '--' is ambiguous to overlapcheck's CLI")
    command = [sys.executable, str(overlapcheck_path), "--self-task", record["TASK_CODE"]]
    pr = (record.get("DETAILS") or {}).get("PR") if isinstance(record.get("DETAILS"), dict) else None
    if pr is not None:
        if isinstance(pr, bool) or not isinstance(pr, int) or pr <= 0:
            raise PacketError("DETAILS.PR must be a positive integer PR number")
        command += ["--self-pr", str(pr)]
    sibling_prs, sibling_tasks = stack_siblings(pr, stacks_path, task=record["TASK_CODE"])
    for sibling in sibling_prs:
        command += ["--self-pr", str(sibling)]
    for sibling_task in sibling_tasks:
        command += ["--self-task", sibling_task]
    command += [*record["EXPECTED_FILES"]]
    result = runner(command, cwd=repo, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise PacketError(
            f"overlapcheck refused publication (exit {result.returncode})\n"
            f"{result.stdout}{result.stderr}"
        )
    return result


def _atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


@contextmanager
def publication_lock(records_dir: Path):
    records_dir.mkdir(parents=True, exist_ok=True)
    with (records_dir / ".post-packet.lock").open("a", encoding="utf-8") as stream:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def read_task_record(path: Path, task_code: str) -> dict:
    if not path.exists():
        return {"version": VERSION, "task_code": task_code, "events": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        raise PacketError(f"cannot read existing task record: {exc}") from exc
    if (not isinstance(data, dict) or data.get("version") != VERSION
            or data.get("task_code") != task_code or not isinstance(data.get("events"), list)):
        raise PacketError("existing task record has an unsupported shape")
    for event in data["events"]:
        if (not isinstance(event, dict)
                or event.get("kind") not in {"packet", "decision"}
                or not isinstance(event.get("record"), dict)
                or not isinstance(event.get("rendered_comment"), str)
                or event.get("state") not in {"admitted", "published"}):
            raise PacketError("existing task record has a malformed event")
    return data


def reconcile_comment(body: str, repo: Path, runner=subprocess.run) -> str | None:
    command = ["gh", "api", "--paginate", f"repos/{REPO}/issues/{ISSUE}/comments?per_page=100"]
    result = runner(command, cwd=repo, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise PacketError(f"GitHub comment reconciliation failed (exit {result.returncode}): {result.stderr.strip()}")
    try:
        comments = jlist(result.stdout)
    except (ValueError, TypeError, ClosedError, RecursionError) as exc:
        raise PacketError(f"GitHub comment reconciliation returned invalid JSON: {exc}") from exc
    matches = [comment for comment in comments if isinstance(comment, dict) and comment.get("body") == body]
    if len(matches) > 1:
        raise PacketError("multiple identical comments exist; refusing ambiguous reconciliation")
    return str(matches[0].get("html_url", "")) if matches else None


def publish(record: dict, *, decision: bool, repo: Path, overlapcheck_path: Path,
            records_dir: Path, runner=subprocess.run) -> str:
    body = render_comment(record, decision)
    record_path = records_dir / f"{record['TASK_CODE']}.json"
    kind = "decision" if decision else "packet"
    with publication_lock(records_dir):
        data = read_task_record(record_path, record["TASK_CODE"])
        event = next((item for item in data["events"]
                      if item.get("kind") == kind and item.get("rendered_comment") == body), None)
        if event and event.get("state") in {"published", "admitted"}:
            existing_url = reconcile_comment(body, repo, runner=runner)
            if existing_url is not None:
                event["state"] = "published"
                event["github_output"] = existing_url or event.get("github_output", "")
                _atomic_json(record_path, data)
                return event["github_output"]
            event["state"] = "admitted"
            _atomic_json(record_path, data)
        if not decision:
            run_overlapcheck(record, overlapcheck_path, repo, runner=runner)
        if event is None:
            event = {
                "kind": kind,
                "record": record,
                "rendered_comment": body,
                "state": "admitted",
                "admitted_at": datetime.now(timezone.utc).isoformat(),
            }
            data["events"].append(event)
            _atomic_json(record_path, data)
        result = runner(["gh", "issue", "comment", str(ISSUE), "--repo", REPO, "--body", body],
                        cwd=repo, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            raise PacketError(f"GitHub publication failed (exit {result.returncode}): {result.stderr.strip()}")
        event["state"] = "published"
        event["github_output"] = result.stdout.strip()
        _atomic_json(record_path, data)
        return result.stdout.strip()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path, help="structured packet JSON/YAML file")
    parser.add_argument("--decision", action="store_true", help="publish a non-claim decision record")
    parser.add_argument("--repo", type=Path, default=Path("/home/khalid/work/baloot-platform"))
    parser.add_argument("--overlapcheck", type=Path, default=Path(__file__).with_name("overlapcheck.py"))
    args = parser.parse_args(argv)
    records_dir = Path(__file__).resolve().parents[1] / "packet-records"
    try:
        record = load_record(args.packet, decision=args.decision)
        result = publish(record, decision=args.decision, repo=args.repo.resolve(),
                         overlapcheck_path=args.overlapcheck.resolve(), records_dir=records_dir)
    except (PacketError, OSError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
