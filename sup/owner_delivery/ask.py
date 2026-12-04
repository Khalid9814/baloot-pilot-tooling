"""Opt-in owner-request delivery through the canonical Telegram ask API."""

import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import time
import math
import psutil
from owner_record import atomic

FAILED = "owner-ask delivery failed"
UNCERTAIN = "owner-ask delivery uncertain; reconciliation required"
MISMATCH = "owner-ask receipt missing or mismatched"
RENEWAL_REFUSAL = "renewed reservation cannot reuse prior Bridge receipt"


def _is_digest(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def validate(delivery, invalid):
    statuses = ("inflight", "sent", "failed", "uncertain", FAILED, UNCERTAIN)
    ask = delivery["ask"]
    if (
        not isinstance(ask, dict) or ask.get("channel") != "ask"
        or type(ask.get("attempts")) is not int or not 0 <= ask["attempts"] <= 3
        or "attempt" in ask and (type(ask["attempt"]) is not int or ask["attempt"] < 1)
        or ask.get("status") not in statuses
        or "detail" in ask and not isinstance(ask["detail"], str)
        or ask.get("status") in ("inflight", "sent", "uncertain", FAILED, UNCERTAIN) and ask["attempts"] < 1
    ):
        invalid("invalid delivery receipt")
    if ask["status"] == "sent":
        receipt = ask.get("receipt")
        if (
            not isinstance(receipt, dict)
            or set(receipt) != {"question_id", "message_id", "question_sha256"}
            or not _is_digest(receipt.get("question_id"))
            or type(receipt.get("message_id")) != int or receipt["message_id"] <= 0
            or not _is_digest(receipt.get("question_sha256"))
        ):
            invalid("invalid delivery receipt")
    elif "receipt" in ask:
        invalid("invalid delivery receipt")
    child = ask.get("child")
    if child is not None and (
        not isinstance(child, dict) or set(child) != {"pid", "created", "deadline"}
        or type(child.get("pid")) is not int or child["pid"] <= 0
        or type(child.get("created")) not in (int, float) or not math.isfinite(child["created"])
        or type(child.get("deadline")) not in (int, float) or not math.isfinite(child["deadline"])
    ):
        invalid("invalid delivery child identity")


def enabled(state):
    marker = Path(state) / "owner-ask.enabled"
    return not marker.is_symlink() and marker.is_file()


def canonical(active):
    kind, pr, head = (active["kind"], active["pr"], active["head"])
    if kind == "GITHUB-APPROVAL":
        diff = active.get("diff")
        if not _is_digest(diff):
            raise ValueError("github approval requires exact diff")
        return (
            f"GITHUB-APPROVAL pr=#{pr} head={head} diff={diff}",
            f"توافق على تعديل .github في #{pr} head={head[:12]} diff={diff[:12]}؟",
        )
    if kind == "MERGE-APPROVAL":
        return (f"MERGE-APPROVAL pr=#{pr} head={head}", f"تدمج #{pr} head={head[:12]}؟")
    raise ValueError("request kind is not eligible for owner ask")


def script_path():
    return Path(__file__).resolve().parents[1] / "owner-ask.sh"


def _bridge(q, key, question, stdout=None, attempt=1):
    path = q.root / "owner-telegram-state.json"
    if path.is_symlink():
        return ("uncertain", None)
    try:
        if not path.exists():
            return ("missing", None)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return ("uncertain", None)
            raw = stream.read(1048577)
        if len(raw) > 1048576:
            return ("uncertain", None)
        state = json.loads(raw)
    except (OSError, ValueError, TypeError):
        return ("uncertain", None)
    if not isinstance(state, dict):
        return ("uncertain", None)
    questions = state.get("questions")
    if not isinstance(questions, dict):
        return ("uncertain", None)
    qid = hashlib.sha256(key.encode("utf-8")).hexdigest()
    storage_id = qid if attempt == 1 else f"{qid}:attempt:{attempt}"
    row = questions.get(storage_id)
    if row is None:
        return ("missing", None)
    if not isinstance(row, dict):
        return ("uncertain", None)
    if row.get("status") in ("sending", "uncertain"):
        return ("uncertain", None)
    qhash = hashlib.sha256(question.encode("utf-8")).hexdigest()
    mid = row.get("message_id")
    if (
        row.get("key") != key or row.get("question") != question or row.get("question_sha256") != qhash
        or row.get("id") != qid or row.get("status") not in ("sent", "recording", "answered")
        or type(mid) is not int or mid <= 0
    ):
        return ("uncertain", None)
    returned = None
    if stdout not in (None, b"", ""):
        try:
            returned = json.loads(stdout)
        except (ValueError, TypeError):
            return ("uncertain", None)
    if returned is not None and (
        not isinstance(returned, dict) or returned.get("question_id") != qid or returned.get("message_id") != mid
    ):
        return ("uncertain", None)
    return ("success", dict(question_id=qid, message_id=mid, question_sha256=qhash))


def prepare(q, data, delivery, active):
    key, question = canonical(active)
    attempt = active.get("attempt", 1)
    if type(attempt) is not int or attempt < 1:
        raise ValueError("invalid owner ask attempt")
    if delivery.get("marker") is not None:
        Path(delivery["marker"]).touch()
    ask = delivery.setdefault("ask", dict(channel="ask", attempts=0, status="failed"))
    ask["channel"] = "ask"
    ask["attempts"] += 1
    ask["status"] = "inflight"
    ask["attempt"] = attempt
    ask.pop("receipt", None)
    ask.pop("detail", None)
    delivery["channel"] = "ask"
    delivery["key"] = key
    delivery["ask_question"] = question
    q.save(data)
    script = script_path()
    command = ["bash", str(script), key, question]
    if attempt != 1:
        command.extend(("--attempt", str(attempt)))
    return (command, dict(os.environ, OWNER_APPROVAL_STATE=str(q.root)), key, question, attempt)


def finish(q, delivery, key, question, attempt, stdout, returncode, error=None):
    state, receipt = _bridge(q, key, question, stdout, attempt)
    ask = delivery["ask"]
    if state == "success":
        ask.update(status="sent", receipt=receipt)
        delivery["woken"] = True
        return "sent"
    if isinstance(error, subprocess.TimeoutExpired):
        ask["status"] = UNCERTAIN
        return UNCERTAIN
    if state == "missing" and (
        isinstance(error, OSError) or returncode not in (None, 0)
    ):
        ask["status"] = FAILED if ask["attempts"] >= 3 else "failed"
        return ask["status"]
    ask["status"] = UNCERTAIN
    ask["detail"] = MISMATCH
    return UNCERTAIN


def reconcile(q, delivery):
    key, question = (delivery["key"], delivery["ask_question"])
    ask = delivery["ask"]
    state, receipt = _bridge(q, key, question, attempt=ask.get("attempt", 1))
    if state == "success":
        ask.update(status="sent", receipt=receipt)
        delivery["woken"] = True
        return "sent"
    if state == "missing":
        ask["status"] = FAILED if ask["attempts"] >= 3 else "failed"
        return ask["status"]
    ask["status"] = UNCERTAIN
    ask["detail"] = MISMATCH
    return UNCERTAIN


def child_live(ask, now):
    """Unknown or matching child identity remains protected until its deadline."""
    child = ask.get("child")
    if not child or now >= child["deadline"]:
        return False
    try:
        process = psutil.Process(child["pid"])
        return (
            process.create_time() == child["created"]
            and process.is_running()
            and (process.status() not in (psutil.STATUS_ZOMBIE, psutil.STATUS_DEAD))
        )
    except psutil.NoSuchProcess:
        return False
    except (OSError, psutil.Error):
        return True


def _launch(command, env):
    return subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def _identity(active):
    active = active or {}
    return (
        active.get("kind"), active.get("pr"), active.get("head"), active.get("requested"), active.get("attempt", 1)
    )


def _spawn(q, identity, call):
    process = _launch(call[0], call[1])
    created = psutil.Process(process.pid).create_time()
    child = dict(pid=process.pid, created=created, deadline=time.time() + 30)
    with q.transaction():
        q.now = time.time()
        latest = q.load()
        active = latest["active"]
        current = active.get("delivery") if active else None
        same = _identity(active) == identity
        if same and current and (current.get("ask", {}).get("status") == "inflight"):
            current["ask"]["child"] = child
            q.save(latest)
    return process


def alert(q, status):
    severity = "CRIT" if status in (FAILED, UNCERTAIN) else "WARN"
    raw = (json.dumps(dict(severity=severity, reason=status)) + "\n").encode("utf-8")
    atomic(q.root / "enforcement-question-alert.json", raw)


def deliver_if_ask(q, revalidate=True, repo="/home/khalid/work/baloot-platform"):
    """Handle only pinned or newly opted-in requests; otherwise let wake delivery run."""
    from owner_requests import MalformedDelivery, _delivery_merge_lock

    with _delivery_merge_lock(q) as release_merge:
        if release_merge is None:
            return 0
        with q.transaction():
            try:
                data = q.load()
            except (OSError, ValueError, KeyError, TypeError, MalformedDelivery):
                return None
            active = data["active"]
            delivery = active.get("delivery") if active else None
            if not delivery or delivery.get("woken"):
                return None
            channel = delivery.get("channel")
            if channel is None:
                if delivery.get("inflight") or delivery.get("last_attempt") or delivery.get("attempts", 0) > 0:
                    delivery["channel"] = "wake"
                    q.save(data)
                    return None
                if active["kind"] not in ("GITHUB-APPROVAL", "MERGE-APPROVAL") or not enabled(q.root):
                    return None
                delivery["channel"] = "ask"
            elif channel != "ask":
                return None
            try:
                canonical(active)
            except ValueError as exc:
                alert(q, str(exc))
                return 1
            if q.expire(data):
                q.save(data)
                (q.root / "enforcement-question-alert.json").unlink(missing_ok=True)
                return 0
            if revalidate:
                try:
                    from merge_slot import collect, ruleset_execution

                    rows = collect(repo, q.root, active["pr"])
                    if any((r.get("collection_error") for r in rows)):
                        raise ValueError("readiness evidence unavailable")
                    execution = (
                        ruleset_execution(q.root, repo)
                        if active["kind"] == "OWN-RULESET-PRE"
                        or any((r.get("task_code") == "CI-READY-2-P1B3B" for r in rows))
                        else None
                    )
                    target = next((r for r in rows if r["number"] == active["pr"]), None)
                    if (
                        target
                        and active["kind"] == "GITHUB-APPROVAL"
                        and (target["head"] == active["head"])
                        and (not active.get("diff") or target.get("diff") != active["diff"])
                    ):
                        q.retire(data, active, "exact .github diff changed")
                        q.save(data)
                        return 0
                    q.refresh(data, rows, execution)
                    q.save(data)
                    if data["active"] is None:
                        return 0
                    active = data["active"]
                    delivery = active.get("delivery")
                except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
                    (q.root / "enforcement-question-alert.json").write_text(
                        json.dumps(dict(severity="WARN", reason=f"owner question readiness unavailable: {exc}")) + "\n"
                    )
                    return 1
            status = delivery.get("ask", {}).get("status")
            if delivery.get("woken") and status == "sent":
                return 0
            if status == "sent":
                delivery["woken"] = True
                (q.root / "enforcement-question-alert.json").unlink(missing_ok=True)
                q.save(data)
                return 0
            if status == "inflight":
                if child_live(delivery.get("ask", {}), time.time()):
                    return 0
                outcome = reconcile(q, delivery)
                if outcome == "sent":
                    (q.root / "enforcement-question-alert.json").unlink(missing_ok=True)
                else:
                    alert(q, outcome)
                q.save(data)
                return 0 if outcome == "sent" else 1
            if status in ("uncertain", UNCERTAIN, FAILED):
                alert(q, status)
                return 1
            try:
                key, question = canonical(active)
                attempt = active.get("attempt", 1)
                if type(attempt) is not int or attempt < 1:
                    raise ValueError("invalid owner ask attempt")
                if attempt > 1 and _bridge(q, key, question, attempt=attempt)[0] == "uncertain":
                    ask = delivery.setdefault("ask", dict(channel="ask", attempts=0, status="failed"))
                    ask.update(channel="ask", attempts=max(1, ask.get("attempts", 0) + 1), status=UNCERTAIN)
                    ask["detail"] = RENEWAL_REFUSAL
                    delivery["channel"] = "ask"
                    delivery["key"] = key
                    delivery["ask_question"] = question
                    delivery["ask"]["attempt"] = attempt
                    q.save(data)
                    alert(q, UNCERTAIN)
                    return 1
                call = prepare(q, data, delivery, active)
                identity = _identity(active)
                delivery["ask"]["child"] = dict(
                    pid=os.getpid(), created=psutil.Process().create_time(), deadline=time.time() + 30
                )
                q.save(data)
            except (OSError, ValueError, TypeError) as exc:
                alert(q, str(exc))
                return 1
        release_merge()
        try:
            process = _spawn(q, identity, call)
            if process is None:
                return 1
        except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
            with q.transaction():
                q.now = time.time()
                latest = q.load()
                current = (latest["active"] or {}).get("delivery")
                if current and current.get("ask", {}).get("status") == "inflight":
                    ask = current["ask"]
                    ask.pop("child", None)
                    ask["status"] = "failed" if ask["attempts"] < 3 else FAILED
                    q.save(latest)
                    status = ask["status"]
                else:
                    status = str(exc)
            alert(q, status)
            return 1
        error = None
        result = None
        try:
            try:
                stdout, _ = process.communicate(timeout=30)
            except subprocess.TimeoutExpired as exc:
                process.kill()
                process.communicate()
                error = exc
            if error is None:
                result = (stdout, process.returncode)
        except (OSError, subprocess.SubprocessError) as exc:
            error = exc
        with q.transaction():
            q.now = time.time()
            try:
                latest = q.load()
            except (OSError, ValueError, KeyError, TypeError):
                return 1
            current = latest["active"]
            current_id = _identity(current)
            current_delivery = (current or {}).get("delivery")
            if (
                current_id != identity or not current_delivery
                or current_delivery.get("channel") != "ask"
                or current_delivery.get("ask", {}).get("status") != "inflight"
            ):
                return 1
            outcome = finish(
                q,
                current_delivery,
                call[2],
                call[3],
                call[4],
                result[0] if result else None,
                result[1] if result else None,
                error,
            )
            current_delivery["ask"].pop("child", None)
            path = q.root / "enforcement-question-alert.json"
            if outcome == "sent":
                path.unlink(missing_ok=True)
            else:
                alert(q, outcome)
            q.save(latest)
            return 0 if outcome == "sent" else 1
