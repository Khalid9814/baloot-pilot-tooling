"""Immutable, pair-bound escalation mirror generations."""

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
import sys
from . import _pairs

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "sup"))
from sup.scope_production.storage import atomic, immutable, read_regular, regular_directory

MEMBER_LIMIT = 262144
FRAME_LIMIT = 524296
ABSENT = 0xFFFFFFFF
HEADER = struct.Struct(">II")


def _fail(message):
    raise ValueError(message)


def _pr(value):
    if not re.fullmatch(r"[1-9][0-9]*", str(value)):
        _fail("mirror generation manifest schema is invalid")
    return str(int(value))


def _read(path, limit, missing=False):
    path = Path(path)
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        if missing:
            return None
        _fail("mirror generation input is missing")
    except OSError:
        _fail("mirror generation input is not a regular file")
    if not stat.S_ISREG(metadata.st_mode):
        _fail("mirror generation input is not a regular file")
    if metadata.st_size > limit:
        _fail("mirror generation input exceeds byte limit")
    try:
        return read_regular(path, limit)
    except FileNotFoundError:
        if missing:
            return None
        _fail("mirror generation input is missing")
    except (OSError, ValueError) as error:
        message = str(error)
        if "exceeds" in message or "budget" in message:
            _fail("mirror generation input exceeds byte limit")
        _fail("mirror generation input is not a regular file")


def capture(marker, notes=None):
    marker_raw = _read(marker, MEMBER_LIMIT)
    notes_raw = _read(notes, MEMBER_LIMIT) if notes else None
    if notes_raw == b"":
        notes_raw = None
    return frame(marker_raw, notes_raw)


def payload_paths(marker, notes=None):
    marker_raw = _read(marker, MEMBER_LIMIT)
    notes_raw = _read(notes, MEMBER_LIMIT) if notes and notes != "-" else None
    if notes_raw == b"":
        notes_raw = None
    return frame(marker_raw, notes_raw)


def receipt_values(pr, incident, raw):
    marker, notes = decode_frame(raw)
    return (_identity(_pr(pr), incident, marker, notes), str(len(marker)), _digest(marker),
            "null" if notes is None else str(len(notes)),
            "null" if notes is None else _digest(notes))


def frame(marker, notes=None):
    marker = bytes(marker)
    notes = None if notes is None else bytes(notes)
    if not marker or (notes == b""):
        _fail("mirror generation frame is malformed")
    if len(marker) > MEMBER_LIMIT or (notes is not None and len(notes) > MEMBER_LIMIT):
        _fail("mirror generation input exceeds byte limit")
    result = HEADER.pack(len(marker), ABSENT if notes is None else len(notes)) + marker
    if notes is not None:
        result += notes
    if len(result) > FRAME_LIMIT:
        _fail("mirror generation frame exceeds byte limit")
    return result


def decode_frame(raw):
    if len(raw) > FRAME_LIMIT:
        _fail("mirror generation frame exceeds byte limit")
    if len(raw) < HEADER.size:
        _fail("mirror generation frame is malformed")
    marker_size, notes_size = HEADER.unpack(raw[:HEADER.size])
    if marker_size == 0 or notes_size == 0:
        _fail("mirror generation frame is malformed")
    if marker_size > MEMBER_LIMIT or (notes_size != ABSENT and notes_size > MEMBER_LIMIT):
        _fail("mirror generation input exceeds byte limit")
    expected = HEADER.size + marker_size + (0 if notes_size == ABSENT else notes_size)
    if len(raw) != expected:
        _fail("mirror generation frame is malformed")
    marker = raw[HEADER.size:HEADER.size + marker_size]
    notes = None if notes_size == ABSENT else raw[HEADER.size + marker_size:]
    return marker, notes


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _identity(pr, incident, marker, notes):
    body = {"pr": pr, "incident": incident, "marker_bytes": len(marker),
            "marker_sha256": _digest(marker), "notes_bytes": len(notes) if notes is not None else None,
            "notes_sha256": _digest(notes) if notes is not None else None}
    return _digest(json.dumps(body, sort_keys=True, separators=(",", ":")).encode())


def _json(raw, kind):
    if len(raw) > MEMBER_LIMIT:
        _fail("mirror generation manifest exceeds byte limit")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        _fail("mirror generation manifest is not UTF-8")
    if text.startswith("\ufeff"):
        _fail("mirror generation manifest is invalid JSON")

    depth = 0
    quoted = False
    escaped = False
    for byte in raw:
        char = chr(byte)
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in "[{":
            depth += 1
            if depth > 64:
                _fail("mirror generation manifest nesting limit exceeded")
        elif char in "]}":
            depth -= 1

    try:
        value = json.loads(text, object_pairs_hook=_pairs,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError("constant")))
    except (ValueError, json.JSONDecodeError):
        _fail("mirror generation manifest is invalid JSON")
    if not isinstance(value, dict):
        _fail("mirror generation manifest root is not an object")
    return value


def _schema(value, fields):
    if set(value) != set(fields):
        _fail("mirror generation manifest schema is invalid")


def _state(state):
    path = Path(state)
    if not path.is_absolute():
        _fail("mirror generation manifest schema is invalid")
    return path


def _manifest(state, pr, generation):
    root = state / "mirror-generations" / pr / "generations" / generation
    raw = _read(root / "manifest.json", MEMBER_LIMIT)
    value = _json(raw, "manifest")
    for name in ("marker_path", "notes_path"):
        if name in value:
            expected = "ESCALATE-" + pr if name == "marker_path" else "repair-notes-" + pr + ".md"
            if value[name] != expected:
                _fail("mirror generation member path is invalid")
    _schema(value, ("pr", "incident", "generation", "marker_bytes", "marker_sha256",
                    "notes_bytes", "notes_sha256"))
    if value["pr"] != pr or value["generation"] != generation:
        _fail("mirror generation manifest schema is invalid")
    if not isinstance(value["incident"], str) or not value["incident"]:
        _fail("mirror generation manifest schema is invalid")
    for size, digest in ((value["marker_bytes"], value["marker_sha256"]),
                         (value["notes_bytes"], value["notes_sha256"])):
        if size is None and digest is None:
            continue
        if (not isinstance(size, int) or isinstance(size, bool) or size < 1 or size > MEMBER_LIMIT or
                not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
            _fail("mirror generation manifest schema is invalid")
    return value, root


def read_generation(state, pr):
    state = _state(state)
    pr = _pr(pr)
    pointer_path = state / "mirror-generations" / pr / "current.json"
    pointer_raw = _read(pointer_path, MEMBER_LIMIT, missing=True)
    if pointer_raw is None:
        return None
    pointer = _json(pointer_raw, "manifest")
    _schema(pointer, ("pr", "generation"))
    generation = pointer["generation"]
    if pointer["pr"] != pr or not isinstance(generation, str) or not re.fullmatch(r"[0-9a-f]{64}", generation):
        _fail("mirror generation manifest schema is invalid")
    manifest, root = _manifest(state, pr, generation)
    marker_path = root / ("ESCALATE-" + pr)
    marker = _read(marker_path, MEMBER_LIMIT)
    notes = None
    if manifest["notes_bytes"] is not None:
        notes = _read(root / ("repair-notes-" + pr + ".md"), MEMBER_LIMIT)
    if (len(marker) != manifest["marker_bytes"] or _digest(marker) != manifest["marker_sha256"] or
            (notes is not None and (len(notes) != manifest["notes_bytes"] or
                                    _digest(notes) != manifest["notes_sha256"]))):
        _fail("mirror generation member missing or digest mismatch")
    if _identity(pr, manifest["incident"], marker, notes) != generation:
        _fail("mirror generation member missing or digest mismatch")
    return {"pr": pr, "incident": manifest["incident"], "generation": generation,
            "marker": marker, "notes": notes, "marker_bytes": len(marker),
            "marker_sha256": _digest(marker), "notes_bytes": len(notes) if notes is not None else None,
            "notes_sha256": _digest(notes) if notes is not None else None}


def publish(state, pr, incident, raw):
    state = _state(state)
    pr = _pr(pr)
    marker, notes = decode_frame(raw)
    if not isinstance(incident, str) or not incident:
        _fail("mirror generation manifest schema is invalid")
    generation = _identity(pr, incident, marker, notes)
    root = state / "mirror-generations" / pr / "generations" / generation
    try:
        regular_directory(root)
        manifest = {"pr": pr, "incident": incident, "generation": generation,
                    "marker_bytes": len(marker), "marker_sha256": _digest(marker),
                    "notes_bytes": len(notes) if notes is not None else None,
                    "notes_sha256": _digest(notes) if notes is not None else None}
        immutable(root / ("ESCALATE-" + pr), marker)
        if notes is not None:
            immutable(root / ("repair-notes-" + pr + ".md"), notes)
        manifest_raw = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
        immutable(root / "manifest.json", manifest_raw)
        pointer = json.dumps({"pr": pr, "generation": generation}, sort_keys=True,
                             separators=(",", ":")).encode()
        pointer_path = state / "mirror-generations" / pr / "current.json"
        try:
            atomic(pointer_path, pointer)
        except Exception:
            _fail("mirror generation pointer replace failed")
        if notes is not None:
            try:
                atomic(state / ("repair-notes-" + pr + ".md"), notes)
            except Exception:
                _fail("mirror generation storage write refused")
        try:
            atomic(state / ("ESCALATE-" + pr), marker)
        except Exception:
            _fail("mirror generation storage write refused")
    except ValueError as error:
        if str(error).startswith("mirror generation"):
            raise
        _fail("mirror generation storage write refused")
    except OSError:
        _fail("mirror generation storage write refused")
    return {"pr": pr, "incident": incident, "generation": generation,
            "marker_bytes": len(marker), "marker_sha256": _digest(marker),
            "notes_bytes": len(notes) if notes is not None else None,
            "notes_sha256": _digest(notes) if notes is not None else None}


def generation_id(pr, incident, marker_path, notes_path=None):
    pr = _pr(pr)
    marker = _read(marker_path, MEMBER_LIMIT)
    notes = _read(notes_path, MEMBER_LIMIT) if notes_path and notes_path != "-" else None
    if notes == b"":
        notes = None
    return _identity(pr, incident, marker, notes)
