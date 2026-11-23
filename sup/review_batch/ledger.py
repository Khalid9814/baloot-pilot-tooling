"""Standalone per-finding review ledger primitives."""
import hashlib
import json
import os
from pathlib import Path
import tempfile

from jsonschema import Draft7Validator
from markdown_it import MarkdownIt

SCHEMA = "baloot-review-findings-detail/v1"
KINDS = ("pre_review", "luna", "cloud_review", "codex_inline")
DISPOSITIONS = ("addressed", "deferred", "contradicted")
RECEIPT_STATES = ("complete", "pending", "malformed", "truncated", "unavailable")
RECEIPT_SCHEMA = {"type": "object", "required": ["source_kind", "source_id", "status", "raw_sha256", "finding_count"],
                  "properties": {"source_kind": {"enum": KINDS}, "source_id": {"type": "string", "minLength": 1},
                                 "status": {"enum": RECEIPT_STATES}, "raw_sha256": {"type": ["string", "null"]},
                                 "finding_count": {"type": "integer", "minimum": 0}},
                  "additionalProperties": False}
EVENT_SCHEMA = {"type": "object", "required": ["finding_id", "disposition", "delta"],
                "properties": {"finding_id": {"type": "string", "minLength": 1},
                               "disposition": {"enum": DISPOSITIONS},
                               "delta": {"type": "string", "minLength": 1}}, "additionalProperties": False}


def _canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode()


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def parse_markdown(raw):
    """Extract finding list items using Markdown block tokens, retaining complete targets."""
    text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
    tokens = MarkdownIt().parse(text)
    rows = []
    items = []
    for token in tokens:
        if token.type == "list_item_open":
            items.append({"level": token.level, "target": []})
        elif token.type == "inline" and items:
            items[-1]["target"].append(" ".join(token.content.split()))
        elif token.type == "list_item_close" and items:
            while items and items[-1]["level"] > token.level:
                items.pop()
            if not items or items[-1]["level"] != token.level:
                continue
            item = items.pop()
            value = " ".join(part for part in item["target"] if part)
            if value:
                rows.append({"target": value})
    return rows


def finding_id(run_id, reviewed_head_sha, source_kind, source_id, target, content):
    identity = {"run_id": run_id, "reviewed_head_sha": reviewed_head_sha,
                "source_kind": source_kind, "source_id": source_id,
                "target": target, "content_sha256": _sha(content if isinstance(content, bytes) else content.encode())}
    return _sha(_canonical(identity))


def make_findings(run_id, reviewed_head_sha, source_kind, source_id, raw):
    """Parse complete Markdown source and return stable, unique finding rows."""
    if source_kind not in KINDS or not source_id:
        raise ValueError("invalid finding source identity")
    data = raw if isinstance(raw, bytes) else raw.encode()
    rows = []
    seen = set()
    for item in parse_markdown(data):
        target = item["target"]
        identity = finding_id(run_id, reviewed_head_sha, source_kind, source_id, target, target)
        if identity in seen:
            raise ValueError("duplicate finding identity")
        seen.add(identity)
        rows.append({"finding_id": identity, "target": target, "source_kind": source_kind,
                     "source_id": source_id, "content_sha256": _sha(target.encode())})
    return rows


def source_receipt(source_kind, source_id, status, raw=None, finding_count=0):
    """Create a validated source receipt, allowing complete status only for complete bytes."""
    digest = _sha(raw) if isinstance(raw, bytes) else None
    if status == "complete" and not isinstance(raw, bytes):
        status = "malformed"
    receipt = {"source_kind": source_kind, "source_id": source_id, "status": status,
               "raw_sha256": digest, "finding_count": finding_count}
    Draft7Validator(RECEIPT_SCHEMA).validate(receipt)
    return receipt


def append_disposition(events, finding_id_value, disposition, delta):
    event = {"finding_id": finding_id_value, "disposition": disposition, "delta": delta}
    Draft7Validator(EVENT_SCHEMA).validate(event)
    return [*events, event]


def unresolved_delta(findings, events):
    latest = {}
    for event in events:
        Draft7Validator(EVENT_SCHEMA).validate(event)
        latest[event["finding_id"]] = event["disposition"]
    return [row for row in findings if latest.get(row["finding_id"]) not in DISPOSITIONS]


def build_index(run_id, reviewed_head_sha, findings, receipts, page_size=50, pages=None):
    """Build a paginated index and refuse until required source and page receipts are complete."""
    if not isinstance(page_size, int) or page_size < 1:
        raise ValueError("invalid page size")
    for receipt in receipts:
        Draft7Validator(RECEIPT_SCHEMA).validate(receipt)
    kinds = {row["source_kind"] for row in receipts if row["status"] == "complete"}
    if kinds != set(KINDS) or any(row["status"] != "complete" for row in receipts):
        raise ValueError("review findings source pending")
    receipt_counts = {}
    for receipt in receipts:
        key = (receipt["source_kind"], receipt["source_id"])
        if key in receipt_counts:
            raise ValueError("review findings count mismatch")
        receipt_counts[key] = receipt["finding_count"]
    finding_counts = {}
    for finding in findings:
        key = (finding["source_kind"], finding["source_id"])
        finding_counts[key] = finding_counts.get(key, 0) + 1
    if finding_counts != {key: count for key, count in receipt_counts.items() if count}:
        raise ValueError("review findings count mismatch")
    refs = [_sha(_canonical(page)) for page in [findings[i:i + page_size] for i in range(0, len(findings), page_size)]]
    if pages is not None and list(pages) != refs:
        raise ValueError("review findings source pending")
    count = len(refs)
    page_rows = []
    for number, start in enumerate(range(0, len(findings), page_size), 1):
        rows = findings[start:start + page_size]
        page_rows.append({"page": number, "page_count": count, "count": len(rows),
                          "total_findings": len(findings), "source_sha256": _sha(_canonical(receipts)),
                          "reference": refs[number - 1], "findings": rows})
    return {"schema": SCHEMA, "run_id": run_id, "reviewed_head_sha": reviewed_head_sha,
            "total_findings": len(findings), "page_count": count,
            "complete_source_count": len(receipts), "pages": page_rows}


def publish_ledger(directory, name, ledger):
    raw = _canonical(ledger)
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    destination = root / name
    fd, temporary = tempfile.mkstemp(prefix=".ledger-", dir=root)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, destination)
        except FileExistsError:
            if destination.is_symlink() or destination.read_bytes() != raw:
                raise ValueError("ledger collision differs")
    finally:
        os.unlink(temporary)
    return destination
