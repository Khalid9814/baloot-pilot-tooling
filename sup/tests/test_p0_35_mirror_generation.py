"""Contract tests for pair-bound escalation mirror generations."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from sup.claim_outcomes import mirror_generation as generation


class EscalationMirrorGeneration(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.state = Path(self.temp.name) / "baloot-state"
        self.state.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def publish(self, marker=b"marker", notes=b"notes", incident="incident"):
        return generation.publish(self.state, "726", incident, generation.frame(marker, notes))

    def run_shell(self, ssh_body, corrupt_outcomes=False):
        worker = Path(self.temp.name) / "worker"
        central = Path(self.temp.name) / "central"
        source = Path(__file__).resolve().parents[2]
        shutil.copytree(source / "sup/claim_outcomes", worker / "sup/claim_outcomes")
        shutil.copytree(source / "sup/scope_production", worker / "sup/scope_production")
        shutil.copy2(source / "sup/plan_records.py", worker / "sup/plan_records.py")
        shutil.copytree(source / "sup/claim_outcomes", central / "sup/claim_outcomes")
        shutil.copytree(source / "sup/scope_production", central / "sup/scope_production")
        shutil.copy2(source / "sup/plan_records.py", central / "sup/plan_records.py")
        state = worker / "baloot-state"
        remote = central / "baloot-state"
        state.mkdir(parents=True)
        remote.mkdir(parents=True)
        (state / "ESCALATE-726").write_bytes(b"marker")
        (state / "repair-notes-726.md").write_bytes(b"notes")
        if corrupt_outcomes:
            (state / "claim-outcomes.sqlite3").write_bytes(b"not a sqlite database")
        call_log = Path(self.temp.name) / "ssh-calls"
        script = "KW_SSH() { printf x >> '" + str(call_log) + "'; "
        script += ssh_body + "; }\n"
        script += 'source "$MIRROR_SCRIPT"\nlog() { :; }\nmirror_esc 726\n'
        env = {**os.environ, "D": str(worker), "S": str(state), "KW_S": str(remote),
               "KW_SSH": "KW_SSH", "BALOOT_HOST": "sknana",
               "MIRROR_SCRIPT": str(source / "sup/prep/mirror-escalation.sh"),
               "PYTHONDONTWRITEBYTECODE": "1"}
        result = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                                timeout=60, env=env)
        return result, state, remote, call_log

    def test_shell_publishes_one_remote_generation(self):
        result, _, remote, call_log = self.run_shell('eval "$1"')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((remote / "ESCALATE-726").read_bytes(), b"marker")
        self.assertEqual((remote / "repair-notes-726.md").read_bytes(), b"notes")
        self.assertTrue((remote / "mirror-generations/726/current.json").is_file())
        self.assertEqual(call_log.read_text(), "x")

    def test_shell_publish_failure_keeps_pending(self):
        result, state, _, _ = self.run_shell("return 1")
        self.assertEqual(result.returncode, 1)
        import sqlite3
        connection = sqlite3.connect(state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute("SELECT delivery FROM outcomes").fetchone()[0], "pending")

    def test_shell_rejects_mismatched_receipt_and_keeps_pending(self):
        body = ('eval "$1" | python3 -c \'import json,sys; row=json.load(sys.stdin); '
                'row["notes_sha256"]="0"*64; print(json.dumps(row))\'')
        result, state, _, _ = self.run_shell(body)
        self.assertEqual(result.returncode, 1)
        import sqlite3
        connection = sqlite3.connect(state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute("SELECT delivery FROM outcomes").fetchone()[0], "pending")

    def test_shell_legacy_fallback_handles_absence_and_old_central_cli(self):
        body = ('case "$1" in *mirror-publish*) return 127 ;; '
                '*) eval "$1" ;; esac')
        result, _, remote, call_log = self.run_shell(body)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertGreater(len(call_log.read_text()), 1)
        self.assertFalse((remote / "mirror-generations/726/current.json").exists())
        self.assertEqual((remote / "ESCALATE-726").read_bytes(), b"marker")

    def test_shell_bookkeeping_failure_still_publishes_both_files(self):
        result, _, remote, _ = self.run_shell('eval "$1"', corrupt_outcomes=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((remote / "ESCALATE-726").read_bytes(), b"marker")
        self.assertEqual((remote / "repair-notes-726.md").read_bytes(), b"notes")
        self.assertFalse((remote / "mirror-generations/726/current.json").exists())

    def test_projection_failure_keeps_generation_readable(self):
        self.publish(marker=b"old", notes=b"old notes")
        original = generation.atomic

        def fail_marker(path, raw):
            if Path(path).name == "ESCALATE-726":
                raise OSError("injected projection failure")
            return original(path, raw)

        with patch.object(generation, "atomic", side_effect=fail_marker):
            with self.assertRaises(ValueError) as caught:
                self.publish(marker=b"new", notes=b"new notes", incident="next")
        self.assertEqual(str(caught.exception), "mirror generation storage write refused")
        self.assertEqual(generation.read_generation(self.state, 726)["marker"], b"new")
        self.assertEqual((self.state / "ESCALATE-726").read_bytes(), b"old")

    def test_storage_write_refusal_returns_no_receipt(self):
        with patch.object(generation, "immutable", side_effect=OSError("injected")):
            with self.assertRaises(ValueError) as caught:
                self.publish()
        self.assertEqual(str(caught.exception), "mirror generation storage write refused")
        self.assertFalse((self.state / "mirror-generations/726/current.json").exists())

    def test_capture_publish_and_read_bind_both_members(self):
        receipt = self.publish()
        row = generation.read_generation(self.state, 726)
        self.assertEqual(row["marker"], b"marker")
        self.assertEqual(row["notes"], b"notes")
        self.assertEqual(receipt["marker_sha256"], hashlib.sha256(b"marker").hexdigest())
        self.assertEqual(receipt["notes_sha256"], hashlib.sha256(b"notes").hexdigest())
        prior = receipt["generation"]
        self.assertNotEqual(self.publish(notes=b"changed")["generation"], prior)

    def test_central_projection_matches_generation(self):
        self.publish()
        row = generation.read_generation(self.state, 726)
        self.assertEqual((self.state / "ESCALATE-726").read_bytes(), row["marker"])
        self.assertEqual((self.state / "repair-notes-726.md").read_bytes(), row["notes"])
        (self.state / "ESCALATE-726").rename(self.state / "ESCALATE-726.handled")
        self.publish(marker=b"again")
        self.assertEqual((self.state / "ESCALATE-726").read_bytes(), b"again")

    def test_missing_notes_do_not_reuse_previous_generation(self):
        self.publish()
        receipt = generation.publish(self.state, "726", "next", generation.frame(b"new"))
        row = generation.read_generation(self.state, 726)
        self.assertIsNone(row["notes"])
        self.assertIsNone(receipt["notes_sha256"])
        self.assertEqual((self.state / "repair-notes-726.md").read_bytes(), b"notes")

    def test_missing_pointer_reports_no_generation(self):
        self.assertIsNone(generation.read_generation(self.state, 726))
        self.assertFalse((self.state / "mirror-generations").exists())

    def test_malformed_and_oversize_frames_refuse_exactly(self):
        for raw, expected in ((b"x", "mirror generation frame is malformed"),
                              (struct.pack(">II", 0, generation.ABSENT),
                               "mirror generation frame is malformed"),
                              (b"x" * (generation.FRAME_LIMIT + 1),
                               "mirror generation frame exceeds byte limit")):
            with self.assertRaises(ValueError) as caught:
                generation.decode_frame(raw)
            self.assertEqual(str(caught.exception), expected)

    def test_member_path_escape_is_refused(self):
        receipt = self.publish()
        pointer = self.state / "mirror-generations" / "726" / "current.json"
        manifest_path = (self.state / "mirror-generations" / "726" / "generations" /
                         receipt["generation"] / "manifest.json")
        manifest = json.loads(manifest_path.read_bytes())
        manifest["marker_path"] = "../../escape"
        manifest_path.write_text(json.dumps(manifest))
        with self.assertRaises(ValueError) as caught:
            generation.read_generation(self.state, 726)
        self.assertEqual(str(caught.exception), "mirror generation member path is invalid")

    def test_pointer_failure_preserves_prior_generation_and_pending(self):
        first = self.publish()
        pointer = self.state / "mirror-generations" / "726" / "current.json"
        before = pointer.read_bytes()
        with patch.object(generation, "atomic", side_effect=OSError("injected")):
            with self.assertRaises(ValueError) as caught:
                self.publish(marker=b"next", incident="next")
        self.assertEqual(str(caught.exception), "mirror generation pointer replace failed")
        self.assertEqual(pointer.read_bytes(), before)
        self.assertEqual(generation.read_generation(self.state, 726)["generation"], first["generation"])

    def test_generation_members_are_mode_0600_and_immutable(self):
        receipt = self.publish()
        root = self.state / "mirror-generations" / "726" / "generations" / receipt["generation"]
        for path in root.iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        pointer = self.state / "mirror-generations/726/current.json"
        self.assertEqual(pointer.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(ValueError):
            generation.immutable(root / "ESCALATE-726", b"xxxxxx")

    def test_symlink_dangling_directory_and_fifo_are_refused(self):
        link = self.state / "link"
        link.symlink_to(self.state / "missing")
        with self.assertRaises(ValueError) as caught:
            generation.capture(link)
        self.assertEqual(str(caught.exception), "mirror generation input is not a regular file")
        regular = self.state / "regular"
        regular.write_bytes(b"marker")
        link.unlink()
        link.symlink_to(regular)
        with self.assertRaises(ValueError) as caught:
            generation.capture(link)
        self.assertEqual(str(caught.exception), "mirror generation input is not a regular file")
        directory = self.state / "directory"
        directory.mkdir()
        with self.assertRaises(ValueError) as caught:
            generation.capture(directory)
        self.assertEqual(str(caught.exception), "mirror generation input is not a regular file")
        fifo = self.state / "fifo"
        os.mkfifo(fifo)
        started = time.monotonic()
        with self.assertRaises(ValueError) as caught:
            generation.capture(fifo)
        self.assertEqual(str(caught.exception), "mirror generation input is not a regular file")
        self.assertLess(time.monotonic() - started, 1)

    def test_member_path_escape_is_refused_with_exact_path_message(self):
        receipt = self.publish()
        root = self.state / "mirror-generations" / "726" / "generations" / receipt["generation"]
        path = root / "manifest.json"
        manifest = json.loads(path.read_bytes())
        manifest["marker_path"] = "../../outside"
        path.write_text(json.dumps(manifest))
        with self.assertRaises(ValueError) as caught:
            generation.read_generation(self.state, 726)
        self.assertEqual(str(caught.exception), "mirror generation member path is invalid")

    def test_member_and_manifest_limits_accept_cap_and_refuse_cap_plus_one(self):
        marker = b"m" * generation.MEMBER_LIMIT
        frame = generation.frame(marker)
        self.assertEqual(generation.decode_frame(frame)[0], marker)
        with self.assertRaises(ValueError) as caught:
            generation.frame(marker + b"x")
        self.assertEqual(str(caught.exception), "mirror generation input exceeds byte limit")
        with self.assertRaises(ValueError) as caught:
            generation._json(b" " * (generation.MEMBER_LIMIT + 1), "manifest")
        self.assertEqual(str(caught.exception), "mirror generation manifest exceeds byte limit")
        exact_manifest = b"{}" + b" " * (generation.MEMBER_LIMIT - 2)
        self.assertEqual(generation._json(exact_manifest, "manifest"), {})

    def test_utf16_and_non_object_roots_are_refused(self):
        for raw, expected in ((b"[]", "mirror generation manifest root is not an object"),
                              (b"null", "mirror generation manifest root is not an object"),
                              (b'{"x":1,"x":2}', "mirror generation manifest is invalid JSON"),
                              (b"\xff", "mirror generation manifest is not UTF-8"),
                              (b"{}".decode().encode("utf-16"), "mirror generation manifest is not UTF-8")):
            with self.assertRaises(ValueError) as caught:
                generation._json(raw, "manifest")
            self.assertEqual(str(caught.exception), expected)

    def test_deep_manifest_refuses_without_recursion_error(self):
        for depth in (2000, 100000):
            raw = b"[" * depth + b"0" + b"]" * depth
            with self.assertRaises(ValueError) as caught:
                generation._json(raw, "manifest")
            self.assertEqual(str(caught.exception), "mirror generation manifest nesting limit exceeded")

    def test_invalid_utf8_value_refused_and_valid_twin_accepted(self):
        with self.assertRaises(ValueError) as caught:
            generation._json(b'{"value":"\xff"}', "manifest")
        self.assertEqual(str(caught.exception), "mirror generation manifest is not UTF-8")
        self.assertEqual(generation._json('{"value":"é"}'.encode(), "manifest"), {"value": "é"})

    def test_notes_projection_precedes_marker(self):
        prior = self.publish(marker=b"old", notes=b"old notes")
        events = []
        original = generation.atomic

        def ordered(path, raw):
            events.append(Path(path).name)
            if Path(path).name == "repair-notes-726.md":
                raise OSError("injected notes failure")
            return original(path, raw)

        with patch.object(generation, "atomic", side_effect=ordered):
            with self.assertRaises(ValueError) as caught:
                self.publish(marker=b"new", notes=b"new notes", incident="next")
        self.assertEqual(str(caught.exception), "mirror generation storage write refused")
        self.assertEqual(events, ["current.json", "repair-notes-726.md"])
        self.assertEqual((self.state / "ESCALATE-726").read_bytes(), b"old")
        self.assertEqual(generation.read_generation(self.state, 726)["marker"], b"new")

    def test_concurrent_reader_never_observes_mixed_pair(self):
        old = self.publish(marker=b"old marker", notes=b"old notes")
        entered = threading.Event()
        release = threading.Event()
        observed = []
        original = generation._manifest

        def barrier(state, pr, token):
            entered.set()
            release.wait(3)
            return original(state, pr, token)

        def reader():
            observed.append(generation.read_generation(self.state, 726))

        with patch.object(generation, "_manifest", side_effect=barrier):
            thread = threading.Thread(target=reader)
            thread.start()
            self.assertTrue(entered.wait(3))
            new = self.publish(marker=b"new marker", notes=b"new notes", incident="next")
            release.set()
            thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertIn((observed[0]["marker"], observed[0]["notes"]),
                      ((b"old marker", b"old notes"), (b"new marker", b"new notes")))
        self.assertIn(old["generation"], (observed[0]["generation"], new["generation"]))


if __name__ == "__main__":
    unittest.main()
