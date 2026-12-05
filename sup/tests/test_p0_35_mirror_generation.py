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
from sup.claim_outcomes import mirror_receipt_check


class EscalationMirrorGeneration(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.state = Path(self.temp.name) / "baloot-state"
        self.state.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def publish(self, marker=b"marker", notes=b"notes", incident="incident"):
        return generation.publish(self.state, "726", incident, generation.frame(marker, notes))

    def run_shell(self, ssh_body, corrupt_outcomes=False, worker_helper=True,
                  central_module=True, old_central_cli=False, central_fifo=False,
                  capture_log=False, central_projection_failure=False, timeout=60):
        worker = Path(self.temp.name) / "worker"
        central = Path(self.temp.name) / "central"
        source = Path(__file__).resolve().parents[2]
        shutil.rmtree(worker, ignore_errors=True)
        shutil.rmtree(central, ignore_errors=True)
        shutil.copytree(source / "sup/claim_outcomes", worker / "sup/claim_outcomes")
        shutil.copytree(source / "sup/scope_production", worker / "sup/scope_production")
        shutil.copy2(source / "sup/plan_records.py", worker / "sup/plan_records.py")
        shutil.copytree(source / "sup/claim_outcomes", central / "sup/claim_outcomes")
        shutil.copytree(source / "sup/scope_production", central / "sup/scope_production")
        shutil.copy2(source / "sup/plan_records.py", central / "sup/plan_records.py")
        if not worker_helper:
            (worker / "sup/claim_outcomes/mirror_generation.py").unlink()
        if not central_module:
            (central / "sup/claim_outcomes/__init__.py").unlink()
        if central_fifo:
            path = central / "sup/claim_outcomes/__init__.py"
            path.unlink()
            os.mkfifo(path)
        if old_central_cli:
            path = central / "sup/claim_outcomes/__init__.py"
            text = path.read_text()
            path.write_text("\n".join(line for line in text.splitlines()
                                       if '"mirror-publish":' not in line) + "\n")
        if central_projection_failure:
            path = central / "sup/claim_outcomes/mirror_generation.py"
            text = path.read_text()
            text = text.replace('atomic(state / ("ESCALATE-" + pr), marker)',
                                'raise OSError("injected projection failure")')
            path.write_text(text)
        state = worker / "baloot-state"
        remote = central / "baloot-state"
        state.mkdir(parents=True)
        remote.mkdir(parents=True)
        (state / "ESCALATE-726").write_bytes(b"marker")
        (state / "repair-notes-726.md").write_bytes(b"notes")
        if corrupt_outcomes:
            (state / "claim-outcomes.sqlite3").write_bytes(b"not a sqlite database")
        call_log = Path(self.temp.name) / "ssh-calls"
        script = "KW_SSH() {\n  printf x >> '" + str(call_log) + "'\n"
        script += ssh_body + "\n}\n"
        log = 'printf "%s\\n" "$*" >&2' if capture_log else ':'
        script += 'source "$MIRROR_SCRIPT"\nlog() {\n' + log + '\n}\nmirror_esc 726\n'
        env = {**os.environ, "D": str(worker), "S": str(state), "KW_S": str(remote),
               "KW_SSH": "KW_SSH", "BALOOT_HOST": "sknana",
               "MIRROR_SCRIPT": str(source / "sup/prep/mirror-escalation.sh"),
               "PYTHONDONTWRITEBYTECODE": "1"}
        result = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                                timeout=timeout, env=env)
        return result, state, remote, call_log

    def test_shell_publishes_one_remote_generation(self):
        result, _, remote, call_log = self.run_shell('eval "$1"')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((remote / "ESCALATE-726").read_bytes(), b"marker")
        self.assertEqual((remote / "repair-notes-726.md").read_bytes(), b"notes")
        self.assertTrue((remote / "mirror-generations/726/current.json").is_file())
        self.assertEqual(call_log.read_text(), "x")

    def test_shell_publish_failure_keeps_pending(self):
        body = 'remote=${1/exec python3/python3}\neval "$remote"\nreturn 1'
        result, state, _, _ = self.run_shell(body)
        self.assertEqual(result.returncode, 1)
        import sqlite3
        connection = sqlite3.connect(state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute("SELECT delivery FROM outcomes").fetchone()[0], "pending")
        connection.close()
        body = ('eval "$1" | python3 -c \'import json,sys\nrow=json.load(sys.stdin)\n'
                'row["notes_sha256"]="0"*64\nprint(json.dumps(row))\'')
        result, state, _, _ = self.run_shell(body)
        self.assertEqual(result.returncode, 1)
        connection = sqlite3.connect(state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute("SELECT delivery FROM outcomes").fetchone()[0], "pending")

    def test_shell_rejects_mismatched_receipt_and_keeps_pending(self):
        body = ('eval "$1" | python3 -c \'import json,sys\nrow=json.load(sys.stdin)\n'
                'row["notes_sha256"]="0"*64\nprint(json.dumps(row))\'')
        result, state, _, _ = self.run_shell(body)
        self.assertEqual(result.returncode, 1)
        import sqlite3
        connection = sqlite3.connect(state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute("SELECT delivery FROM outcomes").fetchone()[0], "pending")

    def test_shell_legacy_fallback_handles_each_missing_component(self):
        cases = (("worker helper", {"worker_helper": False}),
                 ("central module", {"central_module": False}),
                 ("old central CLI", {"old_central_cli": True}))
        for label, options in cases:
            with self.subTest(label=label):
                result, _, remote, call_log = self.run_shell('eval "$1"', **options)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertGreater(len(call_log.read_text()), 1)
                self.assertFalse((remote / "mirror-generations/726/current.json").exists())
                self.assertEqual((remote / "ESCALATE-726").read_bytes(), b"marker")
                self.assertEqual((remote / "repair-notes-726.md").read_bytes(), b"notes")

    def test_shell_central_nonregular_module_takes_legacy_fallback(self):
        result, _, remote, _ = self.run_shell('eval "$1"', central_fifo=True, timeout=3)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((remote / "ESCALATE-726").read_bytes(), b"marker")
        self.assertEqual((remote / "repair-notes-726.md").read_bytes(), b"notes")

    def test_legacy_marker_copy_failure_logs_on_both_legacy_paths(self):
        cases = (("missing helper", 'case "$1" in *ESCALATE-726*) return 1 ;; '
                 '*) eval "$1" ;; esac', {"worker_helper": False}),
                 ("exit 127", 'case "$1" in *mirror-publish*) return 127 ;; '
                 '*ESCALATE-726*) return 1 ;; *) eval "$1" ;; esac', {}))
        for label, body, options in cases:
            with self.subTest(label=label):
                result, _, _, _ = self.run_shell(body, capture_log=True, **options)
                self.assertEqual(result.returncode, 1)
                self.assertIn("PR #726: could not mirror the escalation to khalidWorks",
                              result.stderr)

    def test_mirror_expected_fields_derive_from_sent_frame(self):
        raw = generation.frame(b"marker", b"notes")
        result = generation.receipt_values("726", "incident", raw)
        self.assertEqual(result[1], "6")
        self.assertEqual(result[3], "5")
        self.assertEqual(result[2], hashlib.sha256(b"marker").hexdigest())
        self.assertEqual(result[4], hashlib.sha256(b"notes").hexdigest())

    def test_mirror_receipt_rejects_boolean_and_float_member_sizes(self):
        receipt = self.publish(marker=b"x")
        row = {"pr": "726", "incident": "incident", **receipt}
        for value in (True, 1.0):
            row["marker_bytes"] = value
            result = mirror_receipt_check(json.dumps(row), "726", "incident",
                                          receipt["generation"], str(receipt["marker_bytes"]),
                                          receipt["marker_sha256"], str(receipt["notes_bytes"]),
                                          receipt["notes_sha256"])
            self.assertEqual(result, {"valid": False})

    def test_capture_treats_empty_notes_as_absent(self):
        marker = self.state / "marker"
        notes = self.state / "notes"
        marker.write_bytes(b"marker")
        notes.write_bytes(b"")
        self.assertEqual(generation.decode_frame(generation.capture(marker, notes)),
                         (b"marker", None))

    def test_payload_paths_treats_empty_notes_as_absent(self):
        marker = self.state / "marker"
        notes = self.state / "notes"
        marker.write_bytes(b"marker")
        notes.write_bytes(b"")
        self.assertEqual(generation.decode_frame(generation.payload_paths(marker, notes)),
                         (b"marker", None))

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

    def test_projection_failure_keeps_outcome_pending(self):
        result, state, remote, _ = self.run_shell('eval "$1"', central_projection_failure=True)
        self.assertEqual(result.returncode, 1)
        row = generation.read_generation(remote, 726)
        self.assertEqual(row["marker"], b"marker")
        self.assertEqual(row["notes"], b"notes")
        import sqlite3
        connection = sqlite3.connect(state / "claim-outcomes.sqlite3")
        self.assertEqual(connection.execute("SELECT delivery FROM outcomes").fetchone()[0], "pending")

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
        retry = self.publish(marker=b"next", incident="next")
        self.assertEqual(generation.read_generation(self.state, 726)["generation"], retry["generation"])

    def test_generation_members_are_mode_0600_and_immutable(self):
        receipt = self.publish()
        root = self.state / "mirror-generations" / "726" / "generations" / receipt["generation"]
        for path in root.iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        pointer = self.state / "mirror-generations/726/current.json"
        self.assertEqual(pointer.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(ValueError) as caught:
            generation.immutable(root / "ESCALATE-726", b"xxxxxx")
        self.assertEqual(str(caught.exception), "immutable scope artifact collision")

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
        marker = b"m" * 262144
        frame = generation.frame(marker)
        self.assertEqual(generation.decode_frame(frame)[0], marker)
        with self.assertRaises(ValueError) as caught:
            generation.frame(marker + b"x")
        self.assertEqual(str(caught.exception), "mirror generation input exceeds byte limit")
        with self.assertRaises(ValueError) as caught:
            generation._json(b" " * 262145, "manifest")
        self.assertEqual(str(caught.exception), "mirror generation manifest exceeds byte limit")
        exact_manifest = b"{}" + b" " * (262144 - 2)
        self.assertEqual(generation._json(exact_manifest, "manifest"), {})

    def test_frame_limit_accepts_both_literal_member_caps(self):
        marker = b"m" * 262144
        notes = b"n" * 262144
        raw = generation.frame(marker, notes)
        self.assertEqual(len(raw), 524296)
        self.assertEqual(generation.decode_frame(raw), (marker, notes))
        with self.assertRaises(ValueError) as caught:
            generation.decode_frame(raw + b"x")
        self.assertEqual(str(caught.exception), "mirror generation frame exceeds byte limit")

    def test_frame_decoder_rejects_trailing_empty_and_oversize_members(self):
        raw = generation.frame(b"m", b"n")
        cases = ((raw + b"x", "mirror generation frame is malformed"),
                 (struct.pack(">II", 1, 0) + b"m", "mirror generation frame is malformed"),
                 (struct.pack(">II", 1, 262145) + b"m",
                  "mirror generation input exceeds byte limit"))
        for framed, message in cases:
            with self.subTest(message=message):
                with self.assertRaises(ValueError) as caught:
                    generation.decode_frame(framed)
                self.assertEqual(str(caught.exception), message)

    def test_literal_refusal_messages_are_asserted(self):
        with self.assertRaises(ValueError) as caught:
            generation._read(self.state / "missing", 262144)
        self.assertEqual(str(caught.exception), "mirror generation input is missing")
        with self.assertRaises(ValueError) as caught:
            generation._schema({}, ("pr",))
        self.assertEqual(str(caught.exception), "mirror generation manifest schema is invalid")
        receipt = self.publish()
        root = self.state / "mirror-generations/726/generations" / receipt["generation"]
        (root / "ESCALATE-726").write_bytes(b"tamper")
        with self.assertRaises(ValueError) as caught:
            generation.read_generation(self.state, 726)
        self.assertEqual(str(caught.exception), "mirror generation member missing or digest mismatch")

    def test_generation_manifest_member_digest_mismatch_is_refused(self):
        receipt = self.publish()
        root = self.state / "mirror-generations/726/generations" / receipt["generation"]
        path = root / "manifest.json"
        manifest = json.loads(path.read_bytes())
        manifest["marker_sha256"] = "0" * 64
        path.write_text(json.dumps(manifest))
        with self.assertRaises(ValueError) as caught:
            generation.read_generation(self.state, 726)
        self.assertEqual(str(caught.exception), "mirror generation member missing or digest mismatch")

    def test_generation_identity_recheck_rejects_mismatched_manifest_identity(self):
        receipt = self.publish()
        root = self.state / "mirror-generations/726/generations" / receipt["generation"]
        path = root / "manifest.json"
        value = json.loads(path.read_bytes())
        value["incident"] = "other"
        path.write_text(json.dumps(value))
        with self.assertRaises(ValueError) as caught:
            generation.read_generation(self.state, 726)
        self.assertEqual(str(caught.exception), "mirror generation member missing or digest mismatch")

    def test_pointer_schema_pr_and_relative_state_are_refused(self):
        with self.assertRaises(ValueError) as caught:
            generation.read_generation("relative-state", 726)
        self.assertEqual(str(caught.exception), "mirror generation manifest schema is invalid")
        receipt = self.publish()
        pointer = self.state / "mirror-generations/726/current.json"
        cases = (({"pr": "726"},
                  "mirror generation manifest schema is invalid"),
                 ({"pr": "727", "generation": receipt["generation"]},
                  "mirror generation manifest schema is invalid"),
                 ({"pr": "726", "generation": receipt["generation"], "extra": True},
                  "mirror generation manifest schema is invalid"))
        for value, message in cases:
            pointer.write_text(json.dumps(value))
            with self.assertRaises(ValueError) as caught:
                generation.read_generation(self.state, 726)
            self.assertEqual(str(caught.exception), message)

    def test_utf16_and_non_object_roots_are_refused(self):
        for raw, expected in ((b"[]", "mirror generation manifest root is not an object"),
                              (b"null", "mirror generation manifest root is not an object"),
                              (b'{"x":1,"x":2}', "mirror generation manifest is invalid JSON"),
                              (b"\xff", "mirror generation manifest is not UTF-8"),
                              (b"{}".decode().encode("utf-16"), "mirror generation manifest is not UTF-8")):
            with self.assertRaises(ValueError) as caught:
                generation._json(raw, "manifest")
            self.assertEqual(str(caught.exception), expected)

    def test_manifest_nonfinite_constant_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            generation._json(b'{"value":NaN}', "manifest")
        self.assertEqual(str(caught.exception), "mirror generation manifest is invalid JSON")

    def test_deep_manifest_refuses_without_recursion_error(self):
        for depth in (2000, 100000):
            raw = b"[" * depth + b"0" + b"]" * depth
            with self.assertRaises(ValueError) as caught:
                generation._json(raw, "manifest")
            self.assertEqual(str(caught.exception), "mirror generation manifest nesting limit exceeded")

    def nested_manifest(self, depth, shape):
        openers = [b'{"x":']
        for index in range(depth - 1):
            if shape == "arrays":
                openers.append(b"[")
            elif shape == "objects":
                openers.append(b'{"x":')
            else:
                openers.append(b"[" if index % 2 == 0 else b'{"x":')
        closers = [b"]" if opener == b"[" else b"}" for opener in openers]
        return b"".join(openers) + b"0" + b"".join(reversed(closers))

    def test_manifest_depth_64_accepts_arrays_objects_and_mixed(self):
        for shape in ("arrays", "objects", "mixed"):
            with self.subTest(shape=shape):
                result = generation._json(self.nested_manifest(64, shape), "manifest")
                self.assertEqual(isinstance(result, dict), True)
                padded = b" \n" + self.nested_manifest(64, shape) + b" \t"
                self.assertEqual(isinstance(generation._json(padded, "manifest"), dict), True)

    def test_manifest_depth_65_refuses_arrays_objects_and_mixed(self):
        for shape in ("arrays", "objects", "mixed"):
            with self.subTest(shape=shape):
                with self.assertRaises(ValueError) as caught:
                    generation._json(self.nested_manifest(65, shape), "manifest")
                self.assertEqual(str(caught.exception),
                                 "mirror generation manifest nesting limit exceeded")

    def test_brackets_and_braces_inside_strings_do_not_count(self):
        value = "[" * 70 + "{}" * 20
        raw = json.dumps({"value": value}, separators=(",", ":")).encode()
        self.assertEqual(generation._json(raw, "manifest"), {"value": value})

    def test_escaped_quotes_and_backslashes_before_quote_do_not_end_string(self):
        value = 'quote " with brackets ' + "[" * 70 + ' and trailing slash \\'
        raw = json.dumps({"value": value}, separators=(",", ":")).encode()
        self.assertEqual(generation._json(raw, "manifest"), {"value": value})

    def test_malformed_manifest_documents_use_invalid_json_refusal(self):
        for raw in (b'{"value":"unterminated', b'{"value":', b"]"):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError) as caught:
                    generation._json(raw, "manifest")
                self.assertEqual(str(caught.exception), "mirror generation manifest is invalid JSON")

    def test_encoding_refusals_precede_nesting_scan(self):
        deep = self.nested_manifest(65, "arrays")
        cases = ((deep.decode().encode("utf-16"), "mirror generation manifest is not UTF-8"),
                 (b"\xef\xbb\xbf" + deep, "mirror generation manifest is invalid JSON"),
                 (deep[:-1] + b"\xff", "mirror generation manifest is not UTF-8"))
        for raw, message in cases:
            with self.subTest(message=message):
                with self.assertRaises(ValueError) as caught:
                    generation._json(raw, "manifest")
                self.assertEqual(str(caught.exception), message)

    def test_depth_bomb_refuses_in_bounded_time(self):
        raw = self.nested_manifest(100000, "arrays")
        started = time.monotonic()
        with self.assertRaises(ValueError) as caught:
            generation._json(raw, "manifest")
        self.assertEqual(str(caught.exception), "mirror generation manifest nesting limit exceeded")
        self.assertLess(time.monotonic() - started, 2)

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
