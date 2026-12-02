"""Run the trusted format guard against a candidate Git tree."""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path


RULES = (
    "python format: added lines break the format rules (one statement per line, at most 120 characters, "
    "no semicolon-joined statements, no one-line compound statements)"
)
CANNOT_INSPECT = "python format guard could not inspect the diff"
MAX_FINDINGS = 10
TIMEOUT = 60

_helper_path = Path(__file__).with_name("tooling_pilot.py")
_helper_spec = importlib.util.spec_from_file_location("static_format_tooling_pilot", _helper_path)
if _helper_spec is None or _helper_spec.loader is None:
    raise ImportError("cannot load trusted tooling helper")
_helper = importlib.util.module_from_spec(_helper_spec)
_helper_spec.loader.exec_module(_helper)


def check(git_root, base, head):
    """Return the format guard result and a bounded, neutralized reason."""
    guard = Path(__file__).parents[1] / "ci" / "format_guard.py"
    command = [
        sys.executable,
        "-B",
        "-E",
        "-s",
        str(guard),
        "--git-root",
        str(git_root),
        "--base",
        str(base),
        "--head",
        str(head),
    ]
    environment = {"PATH": os.environ.get("PATH", os.defpath), "GIT_NO_REPLACE_OBJECTS": "1"}
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=environment,
            timeout=TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 2, CANNOT_INSPECT
    if result.returncode == 0:
        return 0, ""
    if result.returncode != 1:
        return 2, CANNOT_INSPECT
    findings = [line for line in result.stdout.splitlines() if line]
    shown = [_helper.neutralize(line) for line in findings[:MAX_FINDINGS]]
    remainder = len(findings) - len(shown)
    if remainder:
        shown.append(f"and {remainder} more")
    return 1, RULES + ". Fix: " + " | ".join(shown)


def main(argv=None):
    arguments = sys.argv[1:] if argv is None else argv
    if len(arguments) != 3:
        sys.stderr.write("usage: static_format.py GIT_ROOT BASE HEAD\n")
        return 2
    code, reason = check(*arguments)
    if reason:
        sys.stderr.write(reason + "\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
