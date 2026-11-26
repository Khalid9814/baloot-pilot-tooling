import json
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from sup.claim_outcomes import identity, pending, record, resolve_pending


class ClaimOutcomeSQLiteTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.state = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def test_upsert_preserves_omitted_fields_and_uses_sqlite_only(self):
        first = record(self.state, 41, "claim", "one", outcome="busy-lease", delivery="pending", stderr="diagnostic")
        second = record(self.state, 41, "claim", "one", delivery="delivered")
        self.assertEqual(second["outcome"], first["outcome"])
        self.assertEqual(second["stderr"], "diagnostic")
        self.assertEqual(second["identity"], identity(41, "claim", "one"))
        self.assertEqual([p.name for p in self.state.iterdir()], ["claim-outcomes.sqlite3"])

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
        (legacy / "a.json").write_text(json.dumps(row))
        (legacy / "b.json").write_text("{")
        with self.assertRaises(ValueError):
            pending(self.state)
        self.assertFalse((self.state / "claim-outcomes.sqlite3").exists())
        self.assertTrue((legacy / "a.json").exists())
        (legacy / "b.json").unlink()
        self.assertEqual(len(pending(self.state)), 1)
        self.assertEqual(list(legacy.iterdir()), [])

    def test_invalid_schema_refuses_legacy_row(self):
        legacy = self.state / "claim-outcomes"
        legacy.mkdir()
        source = legacy / "invalid.json"
        source.write_text(json.dumps({"pr": 41, "operation": "claim"}))
        with self.assertRaises(Exception):
            pending(self.state)
        self.assertFalse((self.state / "claim-outcomes.sqlite3").exists())
        self.assertTrue(source.exists())

    def test_symlinked_legacy_row_refuses_without_import(self):
        legacy = self.state / "claim-outcomes"
        legacy.mkdir()
        target = self.state / "target.json"
        target.write_text("{}")
        (legacy / "link.json").symlink_to(target)
        with self.assertRaises(OSError):
            pending(self.state)
        self.assertFalse((self.state / "claim-outcomes.sqlite3").exists())
        self.assertTrue(target.exists())

    def test_duplicate_keys_refuse_without_partial_import(self):
        legacy = self.state / "claim-outcomes"
        legacy.mkdir()
        (legacy / "row.json").write_text('{"pr":41,"pr":42}')
        with self.assertRaises(ValueError):
            pending(self.state)
        self.assertFalse((self.state / "claim-outcomes.sqlite3").exists())
        self.assertTrue((legacy / "row.json").exists())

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
        (legacy / "z.json").write_text("not-json")
        with self.assertRaises(ValueError):
            pending(self.state)
        self.assertTrue(first.exists(), "legacy source was deleted before failed import")

    def test_import_is_idempotent_after_cleanup_retry(self):
        record(self.state, 41, "claim", "one", delivery="pending")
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
        self.assertEqual(len(pending(self.state)), 1)
        self.assertFalse(source.exists())
        self.assertEqual(len(pending(self.state)), 1)

    def test_import_marker_and_rows_commit_together(self):
        record(self.state, 41, "claim", "one", delivery="pending")
        with sqlite3.connect(self.state / "claim-outcomes.sqlite3") as connection:
            marker = connection.execute(
                "SELECT value FROM metadata WHERE key='legacy_import_v1'"
            ).fetchone()[0]
            self.assertEqual(marker, "done")
            self.assertEqual(connection.execute("SELECT count(*) FROM outcomes").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
