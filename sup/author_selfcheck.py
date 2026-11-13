#!/usr/bin/env python3
"""Deterministic author checks. Gate discovery remains the source for package budgets."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import importlib.util
import os
from pathlib import Path
import re
import subprocess
import sys

from nochange_preflight import outside, packet_paths, read


def run(argv, cwd):
    print('+ ' + ' '.join(map(str, argv)), flush=True)
    try:
        return subprocess.run(argv, cwd=cwd, timeout=600).returncode == 0
    except (OSError, subprocess.TimeoutExpired) as e:
        print(str(e), flush=True)
        return False


def main():
    repo, packet, body, admission, guidance = map(Path, sys.argv[1:])
    ok = True
    # Import the gate's own package-manifest and script discovery, not another implementation.
    devtools = Path(os.environ.get('CODEX_TASKS_DEVTOOLS', '/home/khalid/work/codex-tasks/devtools'))
    sys.path.insert(0, str(devtools))
    try:
        spec = importlib.util.spec_from_file_location('author_gate_discovery', devtools / 'gate.py')
        gate = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = gate
        spec.loader.exec_module(gate)
        scripts = gate.scripts_named(gate.package_manifests(repo), lambda name: name.startswith('verify:') and 'file-size' in name)
        if not scripts:
            print('file-size: no verify:*file-size* script found')
            ok = False
        for manifest, name in scripts:
            command = gate.script_spec(repo, manifest, name)
            ok = run(command.argv, repo) and ok
    except Exception as e:
        print(f'file-size discovery failed: {e}')
        ok = False
    body_text = read(body)
    record = read(admission)
    entries = re.findall(r'^(?:LIBRARY_ADMISSION:|NONE:).+', record, re.M)
    # Older PRs have no archived phase A: their original PR-body admission is the record.
    if not entries:
        entries = re.findall(r'^(?:LIBRARY_ADMISSION:|NONE:).+', read(repo / '.autopilot/pr-body-current.md'), re.M)
    if not entries or 'LIBRARY_ADMISSION' not in body_text or any(e not in body_text for e in entries):
        print('LIBRARY_ADMISSION missing or not repeated in PR body')
        ok = False
    expected = packet_paths(read(packet))
    base = subprocess.check_output(['git', 'merge-base', 'origin/main', 'HEAD'], cwd=repo, text=True).strip()
    changed = subprocess.check_output(['git', 'diff', '--name-only', base], cwd=repo, text=True).splitlines()
    changed += subprocess.check_output(['git', 'ls-files', '--others', '--exclude-standard'], cwd=repo, text=True).splitlines()
    changed = [p for p in changed if not p.startswith('.autopilot/')]
    bad = outside(changed, expected, read(guidance)) if expected else ['EXPECTED_FILES unavailable']
    if bad:
        print('outside EXPECTED_FILES: ' + ', '.join(bad))
        ok = False
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
