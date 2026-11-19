"""Build deterministic, write-once ledgers for collected review sources."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

SCHEMA = "baloot-review-findings-ledger/v1"
KINDS = ("pre_review", "luna", "cloud_review", "codex_inline")
HEAD = re.compile(r"[0-9a-f]{40,64}")
_BADGE = re.compile(r"!\[P[0-3](?:\s+Badge)?\]\([^\n)]*img\.shields\.io/badge/P[0-3]-[^\n)]*\)", re.I)
_FINDING_SCHEMA = {"type": "array", "minItems": 1, "maxItems": 100,
                   "items": {"type": "object", "required": ["line", "reason"],
                             "properties": {"path": {"type": "string", "minLength": 1},
                                            "target": {"enum": ["file", "base-file", "deleted-file", "pr-body", "pr-title"]},
                                            "base": {"type": "string", "pattern": "^[0-9a-f]{40}$"},
                                            "line": {"type": "integer", "minimum": 1},
                                            "reason": {"type": "string", "pattern": r"\S"}},
                             "additionalProperties": False}}


class SchemaValidatorUnavailable(ValueError):
    """Structured cloud findings cannot be counted without schema validation."""


def parse_findings(raw, source_kind=None):
    """Count deterministic finding records represented by a review source."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError("malformed UTF-8 source") from error
    lines = text.splitlines()
    records = [line.removeprefix("REVIEW-FINDINGS: ") for line in lines
               if line.startswith("REVIEW-FINDINGS: ")]
    if "REVIEW-FINDINGS" in text and not records:
        raise ValueError("malformed structured findings")
    if records:
        if source_kind != "cloud_review" or len(records) != 1:
            raise ValueError("malformed structured findings")
        try:
            from jsonschema import Draft7Validator, ValidationError
        except ImportError as error:
            raise SchemaValidatorUnavailable("schema validator unavailable") from error
        try:
            findings = json.loads(records[0])
            Draft7Validator(_FINDING_SCHEMA).validate(findings)
        except (ValueError, TypeError, ValidationError) as error:
            raise ValueError("malformed structured findings") from error
        return len(findings)
    if source_kind == "cloud_review" and re.search(r"\bCHANGES(?: REQUESTED)?\b", text, re.I):
        raise ValueError("malformed response: missing REVIEW-FINDINGS")
    legacy = [bool(re.match(r"^\s*(?:#{1,6}\s*)?(?:P[0-3]\b|Finding\s+\d+\b|\d+[.)]\s+\[(?:P[0-3])\])", line, re.I))
              for line in lines]
    if source_kind == "codex_inline":
        badges = sum(len(_BADGE.findall(line)) for line in lines)
        if badges:
            return badges + sum(found for line, found in zip(lines, legacy) if not _BADGE.search(line))
    return sum(legacy)


def _row(run_id, head, kind, source_id, data, reason=None, component=None):
    if not isinstance(source_id, str) or not source_id.strip() or source_id == "sup/review-batch.sh":
        raise ValueError("source identity must be a stable source ID")
    if reason is not None:
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("pending source requires a reason")
        has_data = isinstance(data, bytes)
        parsed = 0
        if has_data:
            try:
                parsed = parse_findings(data, kind)
            except SchemaValidatorUnavailable:
                reason = "schema validator unavailable"
            except ValueError:
                reason = "malformed response: " + reason
        return {"run_id": run_id, "source_kind": kind, "source_id": source_id,
                "reviewed_head_sha": head, "status": "pending", "reason": reason,
                "records_fetched": int(has_data), "findings_parsed": parsed,
                "raw_sha256": hashlib.sha256(data).hexdigest() if has_data else None}
    if not isinstance(data, bytes):
        raise ValueError("available source requires exact raw bytes")
    try:
        findings = parse_findings(data, kind)
    except SchemaValidatorUnavailable:
        return _row(run_id, head, kind, source_id, data, "schema validator unavailable")
    except ValueError:
        return _row(run_id, head, kind, source_id, data, "malformed response")
    result = {"run_id": run_id, "source_kind": kind, "source_id": source_id,
              "reviewed_head_sha": head, "status": "complete", "reason": None,
              "records_fetched": 1, "findings_parsed": findings,
              "raw_sha256": hashlib.sha256(data).hexdigest()}
    if component is not None:
        result["component"] = component
    return result


def build_ledger(run_id, reviewed_head_sha, sources):
    """Validate source descriptors and return canonical ledger bytes."""
    if (not isinstance(run_id, str) or not run_id.strip() or
            any(part in run_id for part in ("/", "..", "\x00")) or
            not isinstance(reviewed_head_sha, str) or not HEAD.fullmatch(reviewed_head_sha)):
        raise ValueError("invalid run or reviewed head identity")
    if not isinstance(sources, list):
        raise ValueError("sources must be a list")
    rows = []
    seen = set()
    kinds = set()
    for source in sources:
        if not isinstance(source, dict) or set(source) - {"kind", "source_id", "data", "reason", "component"}:
            raise ValueError("invalid source descriptor")
        kind = source.get("kind")
        if kind not in KINDS:
            raise ValueError("unknown source kind")
        sid = source.get("source_id")
        if not isinstance(sid, str):
            raise ValueError("source identity must be a stable source ID")
        identity = (kind, sid, reviewed_head_sha)
        if identity in seen:
            raise ValueError("duplicate source identity")
        seen.add(identity)
        kinds.add(kind)
        unavailable_id = "unavailable:" + kind
        pending_absence = "reason" in source and sid == unavailable_id
        if kind == "cloud_review" and not (sid.startswith("review-comment:") or pending_absence):
            raise ValueError("cloud source ID must bind review comment ID")
        if kind == "codex_inline" and not (sid.startswith("inline-comment:") or pending_absence):
            raise ValueError("inline source ID must bind comment ID")
        if "reason" in source:
            row = _row(run_id, reviewed_head_sha, kind, sid, source.get("data"), source["reason"])
        elif "data" in source:
            row = _row(run_id, reviewed_head_sha, kind, sid, source["data"], component=source.get("component"))
        else:
            raise ValueError("source unavailable without reason")
        rows.append(row)
    if kinds != set(KINDS):
        raise ValueError("run requires each source kind")
    rows.sort(key=lambda row: (row["source_kind"], row["source_id"]))
    ledger = {"schema": SCHEMA, "run_id": run_id, "reviewed_head_sha": reviewed_head_sha, "sources": rows}
    return (json.dumps(ledger, sort_keys=True, separators=(",", ":")) + "\n").encode()


def publish_ledger(state, run_id, reviewed_head_sha, sources):
    """Publish one immutable run ledger, refusing a different collision."""
    raw = build_ledger(run_id, reviewed_head_sha, sources)
    directory = Path(state)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"review-findings-{run_id}-{reviewed_head_sha}.json"
    fd, temporary = tempfile.mkstemp(prefix=".review-findings-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            if path.is_symlink() or path.read_bytes() != raw:
                raise ValueError("ledger collision differs")
    finally:
        os.unlink(temporary)
    return path
