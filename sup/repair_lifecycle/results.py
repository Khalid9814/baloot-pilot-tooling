"""Distinguish a waited, receipt-complete failed writer from an unknown effect."""
import hashlib
import json
from pathlib import Path
import re
from .records import read


def finished(log, offset, code):
    # A timeout/signal is never converted into refundable completion by prose.
    if type(code) is not int or code==124 or code>=128 or code<0:return False
    raw=read(log,64*1024*1024)
    if raw is None or type(offset) is not int or not 0<=offset<=len(raw):return False
    runs=re.findall(rb'^ISOLATION mode=(shadow|enforce|prove) run=(\S+) evidence=(\S+)$',raw[offset:],re.M)
    if not runs or runs[0][0] not in (b'enforce',b'prove'):return False
    mode,run,directory=runs[0];root=Path(directory.decode())
    receipt=json.loads(read(root/'receipt.json',256*1024) or b'null')
    if (not isinstance(receipt,dict) or receipt.get('mode')!=mode.decode() or
            receipt.get('run_id')!=run.decode() or receipt.get('launcher_complete') is not True or
            type(receipt.get('exit_code')) is not int or receipt['exit_code']!=code or
            not isinstance(receipt.get('files'),dict) or not receipt['files']):return False
    for name,expected in receipt['files'].items():
        if not isinstance(name,str) or Path(name).name!=name or name in ('.','..'):return False
        body=read(root/name,64*1024*1024)
        if body is None or hashlib.sha256(body).hexdigest()!=expected:return False
    return True
