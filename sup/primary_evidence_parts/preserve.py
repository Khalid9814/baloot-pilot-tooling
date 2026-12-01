"""Preserve receipt-matched primary evidence before a credit re-gate."""
import hashlib
import json
from pathlib import Path

from repair_lifecycle.records import read
from primary_evidence_parts.evidence import TRANSCRIPT_LIMIT, publish
from primary_evidence import verify_bytes


def preserve_original(state, pr, receipts):
    """Archive a verified evidence pair when it matches a pending receipt."""
    path = Path(state) / f'evidence-{pr}.md'
    transcript = read(path, TRANSCRIPT_LIMIT)
    sidecar_path = Path(str(path) + '.identity.json')
    sidecar = read(sidecar_path, 4096)
    if transcript is None or sidecar is None:
        return None
    transcript_digest = hashlib.sha256(transcript).hexdigest()
    identity_digest = hashlib.sha256(sidecar).hexdigest()
    if not any(
        receipt.get('before', {}).get('sha256') == transcript_digest and
        receipt.get('before', {}).get('identity') == identity_digest
        for receipt in receipts
    ):
        return None
    try:
        identity = json.loads(sidecar.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError('original identity sidecar unreadable') from error
    if not isinstance(identity, dict):
        raise ValueError('original identity sidecar unreadable')
    head = identity.get('head')
    run = identity.get('run')
    verify_bytes(path, pr, head, transcript, sidecar)
    return publish(state, pr, head, run, transcript, claim_locked=True)
