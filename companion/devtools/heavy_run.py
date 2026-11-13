#!/usr/bin/env python3
"""Execute one admitted heavy command and classify its evidence independently of exit."""
import math
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from heavy_receipts import (Ancestry, Journal, INVALID_SUSPENDED, INVALID_UNKNOWN,
                            RESERVED_CHILD_EXIT, completion_exit, complete_tool_set,
                            inspect_receipt, tool_snapshot, utc, write_receipt)
from heavy_slots import SlotLease


ROOT = Path(__file__).resolve().parents[1]
QUALIFY_TIMEOUT = 20 * 60
QUALIFY_LOAD = 14.0


def load1():
    load = os.getloadavg()[0]
    if not math.isfinite(load) or load < 0:
        raise ValueError("invalid load1")
    return load


def wait_for_headroom(hold, timeout=QUALIFY_TIMEOUT, poll=2):
    deadline = time.monotonic() + timeout
    while True:
        if time.monotonic() >= deadline:
            return False
        load = load1()
        try:
            hold.stat()
            held = True
        except FileNotFoundError:
            held = False
        if load < QUALIFY_LOAD and not held:
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(poll, remaining))


def execute(directory, slot, command, lock_prefix=None, detach=False):
    requested = time.time()
    start_versions, version_errors = tool_snapshot()
    receipt = {"job_id": directory.name.removeprefix("job-"), "command": command,
               "cwd": os.getcwd(), "slot": slot, "worker_pid": os.getpid(),
               "qualify": os.environ.get("BALOOT_QUALIFY") == "1",
               "requested_utc": utc(requested), "start_utc": utc(requested),
               "end_utc": None, "load1_start": None, "load1_end": None,
               "child_exit_code": None, "raw_exit_code": None,
               "suspended": False, "suspended_intervals": [], "loadgov_intervals": [],
               "loadgov_log_range": {"path": os.environ.get("BALOOT_LOADGOV_LOG", str(ROOT / "loadgov.log"))},
               "validity": "INVALID_UNKNOWN", "provenance_errors": version_errors, "process_tree": [],
               "tool_versions": {"start": start_versions, "end": None},
               "tool_versions_stable": False, "tool_version_status": "UNKNOWN_TOOL_VERSION"}
    receipt.update(state="running", exit_code=None, evidence_eligible=False, rerun_required=True)
    write_receipt(directory, receipt)
    child, ancestry, journal, lease = None, None, None, None
    errors = receipt["provenance_errors"]
    start, monotonic_start = requested, time.monotonic()
    def interrupted(signum, _frame):
        raise InterruptedError(f"heavy worker received signal {signum}")
    previous_handlers = {}
    for signum in (signal.SIGTERM, signal.SIGINT):
        previous_handlers[signum] = signal.signal(signum, interrupted)
    try:
        if lock_prefix is not None:
            receipt["slot_ownership"] = {"mode": "pending"}
            lease = SlotLease(lock_prefix, directory)
            lease.acquire(detach=detach)
            receipt.update(slot=lease.slot, slot_ownership=lease.provenance())
            (directory / "slot-waiting").unlink(missing_ok=True)
            state = directory / "state.tmp"
            state.write_text("running\n")
            state.replace(directory / "state")
            write_receipt(directory, receipt)
        if receipt["qualify"]:
            hold = Path(os.environ.get("BALOOT_LOADHOLD", str(ROOT / ".loadhold")))
            if not wait_for_headroom(hold):
                raise TimeoutError("qualification admission timed out after 1200 s; child not started")
        start, monotonic_start = time.time(), time.monotonic()
        receipt["start_utc"] = utc(start)
        receipt["load1_start"] = load1()
        journal = Journal(receipt["loadgov_log_range"]["path"])
        receipt["boot_id"] = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        ancestry = Ancestry(os.getpid())
        observed_identities = set()
        def observe():
            ancestry.sample()
            tree = ancestry.receipt_tree()
            identities = {(record["pid"], record["start_ticks"], tuple(record["relations"]))
                          for record in tree}
            if identities != observed_identities:
                observed_identities.clear()
                observed_identities.update(identities)
                receipt.update(process_tree=tree, last_observed_utc=utc())
                write_receipt(directory, receipt)
        gate_read, gate_write = os.pipe()
        try:
            # The same PID execs the command after its ancestry has been sampled.
            child_env = {**os.environ, "BALOOT_HEAVY_RECEIPT": str(directory / "receipt.json")}
            if lease is not None:
                child_env["HEAVY_SLOT_TOKEN"] = lease.token
            child = subprocess.Popen([sys.executable, "-B", __file__, "__exec", str(gate_read), *command],
                                     pass_fds=(gate_read,), env=child_env)
            receipt["child_pid"] = child.pid
            observe()
            os.write(gate_write, b"1")
        finally:
            os.close(gate_read)
            os.close(gate_write)
        while True:
            observe()
            if child.poll() is not None:
                # poll can observe an exit/STOP that happened after the previous
                # snapshot. Retain a final observation of still-live STOP roots.
                observe()
                break
            time.sleep(0.1)
    except Exception as exc:
        errors.append(f"run coverage failed: {type(exc).__name__}: {exc}")
        if receipt.get("slot_ownership", {}).get("mode") == "pending":
            receipt["slot_ownership"] = {"mode": "refused", "reason": str(exc)}
        if lock_prefix is not None:
            (directory / "admission-checked").touch()
    finally:
        if child is not None:
            if child.poll() is None:
                child.terminate()
            receipt["child_exit_code"] = receipt["raw_exit_code"] = child.wait()
        end = time.time()
        receipt.update(end_utc=utc(end), start_monotonic=monotonic_start,
                       end_monotonic=time.monotonic(), admission_wait_seconds=start - requested)
        try:
            receipt["load1_end"] = load1()
        except (OSError, ValueError) as exc:
            errors.append(f"end load unavailable: {exc}")
        if journal is not None and ancestry is not None:
            provenance = journal.finish(start, end, ancestry)
            errors.extend(provenance.pop("provenance_errors"))
            receipt.update(provenance, process_tree=ancestry.receipt_tree())
        end_versions, version_errors = tool_snapshot()
        errors.extend(version_errors)
        receipt["tool_versions"]["end"] = end_versions
        receipt["tool_versions_stable"] = (complete_tool_set(start_versions)
                                            and start_versions == end_versions)
        receipt.update(inspect_receipt(receipt))
        if errors and receipt["validity"] != "INVALID_SUSPENDED":
            receipt["validity"] = "INVALID_UNKNOWN"
        raw = receipt["child_exit_code"]
        if receipt["validity"] == "INVALID_SUSPENDED":
            rc = INVALID_SUSPENDED
        elif receipt["validity"] != "VALID" or raw is None:
            rc = INVALID_UNKNOWN
        else:
            rc = 128 - raw if raw < 0 else raw
            if rc in (INVALID_SUSPENDED, INVALID_UNKNOWN):
                rc = RESERVED_CHILD_EXIT
        receipt.update(exit_code=rc, rerun_required=receipt["validity"] != "VALID",
                       evidence_eligible=receipt["validity"] == "VALID",
                       state=receipt["validity"] if receipt["validity"] != "VALID"
                       else "succeeded" if rc == 0 else "failed")
        write_receipt(directory, receipt)
        print(f"heavy receipt={directory / 'receipt.json'} validity={receipt['validity']} "
              f"tools={receipt['tool_version_status']} stable={receipt['tool_versions_stable']} "
              f"raw_exit={raw} exit_code={rc}", file=sys.stderr, flush=True)
        if receipt["rerun_required"]:
            print("RERUN_REQUIRED: infrastructure-invalid attempt; retain this receipt and run a new attempt. "
                  "Neither pass nor fail evidence; suspension reruns are not outcome-conditioned retries.",
                  file=sys.stderr, flush=True)
        for signum, handler in previous_handlers.items():
            signal.signal(signum, handler)
        if lease is not None:
            lease.close()
    return rc


def async_job(directory, lock_prefix, command):
    """The detached observer owns completion as well as its receipt and lease."""
    rc = INVALID_UNKNOWN
    try:
        rc = execute(directory, None, command, lock_prefix=lock_prefix, detach=True)
    except Exception as exc:
        print(f"heavy observer failed: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
    rc = completion_exit(directory, rc)
    state = ("succeeded" if rc == 0 else "INVALID_SUSPENDED" if rc == INVALID_SUSPENDED
             else "INVALID_UNKNOWN" if rc == INVALID_UNKNOWN else "failed")
    for name, value in (("exit-code", str(rc)), ("state", state)):
        temporary = directory / (name + ".tmp")
        temporary.write_text(value + "\n")
        temporary.replace(directory / name)
    return rc


def main():
    if sys.argv[1:2] == ["__exec"]:
        descriptor = int(sys.argv[2])
        released = os.read(descriptor, 1)
        os.close(descriptor)
        if released != b"1":
            return 126
        try:
            os.execvp(sys.argv[3], sys.argv[3:])
        except OSError as exc:
            print(f"heavy command could not start: {exc}", file=sys.stderr)
            return 127 if isinstance(exc, FileNotFoundError) else 126
    if sys.argv[2] == "async":
        return async_job(Path(sys.argv[1]), sys.argv[3], sys.argv[4:])
    if sys.argv[2] == "auto":
        return execute(Path(sys.argv[1]), None, sys.argv[4:], lock_prefix=sys.argv[3])
    return execute(Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3:])


if __name__ == "__main__":
    sys.exit(main())
