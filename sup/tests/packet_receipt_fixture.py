"""Produce bound scope receipts with the production serializer, offline."""
import hashlib
from pathlib import Path
import shutil
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from packet_receipt import encode
from packet_scope import parse_expected


def write_receipt(state, packet, packet_hash=None):
    text=Path(packet).read_text()
    packet_hash=packet_hash or hashlib.sha256(Path(packet).read_bytes()).hexdigest()
    target=Path(state)/'packet-ok'/packet_hash
    target.parent.mkdir(parents=True,exist_ok=True)
    paths,bad=parse_expected(text.splitlines())
    report=dict(version=2,complete=True,blockers=[],verdict='SCOPE_OK',expected_files=sorted(paths or []),gaps=[],notes=[])
    try:raw=encode(packet_hash,text,'2026-11-12T00:00:00Z',report,'a'*40)
    except ValueError:
        # Invalid packet fixtures exercise a rejection before receipt admission.
        raw=b'invalid packet fixture: no admission proof\n'
    target.write_bytes(raw)
    return target


def install_helpers(sup):
    source=Path(__file__).resolve().parents[1]
    for name in ('packet_receipt.py','packet_dryrun_verdict.py','packet_scope.py','packet_fields.py',
                 'nochange_preflight.py','plan_inputs.py'):
        shutil.copyfile(source/name,Path(sup)/name)
    shutil.copytree(source/'repair_lifecycle',Path(sup)/'repair_lifecycle',dirs_exist_ok=True)
