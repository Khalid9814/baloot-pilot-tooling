#!/usr/bin/env python3
"""One-budget central lease transaction around the publishing process."""

if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import argparse, fcntl, json, math, os, select, signal, subprocess, sys, time, shlex
from pathlib import Path
import psutil
from pr_lifecycle import apply_locked, save

CENTRAL_LOOKUP_TIMEOUT = 30
GRANT_STARTUP_OVERHEAD = 15


def identity(pid):
    return dict(
        pid=pid,
        boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
        created=psutil.Process(pid).create_time(),
        observed=time.time(),
    )


def publisher(command):
    return subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "--child", *command],
        stdin=subprocess.PIPE,
        start_new_session=True,
        text=True,
    )


def stop(child, deadline):
    if child is None or child.poll() is not None:
        return
    try:
        os.killpg(child.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        child.wait(timeout=min(5, max(0, deadline - time.monotonic())))
    except subprocess.TimeoutExpired:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            child.wait(timeout=min(5, max(0, deadline - time.monotonic())))
        except subprocess.TimeoutExpired:
            pass


def mutex(state, deadline):
    lock = (state / ".claimlock.mutex").open("a")
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return lock
        except BlockingIOError:
            if time.monotonic() >= deadline:
                lock.close()
                raise ValueError("publication claim mutex busy")
            time.sleep(min(0.05, max(0, deadline - time.monotonic())))


def work_time(deadline):
    remaining = max(0, deadline - time.monotonic())
    return max(0, remaining - min(10, remaining * 0.1))


def target(a, after=False, code=0, timeout=None):
    expected = getattr(a, "expected_head", None)
    if not expected:
        return
    row = json.loads(
        subprocess.check_output(
            ["gh", "api", f"repos/Khalid9814/baloot-platform/pulls/{a.pr}"],
            env=dict(os.environ, GH_NOCACHE="1"),
            timeout=timeout,
        )
    )
    if not isinstance(row, dict) or type(row.get("state")) is not str:
        raise ValueError("publication head observation invalid")
    head = row.get("head")
    if row["state"] == "open" and (
        not isinstance(head, dict) or not isinstance(head.get("sha"), str)
    ):
        raise ValueError("publication head observation invalid")
    actual = head["sha"] if row["state"] == "open" else None
    result = getattr(a, "result_head", None)
    wanted = (result or expected) if after and code == 0 else expected
    if actual != wanted and not (after and code and result and actual == result):
        if after:
            save(
                Path(a.state) / f"stale-publication-{a.pr}-{expected}.json",
                dict(
                    pr=a.pr,
                    head=expected,
                    reason="target moved during publication; owned output requires retirement/recovery",
                ),
            )
        raise ValueError("publication head superseded")


def acquire_target(a, deadline, after=False, code=0):
    lock = mutex(Path(a.state), deadline)
    try:
        if after:
            target(
                a,
                after=True,
                code=code,
                timeout=max(0.01, min(CENTRAL_LOOKUP_TIMEOUT, deadline - time.monotonic())),
            )
        return lock
    except BaseException:
        lock.close()
        raise


def remove_owned(path, saved):
    try:
        record = json.loads(path.read_text())
    except FileNotFoundError:
        raise ValueError("publication custody missing")
    if not isinstance(record, dict) or set(record) != {"host", "generation", "identity"}:
        raise ValueError("publication custody corrupt")
    if record["identity"] != saved:
        raise ValueError("publication custody changed")
    path.unlink()


def locked(a, deadline):
    from pr_lifecycle import pr_lifecycle_lock

    try:
        with pr_lifecycle_lock(Path(a.state), a.pr, deadline):
            return locked_custody(a, deadline)
    except ValueError as exc:
        if str(exc) == "publication lifecycle lock busy":
            raise ValueError("active publication custody") from exc
        raise


def locked_custody(a, deadline):
    state = Path(a.state)
    lease = dict(host=a.host, pid=a.pid, generation=a.generation)
    path = state / f"publication-{a.pr}.json"
    child = None
    saved = None
    from pr_lifecycle import publication_retired
    token = getattr(a, "lease_token_value", "")

    lock = mutex(state, deadline)
    try:
        apply_locked(state, a.pr, "check", lease=lease)
        if getattr(a, "lease_token", False):
            from claim_snapshot import validate_locked
            from repair_lifecycle.records import lease_identity

            identity_record = lease_identity(state, a.pr, lease)["identity"]
            holder = dict(
                host=a.host,
                pid=a.pid,
                boot_id=identity_record["boot"],
                start_time=identity_record["created"],
                claim_generation=a.generation,
            )
            validate_locked(state, a.pr, holder, token)
        target(a, timeout=max(0.01, min(CENTRAL_LOOKUP_TIMEOUT, deadline - time.monotonic())))
        if path.exists():
            if not publication_retired(state, a.pr):
                raise ValueError("active publication custody")
            path.unlink()
        if a.hold:
            saved = json.loads(a.publisher)
            if (
                not isinstance(saved, dict)
                or set(saved) != {"pid", "boot", "created", "observed"}
                or type(saved.get("pid")) is not int
                or not isinstance(saved.get("boot"), str)
                or type(saved.get("created")) not in (int, float)
            ):
                raise ValueError("publication receipt invalid")
        else:
            child = publisher(a.command)
            saved = identity(child.pid)
        save(path, dict(host=a.host, generation=a.generation, identity=saved))
    finally:
        lock.close()
    try:
        if a.hold:
            print("LEASE-GRANTED", flush=True)
            ready, _, _ = select.select([sys.stdin], [], [], min(155, work_time(deadline)))
            if not ready or sys.stdin.readline().strip() != "PUBLICATION-DONE":
                return 1
            lock = acquire_target(a, deadline, after=True)
            try:
                remove_owned(path, saved)
            finally:
                lock.close()
            return 0
        child.stdin.write("PUBLICATION-GO\n")
        child.stdin.flush()
        child.stdin.close()
        try:
            code = child.wait(timeout=min(120, work_time(deadline)))
            lock = acquire_target(a, deadline, after=True, code=code)
            try:
                remove_owned(path, saved)
            finally:
                lock.close()
            return code
        except subprocess.TimeoutExpired:
            raise ValueError("publication deadline exceeded; custody retained")
    finally:
        if child is not None:
            stop(child, min(deadline, time.monotonic() + 10))
            if (
                child.poll() is not None
                and child.returncode is not None
                and child.returncode >= 0
                and time.monotonic() < deadline
            ):
                # Successful/failed completed publishers have already gone through final observation.
                pass


def ssh_argv(value):
    argv = shlex.split(value)
    if len(argv) >= 3 and Path(argv[0]).name == "timeout":
        if not argv[1].isdigit():
            raise ValueError("invalid timeout wrapper")
        argv = argv[2:]
    if not argv:
        raise ValueError("SSH command required")
    return argv


def remote(a, deadline):
    child = publisher(a.command)
    server = None
    state = Path(a.state)
    path = state / f"publication-{a.pr}.json"
    try:
        remaining = max(1, int(math.ceil(deadline - time.monotonic())))
        argv = [
            "python3",
            str(Path(a.state).parent/'sup/lease-publish.py'),
            "--hold",
            "--budget-seconds",
            str(remaining),
            "--state",
            a.state,
            "--pr",
            str(a.pr),
            "--host",
            a.host,
            "--pid",
            str(a.pid),
            "--generation",
            a.generation,
            "--publisher",
            json.dumps(identity(child.pid), separators=(",", ":")),
        ]
        if getattr(a, "lease_token", False):
            argv.append("--lease-token")
        if a.expected_head:
            argv += ["--expected-head", a.expected_head]
        if a.result_head:
            argv += ["--result-head", a.result_head]
        ssh = ssh_argv(a.ssh)
        server = subprocess.Popen(
            [*ssh, shlex.join(argv)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, start_new_session=True
        )
        if getattr(a, "lease_token", False):
            server.stdin.write(a.lease_token_value + "\n")
            server.stdin.flush()
        remaining = max(0, deadline - time.monotonic())
        admission_wait = min(remaining, CENTRAL_LOOKUP_TIMEOUT + GRANT_STARTUP_OVERHEAD)
        ready, _, _ = select.select([server.stdout], [], [], admission_wait)
        if not ready or server.stdout.readline().strip() != "LEASE-GRANTED":
            raise ValueError("central lease publication not granted")
        child.stdin.write("PUBLICATION-GO\n")
        child.stdin.flush()
        child.stdin.close()
        until = min(deadline, time.monotonic() + 120)
        while child.poll() is None:
            if server.poll() is not None:
                raise ValueError("central publication connection lost; custody retained")
            if time.monotonic() >= until or work_time(deadline) <= 0:
                raise ValueError("publication deadline exceeded; custody retained")
            time.sleep(min(0.05, until - time.monotonic(), work_time(deadline)))
        if server.poll() is not None:
            raise ValueError("central publication connection lost; custody retained")
        server.stdin.write("PUBLICATION-DONE\n")
        server.stdin.flush()
        server.stdin.close()
        try:
            server.wait(timeout=min(30, max(0, deadline - time.monotonic())))
        except subprocess.TimeoutExpired:
            raise ValueError("central publication release unconfirmed; custody retained")
        if server.returncode:
            raise ValueError("central publication release unconfirmed; custody retained")
        return child.returncode
    finally:
        stop(child, min(deadline, time.monotonic() + 10))
        if server is not None:
            if server.poll() is None:
                try:
                    os.killpg(server.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    server.wait(timeout=min(5, max(0, deadline - time.monotonic())))
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(server.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    try:
                        server.wait(timeout=min(5, max(0, deadline - time.monotonic())))
                    except subprocess.TimeoutExpired:
                        pass


def budget_value(value):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError("budget must be an integer from 1 to 300")
    if str(number) != value or not 1 <= number <= 300:
        raise argparse.ArgumentTypeError("budget must be an integer from 1 to 300")
    return number


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--budget-seconds", type=budget_value, default=180)
    p.add_argument("--state", required=True)
    p.add_argument("--pr", required=True, type=int)
    p.add_argument("--host", required=True)
    p.add_argument("--pid", required=True, type=int)
    p.add_argument("--generation", required=True)
    p.add_argument("--lease-token", action="store_true")
    p.add_argument("--ssh")
    p.add_argument("--hold", action="store_true")
    p.add_argument("--publisher")
    p.add_argument("--expected-head")
    p.add_argument("--result-head")
    p.add_argument("command", nargs=argparse.REMAINDER)
    a = p.parse_args()
    if a.command[:1] == ["--"]:
        a.command = a.command[1:]
    deadline = time.monotonic() + a.budget_seconds
    try:
        if not a.lease_token:
            raise ValueError("claim lease token required")
        a.lease_token_value = os.environ.get("CLAIM_TOKEN", "")
        if not a.lease_token_value:
            a.lease_token_value = sys.stdin.readline().rstrip("\n")
        if not a.lease_token_value:
            raise ValueError("claim lease token required")
        return remote(a, deadline) if a.ssh else locked(a, deadline)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RecursionError,
        subprocess.SubprocessError,
        psutil.Error,
    ) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    if sys.argv[1:2] == ["--child"]:
        if not select.select([sys.stdin], [], [], 155)[0] or sys.stdin.readline().strip() != "PUBLICATION-GO":
            sys.exit(1)
        os.execvp(sys.argv[2], sys.argv[2:])
    sys.exit(main())
