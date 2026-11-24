"""Durable, identity-bound claim and escalation delivery outcomes."""

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path


CLASSES = {"busy-lease", "stopped-incident", "capacity", "observation-failure"}
DELIVERY = {"pending", "delivered", "reconciled"}


def identity(pr, operation, incident):
    if not str(pr).isdigit() or int(pr) < 1:
        raise ValueError("positive PR required")
    if not operation or not incident:
        raise ValueError("operation and incident identity required")
    raw = f"{int(pr)}\0{operation}\0{incident}".encode()
    return hashlib.sha256(raw).hexdigest()


def path_for(state, pr, operation, incident):
    key = identity(pr, operation, incident)
    return Path(state) / "claim-outcomes" / f"{int(pr)}-{operation}-{key}.json"


def record(state, pr, operation, incident, *, outcome=None, delivery=None, stderr=""):
    target = path_for(state, pr, operation, incident)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        raise ValueError("symlink outcome record")
    previous = json.loads(target.read_bytes()) if target.exists() else {}
    if outcome is not None and outcome not in CLASSES:
        raise ValueError("invalid claim outcome")
    if delivery is not None and delivery not in DELIVERY:
        raise ValueError("invalid delivery outcome")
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


if __name__ == "__main__":
    _, state, pr, operation, incident, action, *rest = sys.argv
    if action == "record":
        result = record(state, pr, operation, incident,
                        outcome=rest[0] if rest and rest[0] != "-" else None,
                        delivery=rest[1] if len(rest) > 1 and rest[1] != "-" else None,
                        stderr=rest[2] if len(rest) > 2 else "")
        print(json.dumps(result, sort_keys=True))
    elif action == "pending":
        print(json.dumps(pending(state), sort_keys=True))
    else:
        raise SystemExit("unknown claim outcome action")
