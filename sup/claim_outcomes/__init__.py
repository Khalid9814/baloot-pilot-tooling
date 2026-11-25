"""Durable, identity-bound claim and escalation delivery outcomes."""

import fcntl
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path


CLASSES = {"busy-lease", "held-lease", "stopped-incident", "observation-failure"}
DELIVERY = {"pending", "delivered", "reconciled"}


def identity(pr, operation, incident):
    if not str(pr).isdigit() or int(pr) < 1:
        raise ValueError("positive PR required")
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", operation) or not incident:
        raise ValueError("operation and incident identity required")
    raw = f"{int(pr)}\0{operation}\0{incident}".encode()
    return hashlib.sha256(raw).hexdigest()


def path_for(state, pr, operation, incident):
    key = identity(pr, operation, incident)
    return Path(state) / "claim-outcomes" / f"{int(pr)}-{operation}-{key}.json"


@contextmanager
def outcome_record_lock(state):
    path = Path(state) / ".claim-outcomes.mutex"
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError("regular outcome lock required")
        with os.fdopen(descriptor, "a") as lock:
            descriptor = -1
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield lock
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def record(state, pr, operation, incident, *, outcome=None, delivery=None, stderr=""):
    target = path_for(state, pr, operation, incident)
    target.parent.mkdir(parents=True, exist_ok=True)
    if outcome is not None and outcome not in CLASSES:
        raise ValueError("invalid claim outcome")
    if delivery is not None and delivery not in DELIVERY:
        raise ValueError("invalid delivery outcome")
    # Lock order is lifecycle/claim mutexes before this lock when nested.
    # Outcome updates never acquire either lifecycle or claim mutex.
    with outcome_record_lock(state):
        if target.is_symlink():
            raise ValueError("symlink outcome record")
        previous = json.loads(target.read_bytes()) if target.exists() else {}
        row = dict(previous)
        row.update(pr=int(pr), operation=operation, incident=incident,
                   identity=identity(pr, operation, incident))
        if outcome is not None:
            row["outcome"] = outcome
        if delivery is not None:
            row["delivery"] = delivery
        if stderr:
            row["stderr"] = str(stderr)[-2048:]
        elif "stderr" not in row:
            row["stderr"] = ""
        fd, temporary = tempfile.mkstemp(dir=target.parent, prefix="." + target.name)
        try:
            with os.fdopen(fd, "w") as stream:
                json.dump(row, stream, sort_keys=True)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
            directory = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return row


def pending(state):
    root = Path(state) / "claim-outcomes"
    if not root.is_dir():
        return []
    rows = []
    for target in sorted(root.glob("*.json")):
        if target.is_symlink():
            continue
        row = json.loads(target.read_bytes())
        if row.get("delivery") == "pending":
            rows.append(row)
    return rows


def resolve_pending(state, pr, operation):
    rows = pending(state)
    return [record(state, pr, operation, row["incident"], delivery="reconciled")
            for row in rows if row.get("pr") == int(pr) and row.get("operation") == operation]


def reconcile(state):
    changed = []
    for row in pending(state):
        pr = row["pr"]
        operation = row["operation"]
        incident = row["incident"]
        target = path_for(state, pr, operation, incident)
        if operation == "claim":
            lease = Path(state) / f"claimlock-{pr}"
            if not lease.exists() and not lease.is_symlink():
                changed.append(record(state, pr, operation, incident, delivery="reconciled"))
        elif operation == "mirror":
            marker = Path(state) / f"ESCALATE-{pr}"
            if marker.is_file() and hashlib.sha256(marker.read_bytes()).hexdigest() == incident:
                changed.append(record(state, pr, operation, incident, delivery="delivered"))
        elif operation == "wake":
            for receipt_path in sorted(target.parent.glob(target.name + ".receipt-*")):
                if receipt_path.is_symlink():
                    continue
                try:
                    receipt = json.loads(receipt_path.read_bytes())
                except (OSError, ValueError):
                    continue
                attempt = receipt_path.name.rsplit(".receipt-", 1)[-1]
                if receipt.get("attempt") != attempt:
                    continue
                if receipt.get("status") == "success":
                    changed.append(record(state, pr, operation, incident, delivery="delivered"))
                    break
                if receipt.get("status") in ("failure", "uncertain"):
                    message = f"wake notifier terminal status: {receipt['status']}"
                    changed.append(record(state, pr, operation, incident,
                                          outcome="observation-failure", stderr=message))
    return changed


if __name__ == "__main__":
    if sys.argv[-1:] == ["reconcile"]:
        print(json.dumps(reconcile(sys.argv[1]), sort_keys=True))
        raise SystemExit(0)
    _, state, pr, operation, incident, action, *rest = sys.argv
    if action == "record":
        stderr = sys.stdin.read() if len(rest) > 2 and rest[2] == "--stderr-stdin" else (
            rest[2] if len(rest) > 2 else ""
        )
        result = record(state, pr, operation, incident,
                        outcome=rest[0] if rest and rest[0] != "-" else None,
                        delivery=rest[1] if len(rest) > 1 and rest[1] != "-" else None,
                        stderr=stderr)
        print(json.dumps(result, sort_keys=True))
    elif action == "pending":
        print(json.dumps(pending(state), sort_keys=True))
    elif action == "resolve":
        print(json.dumps(resolve_pending(state, pr, operation), sort_keys=True))
    elif action == "path":
        print(path_for(state, pr, operation, incident))
    else:
        raise SystemExit("unknown claim outcome action")
