"""Recovery and Bridge identity cases for opt-in owner asks."""

import hashlib
import json
import subprocess
import time
import threading
import psutil
import os
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch, Mock
from owner_delivery.defer import defer_delivery
from owner_delivery.ask import canonical
from sup.tests import test_p0_28_owner_delivery as delivery_fixtures
from sup.tests.test_enforce_0d import row
from owner_requests import TTL, Requests, _deliver, deliver_questions, publish_question


class FakeProcess:
    def __init__(self, stdout=b"", returncode=0, error=None):
        self.pid = os.getpid()
        self.stdout = stdout
        self.returncode = returncode
        self.error = error

    def communicate(self, timeout=None):
        if self.error:
            error, self.error = (self.error, None)
            raise error
        return self.stdout, b""

    def kill(self):
        pass


class OwnerAskBase:
    def setUp(self):
        delivery_fixtures.OwnerDeliveryBoundary.setUp(self)
        self.state.mkdir(parents=True, exist_ok=True)
        self.ask_script = self.state / "owner-ask-stub.sh"
        self.ask_script.write_text("#!/bin/bash\nexit 1\n")
        self.ask_script.chmod(448)
        self.script_patch = patch("owner_delivery.ask.script_path", return_value=self.ask_script)
        self.script_patch.start()
        self.addCleanup(self.script_patch.stop)
        self.launch_patch = patch("owner_delivery.ask._launch", side_effect=self.spawn)
        self.launch_patch.start()
        self.addCleanup(self.launch_patch.stop)

    def spawn(self, command, env=None):
        runner = subprocess.run
        if isinstance(runner, Mock):
            try:
                result = runner(command, env=env, check=False, capture_output=True, timeout=30)
            except subprocess.TimeoutExpired as error:
                return FakeProcess(error=error)
            return FakeProcess(result.stdout, result.returncode)
        return subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    @contextmanager
    def fresh_case(self):
        case = type(self)("runTest")
        case.setUp()
        try:
            yield case
        finally:
            case.doCleanups()

    def publish(self, kind="MERGE-APPROVAL", enabled=True, **row_fields):
        request = row(7, owner_merge=True, **row_fields)
        if kind == "GITHUB-APPROVAL":
            request = row(7, github=True, diff="d" * 64, **row_fields)
        if kind == "OWN-RULESET-PRE":
            request = row(7, task_code="CI-READY-2-P1B3B", **row_fields)
        self.r = request
        self.q._reserve(request, kind, [request])
        if enabled:
            (self.state / "owner-ask.enabled").touch()
        with defer_delivery():
            publish_question(self.root / "outbox", "Question", "base-key", ["fixture-wake"], state=self.state)
        return request

    def delivered(self, command, result=0, state="sent", stdout=True, **kwargs):
        self.probe_locks()
        key, question = command[2:4]
        attempt = int(command[command.index("--attempt") + 1]) if "--attempt" in command else 1
        qid = hashlib.sha256(key.encode()).hexdigest()
        qhash = hashlib.sha256(question.encode()).hexdigest()
        storage_id = qid if attempt == 1 else f"{qid}:attempt:{attempt}"
        if state:
            path = self.state / "owner-telegram-state.json"
            stored = json.loads(path.read_text()) if path.exists() else {"questions": {}}
            message_id = 90 + attempt
            stored["questions"][storage_id] = dict(
                id=qid, key=key, question=question, question_sha256=qhash,
                status=state, message_id=message_id
            )
            (self.state / "owner-telegram-state.json").write_text(json.dumps(stored))
        payload = json.dumps(dict(question_id=qid, message_id=90 + attempt)).encode() if stdout else b""
        return SimpleNamespace(returncode=result, stdout=payload)

    def mark_inflight(self):
        data = self.q.load()
        delivery = data["active"]["delivery"]
        key, question = canonical(data["active"])
        delivery.update(
            channel="ask", key=key, ask_question=question, ask=dict(channel="ask", attempts=1, status="inflight")
        )
        self.q.save(data)
        return data, delivery, key, question

    def watchdog(self):
        with patch("merge_slot.collect", return_value=[self.r]), patch(
            "merge_slot.ruleset_execution", return_value=None
        ):
            return deliver_questions(self.state, self.q.now)


class OwnerAskRecovery(OwnerAskBase, delivery_fixtures.OwnerDeliveryBoundary):
    def test_expired_reservation_gets_new_wake_identity(self):
        self.publish(enabled=False)
        with patch("owner_requests.subprocess.run", side_effect=self.completed_wake) as wake, patch(
            "owner_requests.time.time", side_effect=lambda: self.q.now
        ):
            self.assertEqual(self.watchdog(), 0)
            first = wake.call_args.args[0][1]
            self.assertEqual(_deliver(self.q, revalidate=False), 0)
            self.assertEqual(wake.call_count, 1, "an unexpired delivered reservation must not resend")
            self.q.now += TTL
            self.q._reserve(self.r, "MERGE-APPROVAL", [self.r])
            with defer_delivery():
                publish_question(
                    self.root / "outbox", "Question", "base-key", ["fixture-wake"], state=self.state
                )
            self.assertEqual(self.watchdog(), 0)

        self.assertEqual(wake.call_count, 2)
        self.assertNotEqual(first, self.q.load()["active"]["delivery"]["key"])
        self.assertEqual(wake.call_args_list[1].args[0][1], self.q.load()["active"]["delivery"]["key"])

    def test_bridge_mismatch_is_fail_closed_with_named_refusal(self):
        self.publish()
        def mismatch(command, **kwargs):
            qid = hashlib.sha256(command[2].encode()).hexdigest()
            (self.state / "owner-telegram-state.json").write_text(
                json.dumps(
                    {
                        "questions": {
                            qid: dict(
                                id=qid,
                                key=command[2],
                                question="different",
                                question_sha256="0" * 64,
                                status="sent",
                                message_id=91,
                            )
                        }
                    }
                )
            )
            return SimpleNamespace(returncode=0, stdout=b'{"question_id":"wrong","message_id":91}')
        with patch("owner_requests.subprocess.run", side_effect=mismatch):
            self.assertEqual(self.watchdog(), 1)
        ask = self.q.load()["active"]["delivery"]["ask"]
        self.assertEqual(ask["detail"], "owner-ask receipt missing or mismatched")
        self.assertEqual(ask["status"], "owner-ask delivery uncertain; reconciliation required")

    def test_malformed_ask_subdict_fails_load_closed(self):
        self.publish()
        with self.q.transaction():
            data = self.q.load()
            data["active"]["delivery"]["ask"] = dict(channel="wake", attempts=-1, status="sent")
            self.q.save(data)
        with self.assertRaisesRegex(ValueError, "invalid delivery receipt"):
            self.q.load()

    def test_github_without_full_diff_refuses_before_child(self):
        request = row(7, github=True, diff="")
        self.q._reserve(request, "GITHUB-APPROVAL", [request])
        (self.state / "owner-ask.enabled").touch()
        with defer_delivery():
            publish_question(self.root / "outbox", "Question", "base-key", ["fixture-wake"], state=self.state)
        with patch("owner_requests.subprocess.run") as run:
            self.assertEqual(self.watchdog(), 1)
        run.assert_not_called()
        self.assertIn(
            "github approval requires exact diff", (self.state / "enforcement-question-alert.json").read_text()
        )

    def test_bridge_success_receipts(self):
        cases = (("recording", True), ("answered", True), ("sent", False))
        for bridge_status, stdout in cases:
            with self.subTest(status=bridge_status, stdout=stdout):
                with self.fresh_case() as case:
                    case.publish()
                    with patch(
                        "owner_requests.subprocess.run",
                        side_effect=lambda c, **kw: case.delivered(
                            c, state=bridge_status, stdout=stdout
                        ),
                    ):
                        self.assertEqual(case.watchdog(), 0)
                    delivery = case.q.load()["active"]["delivery"]
                    self.assertEqual(delivery["ask"]["status"], "sent")
                    if not stdout:
                        self.assertEqual(
                            delivery["ask"]["receipt"]["question_sha256"],
                            hashlib.sha256("تدمج #7 head=aaaaaaaaaaaa؟".encode()).hexdigest(),
                        )

    def test_crash_inflight_without_bridge_row_waits_for_next_tick_to_retry(self):
        self.publish()
        _, delivery, key, question = self.mark_inflight()
        with patch("owner_requests.subprocess.run") as run:
            self.assertEqual(self.watchdog(), 1)
            run.assert_not_called()
        self.assertEqual(self.q.load()["active"]["delivery"]["ask"]["status"], "failed")
        with patch("owner_requests.subprocess.run", side_effect=lambda c, **kw: self.delivered(c)) as run:
            self.assertEqual(self.watchdog(), 0)
        run.assert_called_once()

    def test_symlinked_oversized_and_nonregular_bridge_state_are_uncertain(self):
        for mode in ("symlink", "oversized", "directory", "malformed", "nondict", "missing-questions"):
            with self.subTest(mode=mode):
                with self.fresh_case() as case:
                    case.publish()
                    path = case.state / "owner-telegram-state.json"
                    if mode == "symlink":
                        target = case.state / "target.json"
                        target.write_text("{}")
                        path.symlink_to(target)
                    elif mode == "oversized":
                        path.write_text(" " * 1048577)
                    elif mode == "directory":
                        path.mkdir()
                    elif mode == "malformed":
                        path.write_text("{")
                    elif mode == "missing-questions":
                        path.write_text("{}")
                    else:
                        path.write_text("null")
                    with patch(
                        "owner_requests.subprocess.run", return_value=SimpleNamespace(returncode=1, stdout=b"")
                    ) as run:
                        self.assertEqual(case.watchdog(), 1)
                    run.assert_called_once()
                    self.assertEqual(
                        case.q.load()["active"]["delivery"]["ask"]["status"],
                        "owner-ask delivery uncertain; reconciliation required",
                    )

    def test_valid_json_bridge_object_over_one_mib_is_uncertain(self):
        self.publish()
        key, question = canonical(self.q.load()["active"])
        qid = hashlib.sha256(key.encode()).hexdigest()
        payload = json.dumps(
            {
                "questions": {
                    qid: dict(
                        id=qid,
                        key=key,
                        question=question,
                        question_sha256=hashlib.sha256(question.encode()).hexdigest(),
                        status="sent",
                        message_id=91,
                    )
                },
                "padding": "x" * 1048600,
            }
        ).encode()
        path = self.state / "owner-telegram-state.json"
        path.write_bytes(payload)
        with patch("owner_requests.subprocess.run", return_value=SimpleNamespace(returncode=1, stdout=b"")):
            self.assertEqual(self.watchdog(), 1)
        self.assertEqual(
            self.q.load()["active"]["delivery"]["ask"]["status"],
            "owner-ask delivery uncertain; reconciliation required",
        )

    def test_nonregular_bridge_state_is_rejected_before_reading(self):
        self.publish()
        __import__("os").mkfifo(self.state / "owner-telegram-state.json")
        with patch("owner_delivery.ask.stat.S_ISREG", return_value=False) as regular, patch(
            "owner_requests.subprocess.run", return_value=SimpleNamespace(returncode=1, stdout=b"")
        ):
            self.assertEqual(self.watchdog(), 1)
        regular.assert_called_once()
        ask = self.q.load()["active"]["delivery"]["ask"]
        self.assertEqual(ask["status"], "owner-ask delivery uncertain; reconciliation required")

    def test_replaced_reservation_drops_outcome_and_uses_refreshed_clock(self):
        self.publish()
        initial = self.q.now
        original_load = Requests.load

        def replace(command, **kwargs):
            result = self.delivered(command, **kwargs)
            with self.q.transaction():
                data = original_load(self.q)
                data["active"]["head"] = "b" * 40
                self.q.save(data)
            return result

        with patch("owner_requests.time.time", return_value=initial + 10), patch(
            "owner_requests.subprocess.run", side_effect=replace
        ) as run:
            self.assertEqual(_deliver(self.q, revalidate=False), 1)
        run.assert_called_once()
        active = original_load(self.q)["active"]
        self.assertEqual(active["head"], "b" * 40)
        self.assertEqual(active["delivery"]["ask"]["status"], "inflight")
        self.assertEqual(self.q.now, initial + 10)

    def test_retired_reservation_discards_ask_outcome(self):
        self.publish()
        initial = self.q.now

        def retire(command, **kwargs):
            result = self.delivered(command, **kwargs)
            Requests(self.state, initial + 1).decision([row(7, head="b" * 40, owner_merge=True)])
            return result

        with patch("owner_requests.time.time", return_value=initial + 10), patch(
            "owner_requests.subprocess.run", side_effect=retire
        ) as run:
            self.assertEqual(_deliver(self.q, revalidate=False), 1)
        run.assert_called_once()
        data = self.q.load()
        self.assertIsNone(data["active"])
        self.assertEqual(data["retired"][-1]["delivery"]["ask"]["status"], "inflight")

    def test_concurrent_ask_waits_for_live_child_before_reconciliation(self):
        self.publish()
        entered = self.state / "child-entered"
        release = self.state / "child-release"
        self.ask_script.write_text(
            f'#!/bin/bash\ntouch "{entered}"\nwhile [ ! -e "{release}" ]; do sleep 0.02; done\nexit 1\n'
        )
        self.launch_patch.stop()
        result = []
        worker = threading.Thread(
            target=lambda: result.append(__import__("owner_requests")._deliver(self.q, revalidate=False))
        )
        worker.start()
        try:
            deadline = time.monotonic() + 5
            while not entered.exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertTrue(entered.exists(), "real ask child did not start")
            pending = self.q.load()["active"]["delivery"]["ask"]
            self.assertEqual(pending["status"], "inflight")
            self.assertTrue(psutil.Process(pending["child"]["pid"]).is_running())
            self.assertEqual(__import__("owner_requests")._deliver(self.q, revalidate=False), 0)
            self.assertEqual(self.q.load()["active"]["delivery"]["ask"]["status"], "inflight")
        finally:
            release.touch()
            worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result, [1])
        self.assertEqual(self.q.load()["active"]["delivery"]["ask"]["status"], "failed")

    def test_renewed_reservation_sends_fresh_and_retains_prior_bridge_row(self):
        self.publish()
        with patch("owner_requests.time.time", side_effect=lambda: self.q.now), patch(
            "owner_requests.subprocess.run", side_effect=self.delivered
        ) as send:
            self.assertEqual(self.watchdog(), 0)
            bridge_path = self.state / "owner-telegram-state.json"
            prior = bridge_path.read_bytes()
            self.q.now += TTL
            self.q._reserve(self.r, "MERGE-APPROVAL", [self.r])
            with defer_delivery():
                publish_question(self.root / "outbox", "Question", "base-key", ["fixture-wake"], state=self.state)
            self.assertEqual(self.watchdog(), 0)
        self.assertEqual(send.call_count, 2)
        renewed = json.loads(bridge_path.read_text())
        original = json.loads(prior)
        key, _ = canonical(self.q.load()["active"])
        qid = hashlib.sha256(key.encode()).hexdigest()
        self.assertEqual(renewed["questions"][qid], original["questions"][qid])
        self.assertIn(f"{qid}:attempt:2", renewed["questions"])
        self.assertNotEqual(
            renewed["questions"][qid]["message_id"],
            renewed["questions"][f"{qid}:attempt:2"]["message_id"],
        )
        delivery = self.q.load()["active"]["delivery"]
        self.assertEqual(delivery["ask"]["status"], "sent")
        self.assertTrue(delivery["woken"])

    def test_renewal_refusal_is_recorded_for_sending_or_uncertain_attempt_two_row(self):
        from owner_delivery.ask import RENEWAL_REFUSAL, UNCERTAIN

        for status in ("sending", "uncertain"):
            with self.subTest(status=status), self.fresh_case() as case:
                case.publish()
                with patch("owner_requests.time.time", side_effect=lambda: case.q.now), patch(
                    "owner_requests.subprocess.run", side_effect=case.delivered
                ):
                    self.assertEqual(case.watchdog(), 0)
                    case.q.now += TTL
                    case.q._reserve(case.r, "MERGE-APPROVAL", [case.r])
                    with defer_delivery():
                        publish_question(
                            case.root / "outbox",
                            "Question",
                            "base-key",
                            ["fixture-wake"],
                            state=case.state,
                        )

                key, question = canonical(case.q.load()["active"])
                qid = hashlib.sha256(key.encode()).hexdigest()
                state_path = case.state / "owner-telegram-state.json"
                stored = json.loads(state_path.read_text())
                stored["questions"][f"{qid}:attempt:2"] = dict(
                    id=qid,
                    key=key,
                    question=question,
                    question_sha256=hashlib.sha256(question.encode()).hexdigest(),
                    nonce="c" * 32,
                    chat_id=123,
                    status=status,
                )
                state_path.write_text(json.dumps(stored))

                self.assertEqual(case.watchdog(), 1)
                ask = case.q.load()["active"]["delivery"]["ask"]
                self.assertEqual(ask["status"], UNCERTAIN)
                self.assertEqual(ask["detail"], RENEWAL_REFUSAL)

    def test_reconcile_attempt_two_does_not_accept_attempt_one_receipt(self):
        self.publish()
        with patch("owner_requests.time.time", side_effect=lambda: self.q.now), patch(
            "owner_requests.subprocess.run", side_effect=self.delivered
        ):
            self.assertEqual(self.watchdog(), 0)
            self.q.now += TTL
            self.q._reserve(self.r, "MERGE-APPROVAL", [self.r])
            with defer_delivery():
                publish_question(
                    self.root / "outbox", "Question", "base-key", ["fixture-wake"], state=self.state
                )
        data = self.q.load()
        active = data["active"]
        delivery = active["delivery"]
        key, question = canonical(active)
        delivery.update(channel="ask", key=key, ask_question=question)
        delivery["ask"] = dict(channel="ask", attempts=1, attempt=2, status="inflight")
        self.q.save(data)

        self.assertEqual(self.watchdog(), 1)
        recovered = self.q.load()["active"]["delivery"]["ask"]
        self.assertEqual(recovered["status"], "failed")
        self.assertNotIn("receipt", recovered)
