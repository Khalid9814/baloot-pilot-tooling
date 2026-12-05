"""Durable, identity-bound claim and escalation delivery outcomes."""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import stat
import sys
import uuid
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError

CLASSES = {"busy-lease", "held-lease", "stopped-incident", "observation-failure"}
DELIVERY = {"pending", "delivered", "reconciled"}
SCHEMA = {
    "type": "object",
    "required": ["pr", "operation", "incident", "identity"],
    "properties": {
        "pr": {"type": "integer", "minimum": 1},
        "operation": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,31}$"},
        "incident": {"type": "string", "minLength": 1},
        "identity": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
        "outcome": {"enum": sorted(CLASSES)},
        "delivery": {"enum": sorted(DELIVERY)},
        "stderr": {"type": "string", "maxLength": 2048},
        "wake_attempt": {"type": ["string", "null"], "pattern": "^[0-9a-f]{32}$"},
        "wake_key": {"type": ["string", "null"], "maxLength": 256},
        "wake_message_sha256": {"type": ["string", "null"], "pattern": "^[0-9a-f]{64}$"},
    },
    "additionalProperties": False,
}
VALIDATOR = Draft202012Validator(SCHEMA)
RECEIPT_SCHEMA = {
    "type": "object",
    "required": ["attempt", "key", "message_sha256", "status", "completed_at"],
    "properties": {
        "attempt": {"type": "string", "pattern": "^[0-9a-f]{32}$"},
        "key": {"type": "string", "maxLength": 256},
        "message_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
        "status": {"enum": ["success", "uncertain", "failure"]},
        "completed_at": {"type": ["number", "string"]},
    },
    "additionalProperties": False,
}
RECEIPT_VALIDATOR = Draft202012Validator(RECEIPT_SCHEMA)


def identity(pr, operation, incident):
    if not str(pr).isdigit() or int(pr) < 1:
        raise ValueError("positive PR required")
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", operation) or not incident:
        raise ValueError("operation and incident identity required")
    raw = f"{int(pr)}\0{operation}\0{incident}".encode()
    return hashlib.sha256(raw).hexdigest()


def path_for(state):
    return Path(state) / "claim-outcomes.sqlite3"


def _connect(state):
    if not Path(state).is_absolute():
        raise ValueError("absolute state path required")
    path = path_for(state)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=30)
    connection.execute("PRAGMA busy_timeout=30000")
    return connection


def _pairs(pairs):
    row = {}
    for key, value in pairs:
        if key in row:
            raise ValueError("duplicate legacy JSON key")
        row[key] = value
    return row


def _legacy(state):
    root = Path(state) / "claim-outcomes"
    if not root.exists():
        return []
    rows = []
    for source in sorted(root.glob("*.json")):
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        try:
            fd = os.open(source, flags)
        except FileNotFoundError:
            continue
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError("regular legacy outcome required")
            with os.fdopen(fd, "r") as stream:
                fd = -1
                row = json.loads(stream.read(), object_pairs_hook=_pairs)
        finally:
            if fd >= 0:
                os.close(fd)
        VALIDATOR.validate(row)
        if row["identity"] != identity(row["pr"], row["operation"], row["incident"]):
            raise ValueError("legacy outcome identity mismatch")
        rows.append((source, row))
    identities = set()
    for _, row in rows:
        key = (row["pr"], row["operation"], row["incident"])
        if key in identities:
            raise ValueError("conflicting legacy outcome identity")
        identities.add(key)
    return rows


def _initialize(state):
    connection = _connect(state)
    imported_sources = []
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS outcomes ("
            "pr INTEGER NOT NULL, operation TEXT NOT NULL, incident TEXT NOT NULL, "
            "outcome TEXT, delivery TEXT, stderr TEXT, "
            "updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, "
            "PRIMARY KEY (pr, operation, incident))"
        )
        columns = {row[1] for row in connection.execute("PRAGMA table_info(outcomes)")}
        for name in ("wake_attempt", "wake_key", "wake_message_sha256"):
            if name not in columns:
                connection.execute(f"ALTER TABLE outcomes ADD COLUMN {name} TEXT")
        connection.execute("CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        imported = connection.execute("SELECT value FROM metadata WHERE key='legacy_import_v1'").fetchone()
        sources = _legacy(state)
        if imported is None:
            for source, row in sources:
                connection.execute(
                    "INSERT INTO outcomes (pr,operation,incident,outcome,delivery,stderr) VALUES (?,?,?,?,?,?)",
                    (row["pr"], row["operation"], row["incident"], row.get("outcome"),
                     row.get("delivery"), row.get("stderr", "")),
                )
                imported_sources.append(source)
            connection.execute("INSERT INTO metadata(key,value) VALUES('legacy_import_v1','done')")
        else:
            for source, row in sources:
                existing = connection.execute(
                    "SELECT outcome,delivery,stderr FROM outcomes WHERE pr=? AND operation=? AND incident=?",
                    (row["pr"], row["operation"], row["incident"]),
                ).fetchone()
                values = (row.get("outcome"), row.get("delivery"), row.get("stderr", ""))
                if existing is not None and existing != values:
                    raise ValueError("conflicting legacy outcome identity")
                if existing == values:
                    imported_sources.append(source)
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()
    for source in imported_sources:
        source.unlink(missing_ok=True)


def record(state, pr, operation, incident, *, outcome=None, delivery=None, stderr=""):
    key = identity(pr, operation, incident)
    if outcome is not None and outcome not in CLASSES:
        raise ValueError("invalid claim outcome")
    if delivery is not None and delivery not in DELIVERY:
        raise ValueError("invalid delivery outcome")
    _initialize(state)
    connection = _connect(state)
    try:
        connection.execute("BEGIN IMMEDIATE")
        previous = connection.execute(
            "SELECT outcome,delivery,stderr FROM outcomes WHERE pr=? AND operation=? AND incident=?",
            (int(pr), operation, incident),
        ).fetchone()
        old = previous or (None, None, "")
        row = {"pr": int(pr), "operation": operation, "incident": incident, "identity": key}
        merged_outcome = outcome if outcome is not None else old[0]
        merged_delivery = delivery if delivery is not None else old[1]
        merged_stderr = str(stderr)[-2048:] if stderr else old[2] or ""
        if merged_outcome is not None:
            row["outcome"] = merged_outcome
        if merged_delivery is not None:
            row["delivery"] = merged_delivery
        row["stderr"] = merged_stderr
        VALIDATOR.validate(row)
        connection.execute(
            "INSERT INTO outcomes(pr,operation,incident,outcome,delivery,stderr) "
            "VALUES(?,?,?,?,?,?) ON CONFLICT(pr,operation,incident) DO UPDATE SET "
            "outcome=excluded.outcome,delivery=excluded.delivery,stderr=excluded.stderr, "
            "updated_at=CASE WHEN ? THEN strftime('%Y-%m-%d %H:%M:%f', "
            "(SELECT MAX(updated_at) FROM outcomes WHERE operation='wake'), '+1 second') "
            "ELSE CURRENT_TIMESTAMP END",
            (int(pr), operation, incident, merged_outcome, merged_delivery, merged_stderr,
             operation == "wake" and merged_delivery == "pending"),
        )
        connection.commit()
        return row
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def pending(state):
    _initialize(state)
    connection = _connect(state)
    try:
        rows = connection.execute(
            "SELECT pr,operation,incident,outcome,delivery,stderr "
            "FROM outcomes WHERE delivery='pending'"
        ).fetchall()
    finally:
        connection.close()
    result = []
    for pr, operation, incident, outcome, delivery, stderr in rows:
        row = {"pr": pr, "operation": operation, "incident": incident, "identity": identity(pr, operation, incident)}
        for name, value in (("outcome", outcome), ("delivery", delivery), ("stderr", stderr)):
            if value is not None:
                row[name] = value
        result.append(row)
    return result


def resolve_pending(state, pr, operation):
    rows = pending(state)
    return [record(state, pr, operation, row["incident"], delivery="reconciled")
            for row in rows if row.get("pr") == int(pr) and row.get("operation") == operation]

def _wake_row(row):
    return {"pr": row[0], "operation": row[1], "incident": row[2],
            "identity": identity(row[0], row[1], row[2]), "delivery": row[3],
            "wake_attempt": row[4], "wake_key": row[5], "wake_message_sha256": row[6],
            "stderr": row[7] or ""}

def wake_begin(state, pr, operation, incident, key, message):
    key_id = identity(pr, operation, incident)
    if operation != "wake" or not key:
        raise ValueError("invalid wake identity")
    digest = hashlib.sha256(message.encode()).hexdigest()
    _initialize(state)
    connection = _connect(state)
    try:
        connection.execute("BEGIN IMMEDIATE")
        old = connection.execute(
            "SELECT delivery,wake_attempt,wake_key,wake_message_sha256 FROM outcomes "
            "WHERE pr=? AND operation=? AND incident=?", (int(pr), operation, incident)
        ).fetchone()
        attempt = old[1] if old and old[1] else uuid.uuid4().hex
        if old and old[1] and (old[2] != key or old[3] != digest):
            raise ValueError("wake identity already bound")
        delivery = old[0] if old and old[0] else "pending"
        VALIDATOR.validate({
            "pr": int(pr), "operation": operation, "incident": incident, "identity": key_id,
            "delivery": delivery, "stderr": "", "wake_attempt": attempt, "wake_key": key,
            "wake_message_sha256": digest,
        })
        connection.execute(
            "INSERT INTO outcomes(pr,operation,incident,delivery,stderr,wake_attempt,wake_key,wake_message_sha256) "
            "VALUES(?,?,?,'pending','',?,?,?) ON CONFLICT(pr,operation,incident) DO UPDATE SET "
            "delivery=COALESCE(outcomes.delivery,excluded.delivery),"
            "wake_attempt=COALESCE(outcomes.wake_attempt,excluded.wake_attempt),"
            "wake_key=COALESCE(outcomes.wake_key,excluded.wake_key),"
            "wake_message_sha256=COALESCE(outcomes.wake_message_sha256,excluded.wake_message_sha256),"
            "updated_at=CURRENT_TIMESTAMP",
            (int(pr), operation, incident, attempt, key, digest),
        )
        connection.commit()
        return {"identity": key_id, "generation": key_id, "attempt": attempt, "key": key,
                "message_sha256": digest, "delivery": delivery}
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()

def pending_wakes(state):
    _initialize(state)
    connection = _connect(state)
    try:
        rows = connection.execute(
            "SELECT pr,operation,incident,delivery,wake_attempt,wake_key,wake_message_sha256,stderr,updated_at "
            "FROM outcomes WHERE operation='wake' AND delivery='pending' "
            "AND wake_attempt IS NOT NULL "
            "ORDER BY updated_at,pr,incident"
        ).fetchall()
    finally:
        connection.close()
    return [_wake_row(row) for row in rows]

def _receipt(raw, generation, attempt, key, digest):
    try:
        row = json.loads(raw, object_pairs_hook=_pairs)
        if not re.fullmatch(r"[0-9a-f]{64}", generation):
            return None
        RECEIPT_VALIDATOR.validate(row)
        if (row["attempt"] != attempt or row["key"] != key or
                row["message_sha256"] != digest):
            return None
        return row["status"]
    except (ValueError, TypeError, ValidationError):
        return None

def state_reconcile(state, receipt_root):
    if not Path(receipt_root).is_absolute():
        raise ValueError("absolute receipt root required")
    rows = pending_wakes(state)
    delivered = 0
    root = Path(receipt_root).resolve()
    for row in rows:
        path = root / f"{row['identity']}-{row['wake_attempt']}.json"
        if path.is_symlink():
            continue
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        status = _receipt(raw, row["identity"], row["wake_attempt"], row["wake_key"],
                          row["wake_message_sha256"])
        if status == "success":
            record(state, row["pr"], "wake", row["incident"], delivery="delivered")
            delivered += 1
        elif status == "failure":
            record(state, row["pr"], "wake", row["incident"], delivery="reconciled",
                   stderr="wake receipt failure")
        else:
            record(state, row["pr"], "wake", row["incident"], delivery="pending")
    return {"checked": len(rows), "delivered": delivered, "pending": len(pending_wakes(state))}

def mirror_check(state, pr, incident, remote):
    if not re.fullmatch(r"[0-9a-f]{64}", remote):
        raise ValueError("invalid remote digest")
    if not Path(state).is_absolute():
        raise ValueError("absolute state path required")
    marker = Path(state) / f"ESCALATE-{pr}"
    local = hashlib.sha256(marker.read_bytes()).hexdigest()
    identity(pr, "mirror", incident)
    return {"delivered": local == remote}

def _mirror_generation_module():
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root))
    from sup.claim_outcomes import mirror_generation
    return mirror_generation

def mirror_payload(marker, notes):
    helper = _mirror_generation_module()
    return helper.payload_paths(marker, notes)

def mirror_publish(state, pr, incident):
    helper = _mirror_generation_module()
    raw = sys.stdin.buffer.read(helper.FRAME_LIMIT + 1)
    return helper.publish(state, pr, incident, raw)

def mirror_receipt_check(raw, pr, incident, generation, marker_bytes, marker_sha256,
                         notes_bytes, notes_sha256):
    try:
        row = json.loads(raw, object_pairs_hook=_pairs)
        expected = {"pr": pr, "incident": incident, "generation": generation,
                    "marker_bytes": int(marker_bytes), "marker_sha256": marker_sha256,
                    "notes_bytes": None if notes_bytes == "null" else int(notes_bytes),
                    "notes_sha256": None if notes_sha256 == "null" else notes_sha256}
        return {"valid": isinstance(row, dict) and type(row.get("marker_bytes")) is int and
                (row.get("notes_bytes") is None or type(row.get("notes_bytes")) is int) and
                row == expected}
    except (ValueError, TypeError):
        return {"valid": False}

def _parser():
    class CommandParser(argparse.ArgumentParser):
        def error(self, message):
            raise ValueError(message)
    parser = CommandParser()
    commands = parser.add_subparsers(dest="verb")
    definitions = {
        "new-incident": ((), (), uuid.uuid4),
        "mirror-check": (("state", "pr", "incident", "remote_sha256"), (), mirror_check),
        "mirror-payload": (("marker", "notes"), (), mirror_payload),
        "mirror-publish": (("state", "pr", "incident"), (), mirror_publish),
        "mirror-receipt-check": (("pr", "incident", "generation", "marker_bytes",
                                  "marker_sha256", "notes_bytes", "notes_sha256"),
                                 ("--stdin",), mirror_receipt_check),
        "wake-begin": (("state", "pr", "operation", "incident", "key", "message"), (), wake_begin),
        "pending-wakes": (("state",), (), pending_wakes),
        "wake-check": (("generation", "attempt", "key", "message_sha256"), ("--stdin",), _receipt),
        "state-reconcile": (("state", "receipt_root"), (), state_reconcile),
    }
    for name, (arguments, options, handler) in definitions.items():
        command = commands.add_parser(name)
        for argument in arguments:
            command.add_argument(argument)
        for option in options:
            command.add_argument(option, action="store_true", required=option == "--stdin")
        command.set_defaults(handler=handler, arguments=arguments)
    return parser

def _run_new_cli():
    parser = _parser()
    try:
        args, remaining = parser.parse_known_args()
    except ValueError:
        return False
    if args.verb is None:
        return False
    try:
        if remaining:
            parser.error("unrecognized arguments: " + " ".join(remaining))
        values = [getattr(args, name) for name in args.arguments]
        if args.verb == "wake-check":
            values.insert(0, sys.stdin.read())
        if args.verb == "mirror-payload":
            result = args.handler(args.marker, args.notes)
        elif args.verb == "mirror-publish":
            result = args.handler(*values)
        elif args.verb == "mirror-receipt-check":
            result = args.handler(sys.stdin.read(), *values)
        else:
            result = args.handler(*values)
        status = 0
        if args.verb == "mirror-payload":
            sys.stdout.buffer.write(result)
            return True
        if args.verb == "wake-check":
            if result is None:
                output = json.dumps({"valid": False})
                status = 1
            else:
                output = json.dumps({"valid": True, "status": result}, sort_keys=True)
        elif args.verb == "new-incident":
            output = json.dumps(result.hex)
        else:
            output = json.dumps(result, sort_keys=True)
        print(output)
        if status:
            raise SystemExit(status)
    except SystemExit:
        raise
    except Exception as error:
        print(json.dumps({"error": str(error)[:256]}), file=sys.stderr)
        raise SystemExit(2)
    return True

if __name__ == "__main__":
    if _run_new_cli():
        raise SystemExit(0)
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
                        delivery=args.delivery if args.delivery != "-" else None, stderr=stderr)
        print(json.dumps(result, sort_keys=True))
    elif args.action == "resolve":
        print(json.dumps(resolve_pending(args.state, args.pr, args.operation), sort_keys=True))
