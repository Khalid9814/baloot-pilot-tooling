#!/usr/bin/env python3
"""Replay current versus proposed claim semantics over the latest 200 #1527 comments."""
from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

DEVTOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(DEVTOOLS))
import overlapcheck
import post_packet

REPO = "Khalid9814/baloot-platform"
ISSUE = 1527


def latest_comments() -> list[dict]:
    result = subprocess.run(
        ["gh", "api", "--paginate", f"repos/{REPO}/issues/{ISSUE}/comments?per_page=100"],
        capture_output=True, text=True, check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"gh api comments failed ({result.returncode}): {result.stderr.strip()}")
    comments = overlapcheck.jlist(result.stdout)
    if not isinstance(comments, list):
        raise RuntimeError("GitHub comments response was not a list")
    return comments[-200:]


def load_comments(input_path: Path | None) -> tuple[list[dict], str]:
    if input_path is None:
        return latest_comments(), datetime.now(timezone.utc).isoformat()
    snapshot = json.loads(input_path.read_text(encoding="utf-8"))
    comments = snapshot.get("comment_bodies")
    if not isinstance(comments, list):
        raise RuntimeError("input replay has no comment_bodies list")
    return comments[-200:], snapshot.get("fetched_at_utc", "snapshot input")


def load_patched_overlapcheck():
    with tempfile.TemporaryDirectory(prefix="overlapcheck-proposal-replay-") as directory:
        root = Path(directory)
        (root / "devtools").mkdir()
        shutil.copy2(DEVTOOLS / "overlapcheck.py", root / "devtools/overlapcheck.py")
        result = subprocess.run(
            ["patch", "-p1", "-i", str(DEVTOOLS / "overlapcheck-packet-markers-proposal.patch")],
            cwd=root, capture_output=True, text=True, check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(f"overlapcheck proposal did not apply: {result.stdout}{result.stderr}")
        path = root / "devtools/overlapcheck.py"
        spec = importlib.util.spec_from_file_location("overlapcheck_replay_proposed", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module


def legacy_claims(body: str, cid: int, checker=overlapcheck) -> tuple[set[tuple[int, str]], bool]:
    output: set[tuple[int, str]] = set()
    unparseable = False
    for section in checker.claim_sections(body):
        kind, _ = checker.claim_kind(section)
        if kind != "IMPLEMENTATION":
            continue
        try:
            paths = checker.expected_files(section)
        except checker.ClaimParseError:
            unparseable = True
            continue
        output.update((cid, path) for path in paths)
    return output, unparseable


def markerized_body(cid: int, paths: list[str]) -> str:
    record = {
        "TASK_CODE": f"REPLAY-{cid}",
        "STATUS": "READY-NOW",
        "ISSUE": ISSUE,
        "EXPECTED_FILES": paths,
        "SAFETY_CHECK": "replay",
        "README_IMPACT": "none",
    }
    return post_packet.render_comment(record)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-replay", type=Path, help="reuse captured comment bodies")
    parser.add_argument("--output", type=Path, help="write replay evidence to this path")
    args = parser.parse_args()
    comments, fetched_at = load_comments(args.input_replay)
    if len(comments) != 200:
        raise RuntimeError(f"expected 200 latest comments, got {len(comments)}")
    old_claims: set[tuple[int, str]] = set()
    new_claims: set[tuple[int, str]] = set()
    packetized_claims: set[tuple[int, str]] = set()
    old_unparseable: set[int] = set()
    new_unparseable: set[int] = set()
    decisions = packets = legacy = 0
    packetized_errors: list[int] = []
    patched = load_patched_overlapcheck()
    for comment in comments:
        cid = int(comment["id"])
        body = comment.get("body") or ""
        try:
            marked = patched.marker_claim(body)
        except patched.ClaimParseError:
            marked = "invalid", None
        decisions += marked is not None and marked[0] == "decision"
        packets += marked is not None and marked[0] == "packet"
        legacy += marked is None
        old, old_bad = legacy_claims(body, cid, overlapcheck)
        if marked is not None and marked[0] == "decision":
            new, new_bad = set(), False
        elif marked is not None and marked[0] == "packet":
            new, new_bad = {(cid, path) for path in marked[1]["expected_files"]}, False
        elif marked is not None:
            new, new_bad = set(), True
        else:
            new, new_bad = legacy_claims(body, cid, patched)
        old_claims.update(old)
        new_claims.update(new)
        if old_bad:
            old_unparseable.add(cid)
        if new_bad:
            new_unparseable.add(cid)

        # Exercise the actual packet-marker parser for every successful legacy claim.
        if old:
            paths = sorted(path for _, path in old)
            try:
                packet_body = markerized_body(cid, paths)
                parsed = patched.expected_files(packet_body)
                packetized_claims.update((cid, path) for path in parsed)
                if (parsed != set(paths)
                        or patched.claim_kind(packet_body)[0] != "IMPLEMENTATION"
                        or patched.task_ids(packet_body) != {f"replay-{cid}"}):
                    packetized_errors.append(cid)
            except patched.ClaimParseError:
                packetized_errors.append(cid)

    lost = sorted(old_claims - new_claims)
    gained = sorted(new_claims - old_claims)
    lost_packetized = sorted(old_claims - packetized_claims)
    report = {
        "issue": ISSUE,
        "fetched_at_utc": fetched_at,
        "comment_count": len(comments),
        "comment_bodies": [{"id": int(c["id"]), "created_at": c.get("created_at"), "body": c.get("body") or ""}
                           for c in comments],
        "comment_ids": [int(c["id"]) for c in comments],
        "markers": {"decision": int(decisions), "packet": int(packets), "legacy": int(legacy)},
        "baseline_successful_claim_pairs": len(old_claims),
        "proposed_successful_claim_pairs": len(new_claims),
        "packet_marker_roundtrip_claim_pairs": len(packetized_claims),
        "baseline_unparseable_implementation_comments": sorted(old_unparseable),
        "proposed_unparseable_implementation_comments": sorted(new_unparseable),
        "lost_claim_pairs": [{"comment_id": cid, "path": path} for cid, path in lost],
        "gained_claim_pairs": [{"comment_id": cid, "path": path} for cid, path in gained],
        "lost_packetized_claim_pairs": [{"comment_id": cid, "path": path} for cid, path in lost_packetized],
        "packetized_roundtrip_errors": sorted(set(packetized_errors)),
        "result": "PASS_NO_LOST_CLAIM_AND_MARKER_ROUNDTRIP" if not lost and not lost_packetized and not packetized_errors
                  else "FAIL_REPLAY_REGRESSION",
    }
    default_out = (DEVTOOLS.parent / "impl-claim-admission-tool-replay.json" if args.input_replay is None
                   else args.input_replay.with_name(args.input_replay.stem + ".verification.json"))
    out = args.output or default_out
    out = out.resolve()
    if args.input_replay is not None and out == args.input_replay.resolve():
        raise RuntimeError("replay output must not overwrite its input evidence")
    if out.exists() and args.output is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out = out.with_name(f"{out.stem}.{stamp}{out.suffix}")
    if not report["result"].startswith("PASS_") and args.output is None:
        out = out.with_name(out.stem + ".failed" + out.suffix)
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        with out.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    except FileExistsError as exc:
        raise RuntimeError(f"refusing to overwrite replay evidence: {out}") from exc
    print(json.dumps({k: v for k, v in report.items()
                      if k not in {"comment_ids", "comment_bodies"}}, ensure_ascii=False, indent=2))
    return 0 if report["result"].startswith("PASS_") else 1


if __name__ == "__main__":
    raise SystemExit(main())
