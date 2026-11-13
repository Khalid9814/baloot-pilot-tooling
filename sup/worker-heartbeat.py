#!/usr/bin/env python3
"""A complete process census is generated before transport; mtime is not liveness."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json,time,sys,math
from pathlib import Path
import psutil
before=time.time();boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip();processes={}
try:
    for process in psutil.process_iter(['pid','create_time']):
        created=process.info['create_time']
        if type(created) not in (int,float) or not math.isfinite(created) or created<=0:raise ValueError('incomplete process census')
        processes[str(process.info['pid'])]=created
    if boot!=Path('/proc/sys/kernel/random/boot_id').read_text().strip():raise ValueError('boot changed')
    print(json.dumps(dict(schema=1,complete=True,generated=before,boot=boot,processes=processes)))
except (OSError,ValueError,psutil.Error) as exc:
    print(str(exc),file=sys.stderr);sys.exit(1)
