"""Admit an entire lane through the existing heavy observer and verify its lease."""
import fcntl
import json
import os
import pickle
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'devtools'))
from heavy_slots import SlotLease, SlotRefused
from lane_workflow import LaneError

LOCK_PREFIX = "/tmp/baloot-heavy-"


def require_admission():
    """Verify a live, locked ancestor (or namespace runner's own reference)."""
    token = os.environ.get('HEAVY_SLOT_TOKEN')
    receipt = os.environ.get('BALOOT_HEAVY_RECEIPT')
    if not token or not receipt:
        raise LaneError('localci requires verified heavy.sh admission before lane execution or install')
    try:
        receipt = str(Path(receipt).resolve())
        lease = SlotLease(LOCK_PREFIX, Path(receipt).parent)
        for slot, path in enumerate(lease.paths, 1):
            fd = lease.open(path)
            try:
                owner = lease.read(fd)
                for record in lease.candidates(owner, slot, token):
                    if not record or record.get('token') != token:
                        continue
                    lease.verify_header(owner, slot)
                    if (record.get('group_token', record.get('token')) != owner['token']
                            or record.get('receipt') != receipt):
                        raise SlotRefused('slot credential and receipt do not match')
                    if not lease.verify(record, fd, slot):
                        raise SlotRefused('slot holder is not this process or an ancestor')
                    fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
                    if lease.read(fd) != owner or not lease.verify(record, fd, slot):
                        raise SlotRefused('slot changed while verifying admission')
                    return {'slot': slot, 'receipt': receipt}
            finally:
                os.close(fd)
        raise SlotRefused('no matching live slot credential')
    except (OSError, ValueError, IndexError, KeyError, SlotRefused) as exc:
        raise LaneError(f'localci requires verified heavy.sh admission: {exc}') from exc


def _failure(reason, code=76, admission=None):
    return dict(status='FAIL', exit_code=code, classification='RUNNER', reason=reason,
                steps=[], heavy_admission=admission)


def run_admitted_lane(lane, worktree, head, heavy, forced):
    """Queue one lane; its worker owns the slot from install through cleanup."""
    with tempfile.TemporaryDirectory(prefix='localci-admission-') as directory:
        root = Path(directory)
        arguments, output = root / 'lane.pickle', root / 'result.json'
        arguments.write_bytes(pickle.dumps((lane, worktree, head, heavy, forced)))
        command = [str(heavy), 'submit', sys.executable, '-B',
                   str(Path(__file__).resolve().with_name('lanes.py')),
                   '_lane', str(arguments), str(output)]
        submitted = subprocess.run(command, capture_output=True, text=True)
        match = re.search(r'^job_id=([A-Za-z0-9._-]+)$', submitted.stdout, re.MULTILINE)
        if submitted.returncode or not match:
            return _failure(f'heavy.sh submission failed: {submitted.stderr.strip()} {submitted.stdout.strip()}')
        job_id = match.group(1)
        print(f'[localci] lane {lane.lane_id} heavy job {job_id}', flush=True)
        waited = subprocess.run([str(heavy), 'wait', job_id])
        job_root = Path(os.environ.get('BALOOT_HEAVY_JOB_DIR', '/tmp/baloot-heavy-jobs'))
        receipt_path = (job_root / f'job-{job_id}' / 'receipt.json').resolve()
        admission = {'job_id': job_id, 'receipt': str(receipt_path)}
        try:
            receipt = json.loads(receipt_path.read_text())
            admission.update({key: receipt.get(key) for key in
                              ('validity', 'slot', 'slot_ownership', 'qualify', 'raw_exit_code', 'exit_code')})
            if (receipt.get('job_id') != job_id or receipt.get('validity') != 'VALID'
                    or receipt.get('slot_ownership', {}).get('mode') not in ('acquired', 'inherited')):
                return _failure('heavy.sh admission receipt is missing or invalid', waited.returncode or 76, admission)
            if waited.returncode in (75, 76):
                return _failure('heavy.sh reported invalid admission evidence', waited.returncode, admission)
            result = json.loads(output.read_text())
            if result.pop('_heavy_receipt', None) != str(receipt_path):
                return _failure('lane worker receipt does not match heavy.sh receipt', 76, admission)
            if (receipt.get('raw_exit_code') != (result.get('exit_code') or 0)
                    or receipt.get('exit_code') != waited.returncode):
                return _failure('lane and heavy.sh exit codes do not match', waited.returncode or 76, admission)
            result['heavy_admission'] = admission
            return result
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            return _failure(f'could not read heavy.sh admission or lane result: {exc}',
                            waited.returncode or 76, admission)


def lane_worker(arguments, output):
    require_admission()
    from lane_execute import _execute_lane
    lane, worktree, head, heavy, forced = pickle.loads(Path(arguments).read_bytes())
    result = _execute_lane(lane, worktree, head, Path(__file__).with_name('pgcluster.py'), heavy, forced)
    result['_heavy_receipt'] = str(Path(os.environ['BALOOT_HEAVY_RECEIPT']).resolve())
    Path(output).write_text(json.dumps(result))
    return result.get('exit_code') or 0
