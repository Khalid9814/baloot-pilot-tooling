#!/usr/bin/env python3
"""A complete process census is generated before transport; mtime is not liveness."""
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
