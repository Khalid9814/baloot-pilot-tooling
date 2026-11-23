"""Standalone per-finding review ledger primitives."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from jsonschema import Draft7Validator
from markdown_it import MarkdownIt
from .findings import parse_findings as validate_source_findings

SCHEMA = "baloot-review-findings-detail/v1"
KINDS = ("pre_review", "luna", "cloud_review", "codex_inline")
DISPOSITIONS = ("addressed", "deferred", "contradicted")
RECEIPT_STATES = ("complete", "pending", "malformed", "truncated", "unavailable")
# CommonMark tokens whose payload can carry finding text. Keep this list and
# its rendering rule in _markdown_token_text for every Markdown source path.
_MARKDOWN_TEXT_TOKENS = {"inline", "fence", "code_block", "html_block",
                         "text", "code_inline", "html_inline", "image",
                         "softbreak", "hardbreak"}
_INLINE_LEGACY_FINDING = re.compile(r"^\s*(?:#{1,6}\s*)?(?:P[0-3]\b|Finding\s+\d+\b|\d+[.)]\s+\[(?:P[0-3])\])", re.I)
_INLINE_BADGE = re.compile(
    r"!\[P[0-3](?:\s+Badge)?\]\([^\n)]*img\.shields\.io/badge/P[0-3]-[^\n)]*\)", re.I)
RECEIPT_SCHEMA = {"type": "object", "required": ["source_kind", "source_id", "status", "raw_sha256",
                                                  "finding_count", "findings_sha256"],
                  "properties": {"source_kind": {"enum": KINDS}, "source_id": {"type": "string", "minLength": 1},
                                 "status": {"enum": RECEIPT_STATES}, "raw_sha256": {"type": ["string", "null"]},
                                 "finding_count": {"type": "integer", "minimum": 0},
                                 "findings_sha256": {"type": ["string", "null"]}},
                  "additionalProperties": False}
EVENT_SCHEMA = {"type": "object", "required": ["finding_id", "disposition", "delta"],
                "properties": {"finding_id": {"type": "string", "minLength": 1},
                               "disposition": {"enum": DISPOSITIONS},
                               "delta": {"type": "string", "minLength": 1}}, "additionalProperties": False}


def _canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode()


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _normalize_newlines(raw):
    data = raw if isinstance(raw, bytes) else raw.encode("utf-8")
    return data.replace(b"\r\n", b"\n")


def _identity_source(raw, env=None, source_lines=()):
    data = _normalize_newlines(raw)
    if env:
        references = env.get("references", {})
        tokens = MarkdownIt("commonmark", {"store_labels": True}).parse(data.decode("utf-8"), env)
        labels = {child.meta["label"] for token in tokens if token.type == "inline" for child in token.children or ()
                  if child.type in ("link_open", "image") and "label" in child.meta}
        definitions = ["".join(source_lines[references[label]["map"][0]:references[label]["map"][1]]).encode()
                       for label in sorted(labels & references.keys())]
        if definitions:
            return _canonical({
                "span": data.hex(),
                "references": [_normalize_newlines(part).hex() for part in definitions],
            })
    return data.rstrip(b"\n").decode("utf-8")


def _finding_projection(row):
    return {key: value for key, value in row.items() if key not in ("finding_id", "source_kind", "source_id")}


def _projection_digest(rows):
    return _sha(_canonical(sorted((_finding_projection(row) for row in rows), key=_canonical)))


def _validate_index_finding(row, run_id, reviewed_head_sha):
    if not isinstance(row, dict) or not {"finding_id", "target", "source_kind", "source_id",
                                         "content_sha256"} <= row.keys():
        raise ValueError("review findings content mismatch")
    scoped = row["source_kind"] == "cloud_review" and "description" in row
    target = row["description"] if scoped else row["target"]
    scope = ({"target": row["target"], **({"base": row["base"]} if "base" in row else {})} if scoped else None)
    digest = row["content_sha256"]
    if not isinstance(target, str) or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("review findings content mismatch")
    expected_id = finding_id(
        run_id, reviewed_head_sha, row["source_kind"], row["source_id"], target, digest, scope, True)
    if row["finding_id"] != expected_id:
        raise ValueError("review findings identity mismatch")


def parse_markdown(raw, include_nested=False, include_identity=False):
    """Extract top-level finding records with nested list content as support."""
    text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
    source_lines = text.splitlines(keepends=True) if include_identity else ()
    env = {}
    tokens = MarkdownIt().parse(text, env)
    rows = []
    items = []
    for token in tokens:
        if token.type == "list_item_open":
            items.append({"level": token.level, "target": [], "span": token.map or []})
        elif items and token.type in _MARKDOWN_TEXT_TOKENS:
            payload = _markdown_token_text(token)
            if token.type == "inline":
                if include_nested or len(items) == 1:
                    items[0]["target"].append(" ".join(payload.split()))
            else:
                # All nested block content is part of the enclosing finding's hash.
                items[0]["target"].append(payload)
        elif token.type == "list_item_close" and items:
            while items and items[-1]["level"] > token.level:
                items.pop()
            if not items or items[-1]["level"] != token.level:
                continue
            item = items.pop()
            if items:
                continue
            value = " ".join(part for part in item["target"] if part)
            if value:
                row = {"target": value}
                if include_identity:
                    start, end = item["span"] or (0, len(source_lines))
                    row["content"] = _identity_source("".join(source_lines[start:end]), env, source_lines)
                rows.append(row)
    return rows


def finding_id(run_id, reviewed_head_sha, source_kind, source_id, target, content, scope=None, hashed=False):
    digest = content if hashed else _sha(content if isinstance(content, bytes) else content.encode())
    identity = {"run_id": run_id, "reviewed_head_sha": reviewed_head_sha, "source_kind": source_kind,
                "source_id": source_id, "target": target, "content_sha256": digest}
    if scope is not None:
        identity["scope"] = scope
    return _sha(_canonical(identity))


def make_findings(run_id, reviewed_head_sha, source_kind, source_id, raw):
    """Parse supported source formats and return stable, unique finding rows."""
    if source_kind not in KINDS or not source_id:
        raise ValueError("invalid finding source identity")
    data = raw if isinstance(raw, bytes) else raw.encode()
    if not data.decode("utf-8").strip():
        label = {"pre_review": "pre-review", "luna": "Luna",
                 "cloud_review": "cloud", "codex_inline": "inline"}[source_kind]
        raise ValueError(f"empty {label} findings")
    if source_kind == "cloud_review":
        rows = _cloud_rows(data)
    elif source_kind == "codex_inline":
        rows = _inline_rows(data)
    elif source_kind == "luna":
        rows = _luna_rows(data)
    else:
        rows = _validated_markdown_rows(data, source_kind, "pre-review findings structure mismatch")
    return _finding_rows(run_id, reviewed_head_sha, source_kind, source_id, rows)


def _validated_markdown_rows(raw, source_kind, error):
    count = validate_source_findings(raw, source_kind)
    rows = parse_markdown(raw, include_nested=True, include_identity=True)
    if len(rows) != count:
        raise ValueError(error)
    return rows


def _cloud_rows(raw):
    text = raw.decode("utf-8")
    if "REVIEW-FINDINGS" not in text:
        return _validated_markdown_rows(raw, "cloud_review", "cloud findings structure mismatch")
    validate_source_findings(raw, "cloud_review")
    record = next(line.removeprefix("REVIEW-FINDINGS: ") for line in text.splitlines()
                  if line.startswith("REVIEW-FINDINGS: "))
    rows = []
    for item in json.loads(record):
        description = _markdown_text(item["reason"])
        location = item.get("path", item.get("target", "review"))
        row = {"target": f"{location}:{item['line']} {description}", "cloud_target": item.get("target", "file"),
               "content": _identity_source(item["reason"])}
        if "base" in item:
            row["base"] = item["base"]
        rows.append(row)
    return rows


def _luna_rows(raw):
    text = raw.decode("utf-8").strip()
    if text == "NO FINDINGS":
        return []
    pattern = re.compile(r"P[0-2] \| [^\s|]+:[1-9][0-9]* \| [^|\s][^|\n]* \| [^|\s][^|\n]*")
    rows = []
    for line in text.splitlines():
        if not pattern.fullmatch(line):
            raise ValueError("malformed Luna findings")
        severity, location, defect, reproduction = [part.strip() for part in line.split("|")]
        fields = {"severity": severity, "location": location,
                  "defect": _markdown_text(defect),
                  "reproduction": _markdown_text(reproduction)}
        rows.append({"target": location, "content": _identity_source(line),
                     "luna_fields": fields})
    return rows


def _inline_rows(raw):
    count = validate_source_findings(raw, "codex_inline")
    text = raw.decode("utf-8")
    source_lines = text.splitlines(keepends=True)
    rows = []
    current = []
    env = {}
    for token in MarkdownIt().parse(text, env):
        payload = _markdown_token_text(token)
        token_lines = token.map or []
        boundary_count = (sum(inline_finding_boundaries(source_lines[index])
                              for index in range(token_lines[0], min(token_lines[1], len(source_lines))))
                          if token.type in _MARKDOWN_TEXT_TOKENS and token_lines else 0)
        if boundary_count and token.type != "inline":
            if boundary_count > 1:
                raise ValueError("inline findings structure mismatch")
            if current:
                rows.append({"target": "".join(current)})
            current = []
        if token.type in _MARKDOWN_TEXT_TOKENS and token.type != "inline":
            if current:
                current.append(payload)
            continue
        if token.type != "inline":
            continue
        children = token.children or ()
        badge_count = sum(_is_badge(child) for child in children)
        if badge_count:
            if not current and not boundary_count:
                # A syntactically parsed image that does not satisfy the
                # source validator's badge grammar is supporting prose only.
                continue
            first_badge = next(i for i, child in enumerate(children) if _is_badge(child))
            if current:
                prefix = _markdown_inline_text(children[:first_badge])
                if prefix:
                    current.append(prefix)
            segment = []
            seen_badge = False
            for child in children:
                if _is_badge(child):
                    if current:
                        suffix = _markdown_inline_text(segment)
                        if suffix:
                            current.append(suffix)
                        rows.append({"target": "".join(current)})
                    current = [_markdown_token_text(child)]
                    segment = []
                    seen_badge = True
                elif seen_badge and current:
                    segment.append(child)
            suffix = _markdown_inline_text(segment)
            if suffix and current:
                current.append(suffix)
            continue
        if boundary_count:
            if current:
                rows.append({"target": "".join(current)})
            current = []
        elif not current:
            continue
        if current:
            current.append("\n\n")
        current.append(_markdown_inline_text(children))
    if current:
        rows.append({"target": "".join(current)})
    if len(rows) != count:
        raise ValueError("inline findings structure mismatch")
    definition_lines = {line for reference in env.get("references", {}).values() for line in range(*reference["map"])}
    content_end = next((i for i in range(len(source_lines), 0, -1)
                        if source_lines[i - 1].strip() and i - 1 not in definition_lines), 0)
    last_end = sum(len(line.encode()) for line in source_lines[:content_end])
    starts, offset = [], 0
    for line in source_lines:
        badges = list(_INLINE_BADGE.finditer(line))
        starts.extend(offset + len(line[:match.start()].encode()) for match in badges)
        if not badges and inline_finding_boundaries(line):
            starts.append(offset)
        offset += len(line.encode())
    for index, row in enumerate(rows):
        end = starts[index + 1] if index + 1 < len(starts) else last_end
        row["content"] = _identity_source(raw[starts[index]:end], env, source_lines)
    return rows


def inline_finding_boundaries(line):
    """Mirror the frozen source validator's inline count for one raw line."""
    badges = len(_INLINE_BADGE.findall(line))
    return badges or int(bool(_INLINE_LEGACY_FINDING.match(line)))


def _markdown_token_text(token):
    """Return a string for every token, retaining link and image destinations."""
    if token.type == "fence":
        return f"```{token.info}\n{token.content}```"
    if token.type in ("softbreak", "hardbreak"):
        return "\n"
    if token.type == "link_open":
        return (token.attrs or {}).get("href", "")
    if token.type == "image":
        alt = token.content or ""
        source = (token.attrs or {}).get("src", "")
        return alt if not source else f"{alt} ({source})"
    if token.type in _MARKDOWN_TEXT_TOKENS:
        return token.content or ""
    return ""


def _markdown_inline_text(children):
    """Render inline children as strings, including link destinations deliberately."""
    rendered = []
    index = 0
    while index < len(children):
        child = children[index]
        if child.type == "link_open":
            end = next((position for position in range(index + 1, len(children))
                        if children[position].type == "link_close"), None)
            if end is not None:
                label = "".join(_markdown_token_text(part)
                                for part in children[index + 1:end])
                destination = _markdown_token_text(child)
                rendered.append(f"{label} ({destination})" if label else destination)
                index = end + 1
                continue
        rendered.append(_markdown_token_text(child))
        index += 1
    return "".join(rendered)


def _markdown_text(text):
    """Extract Markdown payload through the shared token rendering rule."""
    return "\n".join(_markdown_token_text(tok) for tok in MarkdownIt().parse(text) if tok.type in _MARKDOWN_TEXT_TOKENS)


def _is_badge(token):
    source = token.attrs.get("src", "") if token.type == "image" else ""
    return bool(re.fullmatch(r"P[0-3](?: Badge)?", token.content, re.I) and
                re.search(r"img\.shields\.io/badge/P[0-3]-", source, re.I))


def _finding_rows(run_id, reviewed_head_sha, source_kind, source_id, rows):
    findings = []
    seen = set()
    for item in rows:
        target = item["target"]
        scope = ({"target": item["cloud_target"], **({"base": item["base"]} if "base" in item else {})}
                 if "cloud_target" in item else None)
        content = _canonical({"content": item["content"], **scope}) if scope is not None else item["content"]
        identity = finding_id(run_id, reviewed_head_sha, source_kind, source_id, target, content, scope)
        if identity in seen:
            raise ValueError("duplicate finding identity")
        seen.add(identity)
        row = {"finding_id": identity, "target": target, "source_kind": source_kind,
               "source_id": source_id,
               "content_sha256": _sha(content if isinstance(content, bytes) else content.encode())}
        if scope is not None:
            row.update({"description": target, **scope})
        row.update(item.get("luna_fields", {}))
        findings.append(row)
    return findings


def source_receipt(source_kind, source_id, status, raw=None, finding_count=0):
    """Create a validated source receipt, allowing complete status only for complete bytes."""
    digest = _sha(raw) if isinstance(raw, bytes) else None
    findings_digest = None
    if status == "complete" and not isinstance(raw, bytes):
        status = "malformed"
    elif status == "complete":
        parsed = make_findings("receipt-validation", "0" * 40, source_kind, source_id, raw)
        if len(parsed) != finding_count:
            raise ValueError("review findings receipt count mismatch")
        findings_digest = _projection_digest(parsed)
    receipt = {"source_kind": source_kind, "source_id": source_id, "status": status,
               "raw_sha256": digest, "finding_count": finding_count,
               "findings_sha256": findings_digest}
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
    findings_by_source = {}
    for finding in findings:
        _validate_index_finding(finding, run_id, reviewed_head_sha)
        key = (finding["source_kind"], finding["source_id"])
        findings_by_source.setdefault(key, []).append(finding)
    if {key: len(rows) for key, rows in findings_by_source.items()} != {
            key: count for key, count in receipt_counts.items() if count}:
        raise ValueError("review findings count mismatch")
    for receipt in receipts:
        key = (receipt["source_kind"], receipt["source_id"])
        if _projection_digest(findings_by_source.get(key, [])) != receipt["findings_sha256"]:
            raise ValueError("review findings content mismatch")
    page_findings = [findings[i:i + page_size] for i in range(0, len(findings), page_size)]
    refs = [_sha(_canonical(page)) for page in page_findings]
    if pages is not None and list(pages) != refs:
        raise ValueError("review findings source pending")
    count = len(refs)
    page_rows = []
    for number, rows in enumerate(page_findings, 1):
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
