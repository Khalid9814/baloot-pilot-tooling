"""Explicit terminal manifest for offline fixtures replacing expensive gate execution."""
import hashlib,json
from pathlib import Path

def document(head,log,mode='heavy',base=None,tree=None):
    raw=Path(log).read_bytes();digest=hashlib.sha256(raw).hexdigest()
    result=dict(index=0,command='offline fixture verification',state='EXIT',exit_code=0,output_sha256=digest)
    value=dict(schema=1,kind='execution',complete=True,head=head,base=base or head,tree=tree or head,mode='heavy',inventory=[result['command']],results=[result],exit_code=0)
    return dict(value,kind='publication',mode=mode,gate=value,log_sha256=digest)
def write(log,head,mode='heavy',output=None,base=None,tree=None):
    path=Path(output) if output else Path(str(log)+'.manifest.json');path.write_text(json.dumps(document(head,log,mode,base,tree),sort_keys=True)+'\n');return path
# Appended to fake gate programs that deliberately replace every expensive lane.
FAKE_GATE='''
import json,os,hashlib
from pathlib import Path
head='a'*40
result=dict(index=0,command='offline fixture gate command',state='EXIT',exit_code=0,output_sha256=hashlib.sha256(b'gate executed').hexdigest())
value=dict(schema=1,kind='execution',complete=True,head=head,base=head,tree=head,mode='heavy',inventory=[result['command']],results=[result],exit_code=0)
Path(os.environ['BALOOT_GATE_MANIFEST']).write_text(json.dumps(value))
'''
