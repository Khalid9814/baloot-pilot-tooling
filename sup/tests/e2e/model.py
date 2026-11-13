#!/usr/bin/env python3
"""No model execution: copy the scheduled response and retain an invocation."""
import json,os,sys
from pathlib import Path
with open(os.environ['E2E_MODEL_TRANSCRIPT'],'a') as log:
    log.write(json.dumps(dict(model=Path(sys.argv[0]).name,args=sys.argv[1:]))+'\n')
if 'E2E_MODEL_RESPONSE' not in os.environ:sys.exit('unscheduled fixture model call')
sys.stdout.write(Path(os.environ['E2E_MODEL_RESPONSE']).read_text())
