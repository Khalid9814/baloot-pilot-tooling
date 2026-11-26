import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from pathlib import Path

import sup.claim_outcomes as claim_outcomes
from sup.claim_outcomes import _connect, identity, pending, record, resolve_pending

ROOT = Path(__file__).resolve().parents[2]


class ConnectionProxy:
    def __init__(self, connection, fail_insert=None, fail_commit=False):
        self.connection = connection
        self.fail_insert = fail_insert
        self.fail_commit = fail_commit
        self.inserts = 0

    def execute(self, statement, parameters=()):
        if statement.startswith("INSERT INTO outcomes"):
            self.inserts += 1
            if self.inserts == self.fail_insert:
                raise sqlite3.IntegrityError("injected outcome insert failure")
        return self.connection.execute(statement, parameters)

    def commit(self):
        if self.fail_commit:
            raise sqlite3.OperationalError("injected commit failure")
        self.connection.commit()

    def rollback(self):
        self.connection.rollback()

    def close(self):
        self.connection.close()


class ClaimOutcomeSQLiteTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.state = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def assert_no_imported_database_rows(self):
        database = self.state / "claim-outcomes.sqlite3"
        self.assertTrue(database.exists(), "failed initialization deleted its database")
        with sqlite3.connect(database) as connection:
            tables = connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='outcomes'"
            ).fetchall()
        self.assertEqual(tables, [])

    def test_upsert_preserves_omitted_fields_and_uses_sqlite_only(self):
        first = record(self.state, 41, "claim", "one", outcome="busy-lease", delivery="pending", stderr="diagnostic")
        second = record(self.state, 41, "claim", "one", delivery="delivered")
        self.assertEqual(second["outcome"], first["outcome"])
        self.assertEqual(second["stderr"], "diagnostic")
        self.assertEqual(second["identity"], identity(41, "claim", "one"))
        self.assertEqual([p.name for p in self.state.iterdir()], ["claim-outcomes.sqlite3"])

    def test_first_record_includes_empty_stderr_in_api_and_cli(self):
        row = record(self.state, 41, "claim", "one", delivery="pending")
        self.assertEqual(row["stderr"], "")
        result = subprocess.run(
            [sys.executable, "-B", str(ROOT / "sup/claim_outcomes/__init__.py"),
             str(self.state), "41", "claim", "two", "record", "-", "pending", ""],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(json.loads(result.stdout)["stderr"], "")

    def test_stderr_bound_and_invalid_class_refuse(self):
        long_stderr = "x" * 2050
        row = record(self.state, 41, "claim", "one", delivery="pending", stderr=long_stderr)
        self.assertEqual(len(row["stderr"]), 2048)
        with self.assertRaises(ValueError):
            record(self.state, 41, "claim", "two", outcome="not-a-class")

    def test_pending_and_resolve_keep_public_row_shape(self):
        record(self.state, 41, "claim", "one", outcome="busy-lease", delivery="pending")
        row = pending(self.state)[0]
        self.assertIs(type(row["pr"]), int)
        self.assertIn("identity", row)
        resolved = resolve_pending(self.state, 41, "claim")
        self.assertEqual(resolved[0]["delivery"], "reconciled")
        self.assertEqual(pending(self.state), [])

    def test_legacy_import_rolls_back_as_one_transaction(self):
        legacy = self.state / "claim-outcomes"
        legacy.mkdir()
        row = {
            "pr": 41,
            "operation": "claim",
            "incident": "one",
            "identity": identity(41, "claim", "one"),
            "delivery": "pending",
        }
        second = dict(row, incident="two", identity=identity(41, "claim", "two"))
        (legacy / "a.json").write_text(json.dumps(row))
        (legacy / "b.json").write_text(json.dumps(second))
        original_connect = _connect

        def connect(*args, **kwargs):
            return ConnectionProxy(original_connect(*args, **kwargs), fail_insert=2)

        with patch("sup.claim_outcomes._connect", side_effect=connect):
            with self.assertRaisesRegex(sqlite3.IntegrityError, "injected"):
                pending(self.state)
        with sqlite3.connect(self.state / "claim-outcomes.sqlite3") as connection:
            tables = connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='outcomes'"
            ).fetchall()
            self.assertEqual(tables, [])
        self.assertTrue((legacy / "a.json").exists())
        self.assertTrue((legacy / "b.json").exists())

    def test_invalid_schema_refuses_legacy_row(self):
        legacy = self.state / "claim-outcomes"
        legacy.mkdir()
        source = legacy / "invalid.json"
        source.write_text(json.dumps({"pr": 41, "operation": "claim"}))
        with self.assertRaises(Exception):
            pending(self.state)
        self.assert_no_imported_database_rows()
        self.assertTrue(source.exists())

    def test_symlinked_legacy_row_refuses_without_import(self):
        legacy = self.state / "claim-outcomes"
        legacy.mkdir()
        target = self.state / "target.json"
        row = {"pr": 41, "operation": "claim", "incident": "one"}
        row["identity"] = identity(41, "claim", "one")
        row["delivery"] = "pending"
        target.write_text(json.dumps(row))
        (legacy / "link.json").symlink_to(target)
        with self.assertRaises(OSError):
            pending(self.state)
        self.assert_no_imported_database_rows()
        self.assertTrue(target.exists())

    def test_legacy_source_vanishing_after_glob_is_skipped(self):
        legacy = self.state / "claim-outcomes"
        legacy.mkdir()
        source = legacy / "vanishing.json"
        source.write_text("{}")
        original_glob = Path.glob

        def remove_after_glob(path, pattern):
            matches = list(original_glob(path, pattern))
            if path == legacy and pattern == "*.json":
                source.unlink()
            return matches

        with patch.object(Path, "glob", remove_after_glob):
            self.assertEqual(pending(self.state), [])
        self.assertFalse(source.exists())
        self.assertTrue((self.state / "claim-outcomes.sqlite3").exists())

    def test_legacy_duplicate_keys_refuse_without_partial_import(self):
        legacy = self.state / "claim-outcomes"
        legacy.mkdir()
        row = json.dumps({
            "pr": 41,
            "operation": "claim",
            "incident": "one",
            "identity": identity(41, "claim", "one"),
        })
        source = legacy / "row.json"
        source.write_text(row[:-1] + ',"delivery":"pending","delivery":"delivered"}')
        with self.assertRaisesRegex(ValueError, "duplicate"):
            pending(self.state)
        self.assert_no_imported_database_rows()
        self.assertTrue(source.exists())

    def test_concurrent_writers_serialize_with_begin_immediate(self):
        statements = []
        connect = sqlite3.connect

        def traced_connect(*args, **kwargs):
            connection = connect(*args, **kwargs)
            connection.set_trace_callback(statements.append)
            return connection

        with patch("sup.claim_outcomes.sqlite3.connect", side_effect=traced_connect):
            record(self.state, 41, "claim", "first", delivery="pending")
            record(self.state, 41, "claim", "second", delivery="pending")
        starts = [statement for statement in statements if statement.startswith("BEGIN")]
        self.assertEqual(starts, ["BEGIN IMMEDIATE"] * 4)
        self.assertEqual(len(resolve_pending(self.state, 41, "claim")), 2)

    def test_legacy_files_survive_import_rollback(self):
        legacy = self.state / "claim-outcomes"
        legacy.mkdir()
        valid = {"pr": 41, "operation": "claim", "incident": "one", "identity": identity(41, "claim", "one")}
        first = legacy / "a.json"
        first.write_text(json.dumps(valid))
        original_connect = _connect

        def connect(*args, **kwargs):
            return ConnectionProxy(original_connect(*args, **kwargs), fail_commit=True)

        with patch("sup.claim_outcomes._connect", side_effect=connect):
            with self.assertRaisesRegex(sqlite3.OperationalError, "commit failure"):
                pending(self.state)
        self.assertTrue(first.exists(), "legacy source was deleted before failed import")

    def test_import_is_idempotent_after_cleanup_retry(self):
        legacy = self.state / "claim-outcomes"
        legacy.mkdir()
        row = {
            "pr": 41,
            "operation": "claim",
            "incident": "one",
            "identity": identity(41, "claim", "one"),
            "delivery": "pending",
        }
        source = legacy / "retry.json"
        source.write_text(json.dumps(row))
        original_unlink = Path.unlink

        def fail_unlink(path, *args, **kwargs):
            if path == source:
                raise OSError("injected crash after import commit")
            return original_unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", fail_unlink):
            with self.assertRaisesRegex(OSError, "after import commit"):
                pending(self.state)
        self.assertTrue(source.exists())
        self.assertEqual(len(pending(self.state)), 1)
        self.assertFalse(source.exists())

    def test_cleanup_tolerates_source_removed_after_import_commit(self):
        legacy = self.state / "claim-outcomes"
        legacy.mkdir()
        source = legacy / "committed.json"
        row = {
            "pr": 41,
            "operation": "claim",
            "incident": "committed",
            "identity": identity(41, "claim", "committed"),
            "delivery": "pending",
        }
        source.write_text(json.dumps(row))
        original_connect = _connect

        class RemoveSourceAfterCommit:
            def __init__(self, connection):
                self.connection = connection

            def execute(self, statement, parameters=()):
                return self.connection.execute(statement, parameters)

            def commit(self):
                self.connection.commit()
                source.unlink()

            def rollback(self):
                self.connection.rollback()

            def close(self):
                self.connection.close()

        with patch(
            "sup.claim_outcomes._connect",
            side_effect=lambda state: RemoveSourceAfterCommit(original_connect(state)),
        ):
            self.assertEqual([item["pr"] for item in pending(self.state)], [41])
        self.assertFalse(source.exists())

    def test_concurrent_first_opens_serialize_legacy_snapshot_and_cleanup(self):
        legacy = self.state / "claim-outcomes"
        legacy.mkdir()
        imported_source = legacy / "imported.json"
        imported_row = {
            "pr": 41,
            "operation": "claim",
            "incident": "one",
            "identity": identity(41, "claim", "one"),
            "delivery": "pending",
        }
        imported_source.write_text(json.dumps(imported_row))
        late_source = legacy / "late.json"
        late_row = {
            "pr": 42,
            "operation": "claim",
            "incident": "late",
            "identity": identity(42, "claim", "late"),
            "delivery": "pending",
        }
        first_read = threading.Event()
        release_first = threading.Event()
        second_started = threading.Event()
        second_read = threading.Event()
        read_lock = threading.Lock()
        read_count = 0
        original_legacy = claim_outcomes._legacy

        def paused_legacy(state):
            nonlocal read_count
            with read_lock:
                read_count += 1
                current_read = read_count
            rows = original_legacy(state)
            if current_read == 1:
                first_read.set()
                if not release_first.wait(5):
                    raise TimeoutError("first legacy snapshot was not released")
            else:
                second_read.set()
            return rows

        errors = []

        def open_store(is_second=False):
            if is_second:
                second_started.set()
            try:
                pending(self.state)
            except BaseException as error:
                errors.append(error)

        with patch("sup.claim_outcomes._legacy", side_effect=paused_legacy):
            first = threading.Thread(target=open_store)
            first.start()
            self.assertTrue(first_read.wait(5), "first open did not read legacy sources")
            late_source.write_text(json.dumps(late_row))
            second = threading.Thread(target=open_store, kwargs={"is_second": True})
            second.start()
            self.assertTrue(second_started.wait(5), "second open did not start")
            second_read.wait(0.1)
            release_first.set()
            first.join(5)
            second.join(5)

        self.assertFalse(first.is_alive(), "first open did not finish")
        self.assertFalse(second.is_alive(), "second open did not finish")
        self.assertEqual(errors, [])
        with sqlite3.connect(self.state / "claim-outcomes.sqlite3") as connection:
            rows = connection.execute(
                "SELECT pr, operation, incident FROM outcomes"
            ).fetchall()
        self.assertEqual(rows, [(41, "claim", "one")])
        self.assertFalse(imported_source.exists(), "imported legacy source was not cleaned up")
        self.assertTrue(late_source.exists(), "unimported legacy source was deleted")

    def test_late_symlink_failure_preserves_concurrent_first_commit(self):
        legacy = self.state / "claim-outcomes"
        legacy.mkdir()
        source = legacy / "late.json"
        target = self.state / "target.json"
        target.write_text("{}")
        original_legacy = claim_outcomes._legacy
        original_connect = _connect
        calls = 0
        legacy_calls = 0
        state = self.state

        class CommitAfterRollback:
            def __init__(self, connection):
                self.connection = connection

            def execute(self, statement, parameters=()):
                return self.connection.execute(statement, parameters)

            def commit(self):
                return self.connection.commit()

            def rollback(self):
                self.connection.rollback()
                source.unlink(missing_ok=True)
                record(state, 43, "claim", "concurrent", delivery="pending")

            def close(self):
                self.connection.close()

        def connect(state):
            nonlocal calls
            calls += 1
            connection = original_connect(state)
            if calls == 1:
                return CommitAfterRollback(connection)
            return connection

        def add_late_symlink(state):
            nonlocal legacy_calls
            legacy_calls += 1
            if legacy_calls == 1:
                source.symlink_to(target)
            return original_legacy(state)

        with patch("sup.claim_outcomes._connect", side_effect=connect):
            with patch("sup.claim_outcomes._legacy", side_effect=add_late_symlink):
                with self.assertRaises(OSError):
                    pending(self.state)

        self.assertFalse(source.exists())
        self.assertEqual([row["pr"] for row in pending(self.state)], [43])

    def test_late_legacy_row_after_marker_is_preserved(self):
        record(self.state, 41, "claim", "one", delivery="pending")
        legacy = self.state / "claim-outcomes"
        legacy.mkdir()
        row = {
            "pr": 42,
            "operation": "claim",
            "incident": "late",
            "identity": identity(42, "claim", "late"),
            "delivery": "pending",
        }
        source = legacy / "late.json"
        source.write_text(json.dumps(row))
        self.assertEqual([item["pr"] for item in pending(self.state)], [41])
        self.assertTrue(source.exists())

    def test_conflicting_legacy_identities_refuse_without_partial_import(self):
        legacy = self.state / "claim-outcomes"
        legacy.mkdir()
        identity_value = identity(41, "claim", "one")
        rows = [
            {"pr": 41, "operation": "claim", "incident": "one", "identity": identity_value,
             "outcome": "busy-lease"},
            {"pr": 41, "operation": "claim", "incident": "one", "identity": identity_value,
             "outcome": "held-lease"},
        ]
        for index, row in enumerate(rows):
            (legacy / f"{index}.json").write_text(json.dumps(row))
        with self.assertRaisesRegex(ValueError, "conflicting legacy"):
            pending(self.state)
        self.assert_no_imported_database_rows()
        self.assertEqual(len(list(legacy.glob("*.json"))), 2)

    def test_import_marker_and_rows_commit_together(self):
        legacy = self.state / "claim-outcomes"
        legacy.mkdir()
        row = {
            "pr": 41,
            "operation": "claim",
            "incident": "one",
            "identity": identity(41, "claim", "one"),
            "delivery": "pending",
        }
        source = legacy / "row.json"
        source.write_text(json.dumps(row))
        original_connect = _connect

        def connect(*args, **kwargs):
            return ConnectionProxy(original_connect(*args, **kwargs), fail_insert=1)

        with patch("sup.claim_outcomes._connect", side_effect=connect):
            with self.assertRaisesRegex(sqlite3.IntegrityError, "injected"):
                pending(self.state)
        with sqlite3.connect(self.state / "claim-outcomes.sqlite3") as connection:
            metadata = connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='metadata'"
            ).fetchone()
            marker = None if metadata is None else connection.execute(
                "SELECT value FROM metadata WHERE key='legacy_import_v1'"
            ).fetchone()
            self.assertIsNone(marker, "marker committed without imported rows")
        self.assertTrue(source.exists())
        self.assertEqual(len(pending(self.state)), 1)
        with sqlite3.connect(self.state / "claim-outcomes.sqlite3") as connection:
            marker = connection.execute(
                "SELECT value FROM metadata WHERE key='legacy_import_v1'"
            ).fetchone()[0]
            self.assertEqual(marker, "done")
            self.assertEqual(connection.execute("SELECT count(*) FROM outcomes").fetchone()[0], 1)

    def test_two_process_read_modify_write_preserves_both_fields(self):
        ready = self.state / "first-read-ready"
        release = self.state / "release-first"
        code = (
            "import sys,time\n"
            f"sys.path.insert(0, {str(ROOT)!r})\n"
            "import sup.claim_outcomes as store\n"
            "from pathlib import Path\n"
            "state=Path(sys.argv[1])\n"
            "ready=Path(sys.argv[2])\n"
            "release=Path(sys.argv[3])\n"
            "role=sys.argv[4]\n"
            "original=store._connect\n"
            "class Proxy:\n"
            " def __init__(self, connection):\n"
            "  self.connection=connection\n"
            " def execute(self, statement, parameters=()):\n"
            "  result=self.connection.execute(statement,parameters)\n"
            "  if role == 'first' and statement.startswith('SELECT outcome,delivery,stderr'):\n"
            "   ready.touch()\n"
            "   while not release.exists(): time.sleep(0.001)\n"
            "  return result\n"
            " def commit(self):\n"
            "  self.connection.commit()\n"
            " def rollback(self):\n"
            "  self.connection.rollback()\n"
            " def close(self):\n"
            "  self.connection.close()\n"
            "store._connect=lambda path: Proxy(original(path))\n"
            "if role == 'first':\n"
            " store.record(state,41,'claim','shared',outcome='busy-lease')\n"
            "else:\n"
            " store.record(state,41,'claim','shared',delivery='pending')\n"
        )
        record(self.state, 41, "claim", "shared", stderr="base")
        first = subprocess.Popen(
            [sys.executable, "-B", "-c", code, str(self.state), str(ready), str(release), "first"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + 5
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertTrue(ready.exists(), "first writer did not reach its read-modify-write window")
        second = subprocess.Popen(
            [sys.executable, "-B", "-c", code, str(self.state), str(ready), str(release), "second"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        second_deadline = time.monotonic() + 1
        while second.poll() is None and time.monotonic() < second_deadline:
            time.sleep(0.005)
        release.touch()
        for writer in (first, second):
            stdout, stderr = writer.communicate(timeout=10)
            self.assertEqual(writer.returncode, 0, stderr or stdout)
        row = record(self.state, 41, "claim", "shared")
        self.assertEqual(row["outcome"], "busy-lease")
        self.assertEqual(row["delivery"], "pending")
        self.assertEqual(row["stderr"], "base")


if __name__ == "__main__":
    unittest.main()
