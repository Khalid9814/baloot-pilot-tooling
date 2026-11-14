"""Suspension and tool-version provenance for machine-local heavy runs."""
import argparse
import hashlib
import json
import math
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    from jsonschema import Draft202012Validator
except ImportError:
    Draft202012Validator = None


INVALID_SUSPENDED = 75
INVALID_UNKNOWN = 76
RESERVED_CHILD_EXIT = 77
TOOL_ROOT = Path(__file__).resolve().parents[1]
TOOL_FILES = ("heavy.sh", "devtools/heavy_run.py", "devtools/heavy_slots.py",
              "devtools/heavy_receipts.py")
VERIFIED_TOOL_VERSIONS = TOOL_ROOT / "devtools/verified-tool-versions.json"
TOOL_SET_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": [Path(name).name for name in TOOL_FILES],
    "properties": {Path(name).name: {"type": "string", "minLength": 64, "maxLength": 64,
                                     "pattern": "^[0-9a-f]{64}$"} for name in TOOL_FILES},
}
TOOL_ALLOWLIST_SCHEMA = {
    "type": "object", "required": ["schema_version", "versions"],
    "properties": {
        "schema_version": {"type": "integer", "const": 1},
        "versions": {"type": "array", "items": {
            "type": "object", "required": ["label", "tool_versions"],
            "properties": {"label": {"type": "string", "pattern": r"\S"},
                           "tool_versions": TOOL_SET_SCHEMA},
        }},
    },
}


def tool_snapshot(root=None):
    """Read all four runtime files, retaining unavailable hashes as null."""
    root = TOOL_ROOT if root is None else Path(root)
    versions, errors = {}, []
    for name in TOOL_FILES:
        try:
            versions[Path(name).name] = hashlib.sha256((root / name).read_bytes()).hexdigest()
        except OSError as exc:
            versions[Path(name).name] = None
            errors.append(f"TOOL_VERSION_UNAVAILABLE: {name}: {exc}")
    return versions, errors


def complete_tool_set(value):
    """Use the existing machine validator; its absence cannot grant tool trust."""
    return (Draft202012Validator is not None
            and Draft202012Validator(TOOL_SET_SCHEMA).is_valid(value))


def tool_version_report(receipt, allowlist_path=None):
    """Recompute trust from recorded bytes and supervisor policy, never cached labels."""
    versions = receipt.get("tool_versions")
    start = versions.get("start") if isinstance(versions, dict) else None
    end = versions.get("end") if isinstance(versions, dict) else None
    complete = complete_tool_set(start) and complete_tool_set(end)
    stable = bool(complete and start == end)
    errors, status = [], "UNVERIFIED_TOOLS"
    if not complete:
        status = "UNKNOWN_TOOL_VERSION"
        errors.append("UNKNOWN_TOOL_VERSION: complete start/end tool hashes unavailable")
    elif not stable:
        errors.append("TOOL_VERSION_MISMATCH: runtime tool bytes changed during the job")
    elif receipt.get("tool_versions_stable") is not True:
        status = "UNKNOWN_TOOL_VERSION"
        errors.append("UNKNOWN_TOOL_VERSION: missing or inconsistent stability field")
    else:
        try:
            policy = json.loads(Path(allowlist_path or VERIFIED_TOOL_VERSIONS).read_text(encoding="utf-8"))
            if not Draft202012Validator(TOOL_ALLOWLIST_SCHEMA).is_valid(policy):
                raise ValueError("invalid verified-tool-versions schema")
            if any(entry["tool_versions"] == start for entry in policy["versions"]):
                status = "VERIFIED_TOOLS"
            else:
                errors.append("UNVERIFIED_TOOLS: version set is not supervisor-allowlisted")
        except (OSError, ValueError, UnicodeError) as exc:
            errors.append(f"UNVERIFIED_TOOLS: supervisor allowlist unavailable: {exc}")
    return {"tool_versions": {"start": start, "end": end}, "tool_versions_stable": stable,
            "tool_version_status": status, "tool_version_errors": errors}


def inspect_receipt(receipt, allowlist_path=None):
    """Return a read-only, fail-closed view; legacy receipts gain no invented hashes."""
    report = tool_version_report(receipt, allowlist_path)
    errors = receipt.get("provenance_errors", [])
    errors = (list(errors) if isinstance(errors, list) and all(isinstance(e, str) for e in errors)
              else ["receipt provenance errors malformed"])
    errors.extend(error for error in report.pop("tool_version_errors") if error not in errors)
    view = {**receipt, **report, "provenance_errors": errors}
    if report["tool_version_status"] != "VERIFIED_TOOLS" or errors:
        view.update(evidence_eligible=False, rerun_required=True)
        if view.get("validity") != "INVALID_SUSPENDED":
            view["validity"] = "INVALID_UNKNOWN"
    else:
        view["evidence_eligible"] = (receipt.get("evidence_eligible") is True
                                     and receipt.get("validity") == "VALID" and not errors)
    return view


def utc(timestamp=None):
    return datetime.fromtimestamp(time.time() if timestamp is None else timestamp,
                                  timezone.utc).isoformat().replace("+00:00", "Z")


def timestamp(value):
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise ValueError("timestamp has no timezone")
    return parsed.timestamp()


def episodes(data, *, scope_legacy_inconsistency=False):
    """Validate complete append-only records; JSON decodes roots, datetime decodes UTC."""
    if not data or not data.endswith(b"\n"):
        raise ValueError("empty or incomplete governor log")
    result, active, dry, previous = [], None, None, -math.inf
    for number, line in enumerate(data.decode("utf-8").splitlines(), 1):
        match = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) (.+)", line)
        if not match:
            raise ValueError(f"malformed governor record at line {number}")
        at, message = timestamp(match[1]), match[2]
        if at < previous:
            raise ValueError(f"governor clock moved backwards at line {number}")
        previous = at
        start = re.fullmatch(r"start HIGH=([0-9.]+) LOW=([0-9.]+)(?: MEM_LOW=(\S+))? dry=(True|False)", message)
        stop = re.fullmatch(
            r"STOP load=([0-9.]+)(?: mem=(\S+)GB)? roots=(\[.*?\])"
            r"(?: stopped_roots=(\[.*?\]) exited_roots=(\[.*?\]) skipped_roots=(\[.*?\]))?"
            r" pids=(\d+) :: (.*)", message)
        resume = re.fullmatch(r"RESUME (\d+) pids \((.+)\)", message)
        hold = re.fullmatch(r"HOLD (on|off) load=([0-9.]+)(?: mem=(\S+)GB)?", message)
        if start:
            if active:
                raise ValueError("governor restarted with an unresolved STOP")
            if not all(math.isfinite(float(value)) for value in start.group(1, 2, 3)
                       if value is not None):
                raise ValueError("non-finite governor thresholds")
            dry = start[4] == "True"
        elif dry is None:
            raise ValueError("governor mode header is unavailable")
        elif stop:
            roots = json.loads(stop[3])
            count = int(stop[7])
            if (not math.isfinite(float(stop[1]))
                    or (stop[2] is not None and not math.isfinite(float(stop[2])))
                    or active or not isinstance(roots, list) or not roots
                    or any(type(pid) is not int or pid <= 0 for pid in roots)
                    or len(set(roots)) != len(roots)):
                raise ValueError("inconsistent STOP record")
            legacy_inconsistent = False
            selected = roots
            if stop[4] is None:
                legacy_inconsistent = count < len(roots)
                if legacy_inconsistent and not scope_legacy_inconsistency:
                    raise ValueError("inconsistent STOP record")
            else:
                outcomes = [json.loads(stop[index]) for index in (4, 5, 6)]
                if any(not isinstance(group, list) or any(type(pid) is not int or pid <= 0
                                                          for pid in group)
                       for group in outcomes):
                    raise ValueError("inconsistent STOP outcomes")
                combined = sum(outcomes, [])
                if (len(combined) != len(set(combined)) or set(combined) != set(selected)
                        or count < len(outcomes[0]) or bool(count) != bool(outcomes[0])):
                    raise ValueError("inconsistent STOP outcomes")
                roots = outcomes[0]
            active = {"stop_at": at, "stop_utc": match[1], "resume_at": None,
                      "resume_utc": None, "root_pids": roots, "pids": count,
                      "stop_event": line, "resume_event": None,
                      "stop_line": number, "resume_line": None, "dry": dry}
            if stop[4] is not None:
                active.update(selected_root_pids=selected, stopped_roots=outcomes[0],
                              exited_roots=outcomes[1], skipped_roots=outcomes[2])
            if legacy_inconsistent:
                active["provenance_error"] = "inconsistent STOP record"
            result.append(active)
            if stop[4] is not None and count == 0:
                active.update(resume_at=at, resume_utc=match[1])
                active = None  # No signal was sent, so no RESUME will follow.
        elif resume:
            if active is None or int(resume[1]) != active["pids"]:
                raise ValueError("RESUME without matching STOP")
            reason = re.fullmatch(r"load=([0-9.]+)|max-stop-reached|sigterm|calm|max-stop", resume[2])
            if reason is None or (reason[1] is not None and not math.isfinite(float(reason[1]))):
                raise ValueError("unsupported RESUME reason")
            active.update(resume_at=at, resume_utc=match[1], resume_event=line, resume_line=number)
            active = None
        elif hold:
            if not math.isfinite(float(hold[2])):
                raise ValueError("non-finite HOLD load")
            if hold[3] is not None and not math.isfinite(float(hold[3])):
                raise ValueError("non-finite HOLD memory")
        else:
            raise ValueError(f"unsupported governor record at line {number}")
    return result


class Ancestry:
    """Retain observed Linux PID/start-tick identities, including reparented children."""
    def __init__(self, root_pid, boot_time=None, ticks_per_second=None):
        self.root_pid = root_pid
        self.ticks = ticks_per_second or os.sysconf("SC_CLK_TCK")
        if boot_time is None:
            boot_time = next(int(line.split()[1]) for line in Path("/proc/stat").read_text().splitlines()
                             if line.startswith("btime "))
        self.boot_time = boot_time
        self.records = {}

    def sample(self):
        table = {}
        for path in Path("/proc").glob("[0-9]*/stat"):
            try:
                # Kernel comm can contain spaces and ')'; fields after its final ')' are fixed.
                fields = path.read_text().rpartition(")")[2].split()
                table[int(path.parent.name)] = (int(fields[1]), int(fields[19]))
            except (FileNotFoundError, ProcessLookupError):
                continue  # a process exited during the snapshot
        self.observe(table, time.time())

    def observe(self, table, at):
        if self.root_pid not in table:
            raise ValueError("observer PID missing from process snapshot")
        tree = {self.root_pid}
        tree.update(pid for (pid, ticks), record in self.records.items()
                    if "tree" in record["relations"] and table.get(pid, (None, None))[1] == ticks)
        previous = set()
        while tree != previous:
            previous = set(tree)
            tree.update(pid for pid, (parent, _) in table.items() if parent in tree)
        ancestors, parent = set(), table.get(self.root_pid, (0, 0))[0]
        while parent and parent not in ancestors:
            ancestors.add(parent)
            parent = table.get(parent, (0, 0))[0]
        for pid, (parent, ticks) in table.items():
            role = "tree" if pid in tree else "ancestor" if pid in ancestors else "unrelated"
            record = self.records.setdefault((pid, ticks), {
                "pid": pid, "ppid": parent, "start_ticks": ticks,
                "started_at": self.boot_time + ticks / self.ticks,
                "first_seen": at, "last_seen": at, "relations": []})
            record["last_seen"] = at
            if role not in record["relations"]:
                record["relations"].append(role)

    def match(self, pid, stop_at):
        candidates = [record for (seen_pid, _), record in self.records.items()
                      if seen_pid == pid and record["started_at"] < stop_at + 1
                      and record["last_seen"] >= stop_at]
        for role in ("tree", "ancestor", "unrelated"):
            for record in candidates:
                if role in record["relations"] and (role != "unrelated" or record["first_seen"] <= stop_at):
                    return {"pid": pid, "start_ticks": record["start_ticks"], "relation": role}
        # A vanished/unobserved root cannot be proved unrelated from a PID alone.
        return {"pid": pid, "start_ticks": None, "relation": "unknown"}

    def receipt_tree(self):
        return [record for record in self.records.values()
                if "tree" in record["relations"] or "ancestor" in record["relations"]]


class Journal:
    def __init__(self, path):
        self.path, self.initial, self.identity = Path(path), None, None
        self.errors = []
        try:
            self.initial, self.identity = self.read()
        except OSError as exc:
            self.errors.append(f"governor log unavailable at start: {exc}")

    def read(self):
        with self.path.open("rb") as stream:
            stat = os.fstat(stream.fileno())
            return stream.read(), (stat.st_dev, stat.st_ino)

    def finish(self, start, end, ancestry):
        errors, intervals, data = list(self.errors), [], b""
        log_range = {"path": str(self.path), "at_start_bytes": len(self.initial or b""),
                     "coverage_start_byte": 0, "end_bytes": None,
                     "first_event_line": None, "last_event_line": None}
        try:
            data, identity = self.read()
            log_range.update(end_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
                             device=identity[0], inode=identity[1], end_line=data.count(b"\n"))
            if self.initial is None or identity != self.identity or not data.startswith(self.initial):
                errors.append("governor log replaced, truncated, rewritten or missing initial coverage")
            for event in episodes(data, scope_legacy_inconsistency=True):
                # Logger precision is one second; round RESUME up to avoid false validity.
                if event["stop_at"] > end or (event["resume_at"] is not None
                                                and event["resume_at"] + 1 <= start):
                    continue
                if "provenance_error" in event:
                    errors.append(f"governor provenance unavailable: {event['provenance_error']} "
                                  f"at line {event['stop_line']}")
                interval = {**event, "roots": [ancestry.match(pid, event["stop_at"])
                                               for pid in event["root_pids"]
                                               if "provenance_error" not in event]}
                intervals.append(interval)
        except (OSError, ValueError, UnicodeError) as exc:
            errors.append(f"governor provenance unavailable: {exc}")
        suspended = [event for event in intervals if not event["dry"]
                     and any(root["relation"] in ("tree", "ancestor") for root in event["roots"])]
        if any(not event["dry"] and any(root["relation"] == "unknown" for root in event["roots"])
               for event in intervals):
            errors.append("overlapping STOP has unobserved PID ancestry")
        if intervals:
            log_range.update(first_event_line=intervals[0]["stop_line"],
                             last_event_line=intervals[-1]["resume_line"] or intervals[-1]["stop_line"])
        validity = "INVALID_SUSPENDED" if suspended else "INVALID_UNKNOWN" if errors else "VALID"
        return {"validity": validity, "suspended": bool(suspended),
                "suspended_intervals": suspended, "loadgov_intervals": intervals,
                "loadgov_log_range": log_range, "provenance_errors": errors}


def write_receipt(directory, receipt):
    path = Path(directory) / "receipt.json"
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(receipt, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def completion_exit(directory, worker_exit):
    """A crashed observer's pending/missing record is never a child's failure."""
    path = Path(directory) / "receipt.json"
    receipt = {}
    try:
        receipt = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(receipt, dict):
            raise ValueError("receipt is not an object")
        stored = receipt
        receipt = inspect_receipt(receipt)
        ended = timestamp(receipt["end_utc"])
        validity = receipt["validity"]
        expected = {"INVALID_SUSPENDED": INVALID_SUSPENDED, "INVALID_UNKNOWN": INVALID_UNKNOWN}
        if (math.isfinite(ended) and receipt["exit_code"] == worker_exit
                and validity in ("VALID", "INVALID_SUSPENDED", "INVALID_UNKNOWN")
                and receipt["evidence_eligible"] is (validity == "VALID")
                and (worker_exit == expected[validity] if validity in expected
                     else receipt["child_exit_code"] is not None and worker_exit not in expected.values())):
            if receipt != stored:
                write_receipt(directory, receipt)
            return worker_exit
    except (OSError, ValueError, TypeError, KeyError):
        if not isinstance(receipt, dict):
            receipt = {}
    now = utc()
    receipt.setdefault("start_utc", now)
    receipt.setdefault("child_exit_code", None)
    receipt.setdefault("raw_exit_code", receipt["child_exit_code"])
    receipt.setdefault("suspended", False)
    receipt.setdefault("suspended_intervals", [])
    receipt.setdefault("loadgov_log_range", {})
    receipt.setdefault("load1_start", None)
    receipt.setdefault("load1_end", None)
    versions = receipt.get("tool_versions")
    if not isinstance(versions, dict):
        versions = {"start": None, "end": None}
    if versions.get("end") is None:
        versions["end"], errors = tool_snapshot()
        receipt.setdefault("provenance_errors", []).extend(errors)
    receipt.update(tool_versions=versions,
                   tool_versions_stable=bool(complete_tool_set(versions.get("start"))
                                             and versions.get("start") == versions.get("end")))
    receipt = inspect_receipt(receipt)
    validity = ("INVALID_SUSPENDED" if receipt["suspended"] is True
                and receipt["suspended_intervals"] else "INVALID_UNKNOWN")
    rc = INVALID_SUSPENDED if validity == "INVALID_SUSPENDED" else INVALID_UNKNOWN
    receipt.update(end_utc=now, validity=validity, state=validity,
                   exit_code=rc, worker_exit_code=worker_exit,
                   evidence_eligible=False, rerun_required=True)
    receipt["completion_error"] = "worker returned without a consistent completed receipt"
    write_receipt(directory, receipt)
    print(f"heavy receipt={path} {validity} exit_code={rc}; RERUN_REQUIRED: "
          "worker completion unavailable, neither pass nor fail evidence", file=sys.stderr)
    return rc


def suspension_summary(root=None, now=None):
    root = Path(root or os.environ.get("BALOOT_HEAVY_JOB_DIR", "/tmp/baloot-heavy-jobs"))
    now = time.time() if now is None else now
    count = unreadable = 0
    for path in root.glob("job-*/receipt.json"):
        try:
            receipt = json.loads(path.read_text(encoding="utf-8"))
            if (receipt["validity"] == "INVALID_SUSPENDED"
                    and now - 86400 <= timestamp(receipt["end_utc"]) <= now):
                count += 1
        except (OSError, ValueError, TypeError, KeyError):
            unreadable += 1
    return f"HEAVY-PROVENANCE: INVALID_SUSPENDED last24h={count} unreadable_receipts={unreadable}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inspect", action="store_true", help="report receipt trust without writing it")
    parser.add_argument("path", type=Path, help="job directory, or receipt.json for --inspect")
    parser.add_argument("worker_exit", type=int, nargs="?")
    args = parser.parse_args()
    if args.inspect:
        path = args.path / "receipt.json" if args.path.is_dir() else args.path
        try:
            receipt = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(receipt, dict):
                raise ValueError("receipt is not an object")
            print(json.dumps(inspect_receipt(receipt), indent=2, allow_nan=False))
            return 0
        except (OSError, ValueError, TypeError) as exc:
            parser.exit(INVALID_UNKNOWN, f"UNKNOWN_TOOL_VERSION: receipt unavailable: {exc}\n")
    if args.worker_exit is None:
        parser.error("worker_exit is required unless --inspect is used")
    return completion_exit(args.path, args.worker_exit)


if __name__ == "__main__":
    sys.exit(main())
