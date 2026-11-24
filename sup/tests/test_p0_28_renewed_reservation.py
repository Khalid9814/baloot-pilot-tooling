"""Attempt-indexed Telegram Bridge rows for renewed owner asks."""

import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import Mock, patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import owner_telegram as tg


class FakeTransport:
    def __init__(self):
        self.sent = []

    def __call__(self, method, payload):
        self.sent.append((method, payload.copy()))
        return {
            "message_id": 700 + len(self.sent),
            "chat": {"id": 123},
            "text": payload["text"],
        }


class RenewedReservation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root / "state"
        self.state.mkdir()
        self.config = self.root / "telegram.env"
        self.config.write_text("TELEGRAM_BOT_TOKEN=FAKE_TOKEN\nTELEGRAM_CHAT_ID=123\n")
        self.config.chmod(0o600)
        self.transport = FakeTransport()
        self.bridge = tg.Bridge(
            self.state,
            self.root / "ledger",
            self.root / "chain.tsv",
            self.root / "plan.json",
            self.config,
            transport=self.transport,
            sleep=lambda _: None,
        )
        self.key = "MERGE-APPROVAL pr=#7 head=" + "a" * 40
        self.question = "تدمج #7 head=aaaaaaaaaaaa؟"

    def test_attempt_matrix_preserves_canonical_identity_and_sends_once_per_attempt(self):
        rows = []
        for attempt in range(1, 9):
            row = self.bridge.ask(self.key, self.question, attempt=attempt)
            repeated = self.bridge.ask(self.key, self.question, attempt=attempt)
            self.assertEqual(repeated, row)
            rows.append(row)

        qid = hashlib.sha256(self.key.encode("utf-8")).hexdigest()
        qhash = hashlib.sha256(self.question.encode("utf-8")).hexdigest()
        self.assertEqual(
            sum(payload["text"] == self.question for method, payload in self.transport.sent),
            8,
        )
        self.assertEqual({row["id"] for row in rows}, {qid})
        self.assertEqual({row["question_sha256"] for row in rows}, {qhash})
        self.assertEqual({row["key"] for row in rows}, {self.key})
        self.assertEqual({row["question"] for row in rows}, {self.question})
        self.assertEqual(len({row["nonce"] for row in rows}), 8)
        self.assertEqual(len({row["message_id"] for row in rows}), 8)
        state = json.loads(self.bridge.store.read_text())
        self.assertEqual(len(state["questions"]), 8)
        self.assertIn(qid, state["questions"])
        for attempt in range(2, 9):
            self.assertIn(f"{qid}:attempt:{attempt}", state["questions"])

    def test_attempt_one_keeps_legacy_storage_and_two_argument_cli_default(self):
        row = self.bridge.ask(self.key, self.question)
        qid = hashlib.sha256(self.key.encode("utf-8")).hexdigest()
        self.assertEqual(set(json.loads(self.bridge.store.read_text())["questions"]), {qid})
        self.assertEqual(row["id"], qid)

    def test_attempt_one_uncertain_refusal_keeps_legacy_message(self):
        for status in ("sending", "uncertain"):
            with self.subTest(status=status):
                row = self.bridge.ask(self.key + status, self.question)
                data = self.bridge.load()
                data["questions"][row["id"]]["status"] = status
                self.bridge.save(data)
                with self.assertRaises(tg.Refused) as caught:
                    self.bridge.ask(self.key + status, self.question)
                self.assertEqual(
                    str(caught.exception),
                    "delivery blocked after failed/uncertain attempt; operator reconciliation required",
                )

    def test_renewal_preserves_each_terminal_old_row_byte_for_byte(self):
        for status in ("sent", "recording", "answered"):
            with self.subTest(status=status):
                old = self.bridge.ask(self.key + status, self.question)
                key = self.key + status
                storage_id = hashlib.sha256(key.encode("utf-8")).hexdigest()
                data = self.bridge.load()
                data["questions"][storage_id]["status"] = status
                data["questions"][storage_id]["pending"] = {"update_id": 9}
                data["questions"][storage_id]["receipt"] = {"line": 4}
                self.bridge.save(data)
                before = self.bridge.load()["questions"][storage_id].copy()
                self.bridge.ask(key, self.question, attempt=2)
                after = self.bridge.load()["questions"][storage_id]
                self.assertEqual(after, before)
                self.assertEqual(old["id"], storage_id)

    def test_invalid_attempts_refuse_before_sending(self):
        for attempt in (0, -1, True, "2"):
            with self.subTest(attempt=attempt):
                with self.assertRaisesRegex(tg.Refused, "invalid owner ask attempt"):
                    self.bridge.ask(self.key, self.question, attempt=attempt)
        self.assertEqual(self.transport.sent, [])

    def test_public_ask_cli_forwards_attempt_and_preserves_two_argument_default(self):
        bridge = Mock()
        bridge.ask.return_value = {"id": "a" * 64, "message_id": 73}
        for args, expected in (
            (["ask", "key", "question"], 1),
            (["ask", "key", "question", "--attempt", "2"], 2),
        ):
            with self.subTest(args=args):
                with patch.object(sys, "argv", ["owner_telegram.py"] + args), patch.object(
                    tg, "Bridge", return_value=bridge
                ):
                    self.assertEqual(tg.main(), 0)
                self.assertEqual(bridge.ask.call_args.args, ("key", "question"))
                self.assertEqual(bridge.ask.call_args.kwargs, {"attempt": expected})
        for malformed in ("0", "-1", "word", "2.0"):
            with self.subTest(attempt=malformed):
                bridge.ask.reset_mock()
                with patch.object(
                    sys, "argv", ["owner_telegram.py", "ask", "key", "question", "--attempt", malformed]
                ), patch.object(tg, "Bridge", return_value=bridge), redirect_stdout(io.StringIO()):
                    self.assertEqual(tg.main(), 1)
                bridge.ask.assert_not_called()

    def test_owner_ask_wrapper_forwards_attempt_and_refuses_three_arguments(self):
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        capture = self.root / "argv"
        python = bin_dir / "python3"
        python.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$CAPTURE"\n')
        python.chmod(0o755)
        env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ["PATH"])
        env["CAPTURE"] = str(capture)
        wrapper = SUP / "owner-ask.sh"

        forwarded = subprocess.run(
            ["bash", str(wrapper), "KEY", "QUESTION", "--attempt", "2"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(forwarded.returncode, 0)
        self.assertEqual(
            capture.read_text().splitlines(),
            [str(SUP / "owner_telegram.py"), "ask", "KEY", "QUESTION", "--attempt", "2"],
        )

        refused = subprocess.run(
            ["bash", str(wrapper), "KEY", "QUESTION", "--attempt"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(refused.returncode, 2)
        self.assertIn("usage:", refused.stderr)

    def test_cli_attempt_refusal_text_is_stable(self):
        stderr = io.StringIO()
        with patch.object(
            sys, "argv", ["owner_telegram.py", "ask", "key", "question", "--attempt", "0"]
        ), patch.object(tg, "Bridge", return_value=Mock()), redirect_stderr(stderr):
            self.assertEqual(tg.main(), 1)
        self.assertEqual(stderr.getvalue(), "owner Telegram command refused; see protected audit log\n")

    def test_renewed_uncertain_row_blocks_replay_and_preserves_old_row(self):
        old = self.bridge.ask(self.key, self.question)
        path = self.bridge.store
        before = json.loads(path.read_text())
        qid = hashlib.sha256(self.key.encode("utf-8")).hexdigest()
        data = before
        data["questions"][f"{qid}:attempt:2"] = dict(
            id=qid,
            key=self.key,
            question=self.question,
            question_sha256=hashlib.sha256(self.question.encode("utf-8")).hexdigest(),
            nonce="b" * 32,
            chat_id=123,
            status="uncertain",
        )
        self.bridge.save(data)
        sent_count = len(self.transport.sent)
        with self.assertRaisesRegex(tg.Refused, "delivery failed/uncertain; automatic resend disabled"):
            self.bridge.ask(self.key, self.question, attempt=2)
        after = json.loads(path.read_text())
        self.assertEqual(after["questions"][qid], old)
        self.assertEqual(len(self.transport.sent), sent_count)

    def test_callback_nonce_selects_its_attempt_and_checks_telegram_message(self):
        question = "S1 approve?"
        first = self.bridge.ask("S1", question, attempt=1)
        second = self.bridge.ask("S1", question, attempt=2)
        data = self.bridge.load()
        update = {
            "callback_query": {
                "id": "callback-2",
                "from": {"id": 123},
                "data": "ot:" + second["nonce"] + ":a",
                "message": {
                    "message_id": second["message_id"],
                    "chat": {"id": 123},
                    "text": question,
                },
            }
        }
        update["callback_query"]["data"] = "ot:" + first["nonce"] + ":a"
        update["callback_query"]["message"]["message_id"] = first["message_id"]
        first_selected, _ = self.bridge.button_reply(data, update)
        self.assertEqual(first_selected["message_id"], first["message_id"])
        update["callback_query"]["data"] = "ot:" + second["nonce"] + ":a"
        update["callback_query"]["message"]["message_id"] = second["message_id"]
        selected, _ = self.bridge.button_reply(data, update)
        self.assertEqual(selected["message_id"], second["message_id"])
        update["callback_query"]["message"]["message_id"] = first["message_id"]
        with self.assertRaisesRegex(tg.Refused, "message-id"):
            self.bridge.button_reply(data, update)

    def test_callback_reply_refuses_zero_or_multiple_nonce_rows(self):
        question = "S1 approve?"
        request = self.bridge.ask("S1", question)
        update = {
            "callback_query": {
                "id": "callback-zero",
                "from": {"id": 123},
                "data": "ot:" + request["nonce"] + ":a",
                "message": {
                    "message_id": request["message_id"],
                    "chat": {"id": 123},
                    "text": question,
                },
            }
        }
        data = self.bridge.load()
        data["questions"].pop(request["id"])
        with self.assertRaisesRegex(tg.Refused, "nonce"):
            self.bridge.button_reply(data, update)

        data["questions"][request["id"]] = request.copy()
        other = request.copy()
        other["message_id"] += 100
        data["questions"][request["id"] + ":duplicate"] = other
        with self.assertRaisesRegex(tg.Refused, "nonce"):
            self.bridge.button_reply(data, update)

    def test_typed_reply_routes_two_live_attempt_rows_and_accepts_both_answers(self):
        question = "What is the acceptance evidence?"
        first = self.bridge.ask("S1", question, attempt=1)
        second = self.bridge.ask("S1", question, attempt=2)
        self.assertNotEqual(first["message_id"], second["message_id"])
        updates = []
        for update_id, message_id, request in (
            (10, 801, first),
            (11, 802, second),
        ):
            updates.append(
                {
                    "update_id": update_id,
                    "message": {
                        "message_id": message_id,
                        "from": {"id": 123},
                        "chat": {"id": 123},
                        "text": "The cited source confirms the check passed.",
                        "reply_to_message": {
                            "message_id": request["message_id"],
                            "chat": {"id": 123},
                            "text": question,
                        },
                    },
                }
            )

        # Polling resolves each message_id across both rows; recovery leases each row key separately.
        self.bridge.receive_updates(updates)
        after = self.bridge.load()
        self.assertEqual(after["questions"][first["id"]]["pending"]["update_id"], 10)
        self.assertEqual(after["questions"][f'{first["id"]}:attempt:2']["pending"]["update_id"], 11)
        self.assertEqual(after["questions"][first["id"]]["status"], "recording")
        self.assertEqual(after["questions"][f'{first["id"]}:attempt:2']["status"], "recording")

    def test_two_live_buttons_can_both_be_answered_independently(self):
        question = "S1 approve?"
        first = self.bridge.ask("S1", question, attempt=1)
        second = self.bridge.ask("S1", question, attempt=2)
        updates = []
        for update_id, request in ((10, first), (11, second)):
            updates.append(
                {
                    "update_id": update_id,
                    "callback_query": {
                        "id": f"callback-{update_id}",
                        "from": {"id": 123},
                        "data": "ot:" + request["nonce"] + ":a",
                        "message": {
                            "message_id": request["message_id"],
                            "chat": {"id": 123},
                            "text": question,
                        },
                    },
                }
            )

        # Accepted: polling.py:14,25 scans per-row receipts/update IDs; recovery.py:55-57 requires one grant row.
        self.bridge.receive_updates(updates)
        after = self.bridge.load()
        self.assertEqual(after["questions"][first["id"]]["pending"]["update_id"], 10)
        self.assertEqual(after["questions"][f'{first["id"]}:attempt:2']["pending"]["update_id"], 11)
        self.assertEqual(after["questions"][first["id"]]["status"], "recording")
        self.assertEqual(after["questions"][f'{first["id"]}:attempt:2']["status"], "recording")

    def test_typed_reply_refuses_zero_or_multiple_message_rows(self):
        question = "S1 approve?"
        request = self.bridge.ask("S1", question)
        update = {
            "message": {
                "message_id": 801,
                "from": {"id": 123},
                "chat": {"id": 123},
                "text": "approve",
                "reply_to_message": {
                    "message_id": request["message_id"],
                    "chat": {"id": 123},
                    "text": question,
                },
            }
        }
        data = self.bridge.load()
        data["questions"].pop(request["id"])
        with self.assertRaisesRegex(tg.Refused, "reply-question"):
            self.bridge.typed_reply(data, update)

        data["questions"][request["id"]] = request.copy()
        other = request.copy()
        other["nonce"] = "c" * 32
        data["questions"][request["id"] + ":duplicate"] = other
        with self.assertRaisesRegex(tg.Refused, "reply-question"):
            self.bridge.typed_reply(data, update)


if __name__ == "__main__":
    unittest.main()
