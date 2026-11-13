#!/usr/bin/env python3
"""Run workflow-defined heavy PostgreSQL lanes locally."""

from __future__ import annotations

import pgcluster

# Keep this import-compatible facade for the localci unit tests and shell entrypoint.
from lane_workflow import (
    DATABASE_SETUP_STEP, EXPR, FOLLOWUP_STEP_NAME, GLOBAL_ALL_PATTERNS, LANE_SPECS,
    TEST_COMMAND, TEST_STEP_NAME, Job, Lane, LaneError, Step, Trigger, Workflow,
    _glob_regex, _path_set_matches, _path_triggers_diff, _select_test_steps,
    _trigger_matches, discover_lanes, parse_workflow, path_matches, select_lanes,
)
from lane_runtime import (
    _exec_command, _exec_plan, _failure_names, _remap_database_url,
    _resolve_expressions, _run_through_heavy, _step_env,
)
from lane_execute import _execute_lane, _lane_record, _write_reports

def main(argv: list[str] | None = None) -> int:
    from lane_cli import main as cli_main
    return cli_main(argv)

if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
