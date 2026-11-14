"""Executable model of the un-applied overlapcheck marker proposal."""

from __future__ import annotations

import json
import re

from markdown_it import MarkdownIt
from markdown_it.tree import SyntaxTreeNode

from overlapcheck import TASK, ClaimParseError, ClosedError, expected_files as legacy_expected_files, exact_path


_PACKET_MARKER = re.compile(r"^<!-- baloot-packet:v1 (\{[^\n]*\}) -->$")
_DECISION_MARKER = "<!-- baloot-decision:v1 -->"


def _top_level_html_blocks(body: str) -> list[str]:
    try:
        try:
            from markdown_it import MarkdownIt
            from markdown_it.tree import SyntaxTreeNode
        except ImportError as exc:
            raise ClosedError(f"markdown-it-py is required to parse claim markers: {exc}") from exc
        root = SyntaxTreeNode(MarkdownIt("commonmark").parse(body))
    except (TypeError, ValueError, RecursionError) as exc:
        raise ClaimParseError(f"cannot parse marker context: {exc}") from exc
    return [node.content for node in root.children if node.type == "html_block"]


def marker_claim(body: str):
    """Return ('decision', None), ('packet', typed payload), or None for legacy."""
    html_blocks = [block.strip() for block in _top_level_html_blocks(body)]
    packet_blocks = [block for block in html_blocks if "<!-- baloot-packet:v1" in block]
    has_decision = _DECISION_MARKER in html_blocks
    if has_decision and packet_blocks:
        raise ClaimParseError("comment cannot carry decision and packet markers together")
    if has_decision:
        outside_fences = re.sub(r"(?ms)^(```+|~~~+).*?^\1\s*$", "", body)
        if re.search(r"(?im)^\s*EXPECTED_FILES\s*:", outside_fences):
            raise ClaimParseError("decision marker cannot suppress an ownership declaration")
        return "decision", None
    if not packet_blocks:
        return None
    if len(packet_blocks) != 1:
        raise ClaimParseError("multiple packet markers")
    match = _PACKET_MARKER.fullmatch(packet_blocks[0])
    if match is None:
        raise ClaimParseError("invalid packet marker envelope")
    try:
        payload = json.loads(match.group(1))
    except (ValueError, RecursionError) as exc:
        raise ClaimParseError("invalid packet marker JSON") from exc
    if (not isinstance(payload, dict) or set(payload) != {"task", "expected_files"}
            or not isinstance(payload["task"], str)
            or re.fullmatch(TASK, payload["task"]) is None
            or not isinstance(payload["expected_files"], list)):
        raise ClaimParseError("unsupported packet marker shape")
    try:
        paths = {exact_path(path) for path in payload["expected_files"]}
    except (ClaimParseError, TypeError) as exc:
        raise ClaimParseError(f"invalid packet marker path: {exc}") from exc
    if not paths:
        raise ClaimParseError("packet marker must claim at least one exact path")
    return "packet", {"task": payload["task"], "expected_files": paths}


def claim_paths(body: str):
    """Apply proposal semantics; unmarked legacy bodies use today's behavior."""
    marked = marker_claim(body)
    if marked is not None:
        return set() if marked[0] == "decision" else marked[1]["expected_files"]
    return legacy_expected_files(body)


def marker_task_code(body: str):
    marked = marker_claim(body)
    if marked is not None and marked[0] == "packet":
        return marked[1]["task"]
    return None


def legacy_claim_paths(body: str):
    """Current behavior for comments with implementation claim evidence."""
    return legacy_expected_files(body)
