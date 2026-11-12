"""Terminal notifier receipts for offline request lifecycle tests."""
import hashlib
import json
from pathlib import Path
import subprocess
import time


def success_receipt(argv,**kwargs):
    path=Path(argv[argv.index('--receipt')+1]);attempt=argv[argv.index('--attempt')+1]
    key,message=argv[argv.index('--receipt')-2:argv.index('--receipt')]
    path.write_text(json.dumps(completion(key,message,attempt)))
    return subprocess.CompletedProcess(argv,0)


def completion(key,message,attempt='a'*32):
    return dict(attempt=attempt,key=key,message_sha256=hashlib.sha256(message.encode()).hexdigest(),status='success',completed_at=time.time())
