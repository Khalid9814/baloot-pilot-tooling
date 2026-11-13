#!/usr/bin/env python3
"""Run the existing gate on main, selecting the PR's affected paths on both sides.

Only input selection is supplied here: all commands/discovery/execution remain in gate.py.
Without this, main...HEAD is empty on the baseline and its affected tests never run.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import importlib.util
import json
import os
from pathlib import Path
import sys


def main():
    devtools = Path(os.environ.get('CODEX_TASKS_DEVTOOLS', '/home/khalid/work/codex-tasks/devtools'))
    sys.path.insert(0, str(devtools))
    spec = importlib.util.spec_from_file_location('nochange_gate', devtools / 'gate.py')
    gate = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = gate
    spec.loader.exec_module(gate)
    changed = json.loads(Path(sys.argv[1]).read_text())
    gate.git_changed_files = lambda repo, base: (changed, None)
    return gate.main([str(Path.cwd()), '--base', 'origin/main'])


if __name__ == '__main__':
    raise SystemExit(main())
