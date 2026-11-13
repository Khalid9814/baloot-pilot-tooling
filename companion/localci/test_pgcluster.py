"""Unit tests for the local disposable PostgreSQL manager."""

from __future__ import annotations

import getpass
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pgcluster


class PgClusterTests(unittest.TestCase):
    def test_accepts_only_loopback_database_hosts(self) -> None:
        for host in ("127.0.0.1", "localhost", "[::1]"):
            with self.subTest(host=host):
                parsed = pgcluster.validate_database_url(f"postgresql://user:pass@{host}:5432/localci_test?schema=public")
                self.assertTrue(parsed.hostname)

        for url in (
            "postgresql://user:pass@db.example.com:5432/localci_test",
            "postgresql://user:pass@10.20.0.4:5432/localci_test",
            "postgresql://user:pass@127.0.0.1:5432/localci_test?host=db.example.com",
            "postgresql://user:pass@127.0.0.1:5432/localci_test?hostaddr=10.20.0.4",
        ):
            with self.subTest(url=url), self.assertRaises(pgcluster.PgError):
                pgcluster.validate_database_url(url)

    def test_default_roots_are_separate_by_major(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir, mock.patch.dict(os.environ, {"LOCALCI_PG_ROOT": temp_dir}):
            self.assertEqual(pgcluster.PgManager(16).root, Path(temp_dir) / "16")
            self.assertEqual(pgcluster.PgManager(18).root, Path(temp_dir) / "18")

    def test_existing_template_is_reused_without_running_migrations(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            worktree = temp / "repo"
            worktree.mkdir()
            root = temp / "localci-pg"
            manager = pgcluster.PgManager(16, root)
            root.mkdir()
            manager._write_json(manager.marker_path, {
                "schema": 1,
                "root": str(root.resolve()),
                "owner_uid": getattr(os, "getuid", lambda: None)(),
            })
            manager._save_state({
                "schema": 1,
                "root": str(root.resolve()),
                "data_dir": str(manager.data),
                "port": 55432,
                "username": getpass.getuser(),
                "active_template": None,
                "templates": ["localci_tpl_16_aaaaaaaaaaaa"],
                "databases": [],
            })
            sha = "a" * 40
            git_result = mock.Mock(returncode=0, stdout=sha + "\n", stderr="")
            with (
                mock.patch.object(manager, "up", return_value="postgresql://local@127.0.0.1:55432/postgres?schema=public"),
                mock.patch.object(manager, "_database_exists", return_value=True),
                mock.patch.object(manager, "_psql_query", return_value="UTC"),
                mock.patch("pgcluster.subprocess.run", return_value=git_result) as run,
            ):
                name, reused = manager.template(worktree)

            self.assertEqual(name, "localci_tpl_16_aaaaaaaaaaaa")
            self.assertTrue(reused)
            self.assertEqual(run.call_count, 1)
            self.assertEqual(run.call_args.args[0][0], "git")
            saved = json.loads(manager.state_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["active_template"], name)
            self.assertIn(name, saved["templates"])

    def test_existing_unregistered_template_is_not_adopted(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            worktree = temp / "repo"
            worktree.mkdir()
            root = temp / "localci-pg"
            manager = pgcluster.PgManager(16, root)
            root.mkdir()
            manager._write_json(manager.marker_path, {
                "schema": 1,
                "root": str(root.resolve()),
                "owner_uid": getattr(os, "getuid", lambda: None)(),
            })
            manager._save_state({
                "schema": 1,
                "root": str(root.resolve()),
                "data_dir": str(manager.data),
                "port": 55432,
                "username": getpass.getuser(),
                "active_template": None,
                "templates": [],
                "databases": [],
            })
            git_result = mock.Mock(returncode=0, stdout="a" * 40 + "\n", stderr="")
            with (
                mock.patch.object(manager, "up", return_value="postgresql://local@127.0.0.1:55432/postgres?schema=public"),
                mock.patch.object(manager, "_database_exists", return_value=True),
                mock.patch("pgcluster.subprocess.run", return_value=git_result) as run,
            ):
                with self.assertRaisesRegex(pgcluster.PgError, "not registered"):
                    manager.template(worktree)
            self.assertEqual(run.call_count, 1)

    def test_templates_cannot_be_dropped_as_lane_databases(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            manager = pgcluster.PgManager(16, Path(temp_dir) / "16")
            with self.assertRaises(pgcluster.PgError):
                manager.drop("localci_tpl_16_aaaaaaaaaaaa")

    def test_new_names_are_limited_to_localci_or_workflow_disposable_families(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            manager = pgcluster.PgManager(16, Path(temp_dir) / "16")
            for name in ("localci_manual_123", "sec04a_disposable_localci_123", "sec04b_s17a_disposable_localci_123"):
                with self.subTest(name=name):
                    with mock.patch.object(manager, "up", return_value="url"), \
                         mock.patch.object(manager, "_load_state", return_value={}), \
                         mock.patch.object(manager, "_database_exists", return_value=False), \
                         mock.patch.object(manager, "_create_database"), \
                         mock.patch.object(manager, "_psql_query", return_value="UTC"):
                        with self.assertRaises(pgcluster.PgError) as caught:
                            manager.new(name)
                        self.assertIn("no migrated PostgreSQL 16 template", str(caught.exception))
            for name in ("postgres", "other_database", "localci_tpl_16_aaaaaaaaaaaa"):
                with self.subTest(name=name), self.assertRaises(pgcluster.PgError):
                    manager.new(name)

    def test_wrong_major_template_cannot_seed_a_cluster(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            manager = pgcluster.PgManager(18, Path(temp_dir) / "18")
            state = {"active_template": "localci_tpl_16_aaaaaaaaaaaa"}
            with mock.patch.object(manager, "up", return_value="url"), \
                 mock.patch.object(manager, "_load_state", return_value=state), \
                 mock.patch.object(manager, "_database_exists", return_value=True):
                with self.assertRaisesRegex(pgcluster.PgError, "does not belong to PostgreSQL 18"):
                    manager.new("localci_lane_123")

    def test_requested_port_never_falls_back_when_occupied(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            manager = pgcluster.PgManager(16, Path(temp_dir) / "lane", port=5432)
            manager.data.mkdir(parents=True)
            (manager.data / "PG_VERSION").write_text("16\n", encoding="utf-8")
            state = {"port": None}
            with mock.patch.object(manager, "_load_state", return_value=state), \
                 mock.patch.object(manager, "_is_running", return_value=False), \
                 mock.patch.object(manager, "_port_is_free", return_value=False), \
                 mock.patch.object(manager, "_allocate_port") as allocate:
                with self.assertRaisesRegex(pgcluster.PgError, "requested loopback PostgreSQL port 5432 is already in use"):
                    manager.up()
            allocate.assert_not_called()

    def test_workflow_database_creation_preserves_name_and_owner(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            manager = pgcluster.PgManager(18, Path(temp_dir) / "lane")
            state = {"databases": []}
            with mock.patch.object(manager, "create_workflow_role") as create_role, \
                 mock.patch.object(manager, "_load_state", return_value=state), \
                 mock.patch.object(manager, "_database_exists", return_value=False), \
                 mock.patch.object(manager, "_psql_query", return_value="" ) as query, \
                 mock.patch.object(manager, "_save_state"):
                self.assertTrue(manager.create_workflow_database("baloot_rec01a", "balootrec01a"))
            create_role.assert_called_once_with("balootrec01a")
            self.assertIn('CREATE DATABASE "baloot_rec01a" OWNER "balootrec01a"', query.call_args.args[2])
            self.assertEqual(state["databases"], ["baloot_rec01a"])

    def test_workflow_cleanup_drops_only_databases_in_the_fresh_lane_cluster(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            manager = pgcluster.PgManager(16, Path(temp_dir) / "lane")
            state = {"databases": ["baloot_rec01a"], "templates": [], "active_template": None}
            with mock.patch.object(manager, "_load_state", return_value=state), \
                 mock.patch.object(manager, "_psql_query", side_effect=[
                     "baloot_rec01a\npostgres\ntemplate0\ntemplate1", "", "",
                 ]) as query, \
                 mock.patch.object(manager, "_save_state"):
                removed = manager.cleanup_workflow_databases()
            self.assertEqual(removed, ["baloot_rec01a"])
            self.assertIn('DROP DATABASE "baloot_rec01a" WITH (FORCE)', query.call_args_list[1].args[2])
            self.assertEqual(state["databases"], [])

    def test_qualification_uses_a_fresh_root_and_stops_the_server(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "fresh-run"
            root.mkdir()
            manager = pgcluster.PgManager(18, root)
            manager.data.mkdir()
            child = mock.Mock(returncode=0)
            with mock.patch("pgcluster.tempfile.mkdtemp", return_value=str(root)), \
                 mock.patch("pgcluster.subprocess.run", return_value=child) as run, \
                 mock.patch.object(pgcluster.PgManager, "_load_state", return_value={}), \
                 mock.patch.object(pgcluster.PgManager, "_is_running", side_effect=[True, False]), \
                 mock.patch.object(pgcluster.PgManager, "down") as down:
                self.assertEqual(pgcluster.run_qualification(["bash", "-lc", "true"]), 0)
            self.assertEqual(run.call_args.args[0], ["bash", "-lc", "true"])
            self.assertEqual(run.call_args.kwargs["env"]["LOCALCI_PG_ROOT"], str(root))
            down.assert_called_once_with()
            self.assertFalse(root.exists())

    def test_qualification_cleans_up_after_failure_and_preserves_unstopped_cluster(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            failed_command_root = Path(temp_dir) / "failed-command"
            failed_command_root.mkdir()
            with mock.patch("pgcluster.tempfile.mkdtemp", return_value=str(failed_command_root)), \
                 mock.patch("pgcluster.subprocess.run", return_value=mock.Mock(returncode=9)), \
                 mock.patch.object(pgcluster.PgManager, "_is_running", return_value=False):
                self.assertEqual(pgcluster.run_qualification(["false"]), 9)
            self.assertFalse(failed_command_root.exists())

            stuck_root = Path(temp_dir) / "stuck-server"
            stuck_root.mkdir()
            (stuck_root / "data").mkdir()
            with mock.patch("pgcluster.tempfile.mkdtemp", return_value=str(stuck_root)), \
                 mock.patch("pgcluster.subprocess.run", return_value=mock.Mock(returncode=0)), \
                 mock.patch.object(pgcluster.PgManager, "_load_state", return_value={}), \
                 mock.patch.object(pgcluster.PgManager, "_is_running", side_effect=[True, True]), \
                 mock.patch.object(pgcluster.PgManager, "down"):
                with self.assertRaisesRegex(pgcluster.PgError, "preserving"):
                    pgcluster.run_qualification(["true"])
            self.assertTrue(stuck_root.exists())

    def test_qualification_is_pg18_only_and_requires_a_command(self) -> None:
        with self.assertRaisesRegex(pgcluster.PgError, "restricted to PostgreSQL 18"):
            pgcluster.run_qualification(["true"], major=16)
        with self.assertRaisesRegex(pgcluster.PgError, "requires a command"):
            pgcluster.run_qualification(["--"])
        for argv, message in (
            (["--major", "16", "qualification", "--", "true"], "restricted to PostgreSQL 18"),
            (["--major", "18", "qualification"], "requires a command"),
        ):
            with self.subTest(argv=argv), mock.patch("sys.stderr", new_callable=io.StringIO) as stderr:
                self.assertEqual(pgcluster.main(argv), 2)
                self.assertIn(message, stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
