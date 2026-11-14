#!/usr/bin/env python3
"""Command-line entry point for workflow-defined local lanes."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import pgcluster
from lane_execute import _execute_lane, _lane_record, _write_reports
from lane_runtime import _exec_plan
from lane_workflow import LaneError, _diff_base, discover_lanes, select_lanes


def main(argv: list[str] | None = None) -> int:
    if argv and argv[0] == "_lane":
        if len(argv) != 3:
            print("lanes.py internal lane worker expects input and result paths", file=sys.stderr)
            return 2
        from lane_admission import lane_worker
        try:
            return lane_worker(argv[1], argv[2])
        except (LaneError, OSError, ValueError) as exc:
            print(f"lanes.py: error: {exc}", file=sys.stderr)
            return 2
    if argv and argv[0] == "_exec":
        if len(argv) != 3:
            print("lanes.py internal executor expects a plan and metadata path", file=sys.stderr)
            return 2
        try:
            return _exec_plan(Path(argv[1]), Path(argv[2]))
        except LaneError as exc:
            print(f"lanes.py: error: {exc}", file=sys.stderr)
            return 2
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("worktree", type=Path)
    parser.add_argument("--event-ref", help="actual full Git ref identifying selected HEAD")
    parser.add_argument("--base", default="origin/main", help="comparison ref (default: origin/main)")
    parser.add_argument("--lane", action="append", default=[], help="also force this lane ID; repeatable")
    parser.add_argument("--dry-run", action="store_true", help="select and report lanes without running them")
    parser.add_argument("--heavy-sh", type=Path, default=Path(__file__).resolve().parent.parent / "heavy.sh")
    args = parser.parse_args(argv)
    worktree = args.worktree.resolve()
    if not worktree.is_dir():
        parser.error(f"worktree does not exist: {worktree}")
    try:
        lanes = discover_lanes(worktree)
        known_ids = {lane.lane_id for lane in lanes}
        unknown_forced = set(args.lane) - known_ids
        if unknown_forced:
            raise LaneError("unknown --lane value(s): " + ", ".join(sorted(unknown_forced)))
        head, merge_base, changed = _diff_base(worktree, args.base)
        if not head:
            raise LaneError("could not determine worktree HEAD")
        from lane_context import event_ref
        resolved_ref = event_ref(worktree, head, args.event_ref)
        os.environ["LOCALCI_EVENT_REF"] = resolved_ref
        if merge_base is None:
            selected, reason = list(lanes), "base comparison failed; selecting all lanes"
        else:
            selected, reason = select_lanes(lanes, changed)
        forced_ids = set(args.lane)
        selected_ids = {lane.lane_id for lane in selected} | forced_ids
        selected = [lane for lane in lanes if lane.lane_id in selected_ids]
        if forced_ids:
            reason += ("; " if reason else "") + "forced lane(s): " + ", ".join(sorted(forced_ids))
        if selected and not args.dry_run:
            if not args.heavy_sh.is_file() or not os.access(args.heavy_sh, os.X_OK):
                raise LaneError(f"heavy.sh is missing or not executable: {args.heavy_sh}")
        report: dict[str, object] = {
            "schema": "localci-report/v2", "worktree": str(worktree), "head": head,
            "event_ref": resolved_ref, "base": args.base, "merge_base": merge_base, "changed_files": changed,
            "selection_reason": reason, "selected_lane_ids": [lane.lane_id for lane in selected],
            "lanes": [],
        }
        for lane in selected:
            entry = _lane_record(lane, reason)
            if args.dry_run:
                entry.update({"exit_code": None, "duration_seconds": 0.0,
                              "steps": [{"step": step.name, "command": step.run or f"uses: {step.uses or ''}",
                                         "env_keys": sorted(set(lane.workflow.env) | set(lane.job.env) | set(step.env)),
                                         "duration_seconds": 0.0, "exit_code": None}
                                         for step in lane.job.steps],
                              "failing_test_names": []})
            else:
                from lane_admission import run_admitted_lane
                entry.update(run_admitted_lane(lane, worktree, head, args.heavy_sh.resolve(),
                                               lane.lane_id in forced_ids))
            report["lanes"].append(entry)  # type: ignore[index]
        json_path, markdown_path = _write_reports(worktree, head, report)
        print(f"[localci] report: {markdown_path}")
        print(f"[localci] JSON: {json_path}")
        return 0 if all(lane.get("exit_code") in (0, None) for lane in report["lanes"]) else 1  # type: ignore[union-attr]
    except (LaneError, pgcluster.PgError, OSError, json.JSONDecodeError) as exc:
        print(f"lanes.py: error: {exc}", file=sys.stderr)
        return 2
