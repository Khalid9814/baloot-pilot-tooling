"""Durable, identity-bound claim and escalation delivery outcomes."""

import argparse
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



if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("state")
    parser.add_argument("pr")
    parser.add_argument("operation")
    parser.add_argument("incident")
    parser.add_argument("action", choices=("record", "resolve"))
    parser.add_argument("outcome", nargs="?")
    parser.add_argument("delivery", nargs="?")
    parser.add_argument("diagnostic", nargs="?")
    parser.add_argument("--stderr-stdin", action="store_true")
    args = parser.parse_args()
    if args.action == "record":
        stderr = sys.stdin.read() if args.stderr_stdin else args.diagnostic or ""
        result = record(args.state, args.pr, args.operation, args.incident,
                        outcome=args.outcome if args.outcome != "-" else None,
                        delivery=args.delivery if args.delivery != "-" else None,
                        stderr=stderr)
        print(json.dumps(result, sort_keys=True))
    elif args.action == "resolve":
        print(json.dumps(resolve_pending(args.state, args.pr, args.operation), sort_keys=True))
