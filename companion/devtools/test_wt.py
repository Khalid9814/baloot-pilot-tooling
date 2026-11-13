import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path


MODULE_PATH = Path(__file__).with_name("wt.py")
sys.path.insert(0, str(MODULE_PATH.parent))
SPEC = importlib.util.spec_from_file_location("baloot_wt", MODULE_PATH)
wt = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(wt)


class WorktreePathTests(unittest.TestCase):
    def test_name_is_one_safe_component(self):
        self.assertEqual(wt.validate_name("task-929_a"), "task-929_a")
        for invalid in ("", "../task", "task/name", ".", "..", "bad name"):
            with self.subTest(invalid=invalid), self.assertRaises(wt.ToolError):
                wt.validate_name(invalid)

    def test_worktree_path_is_deterministic_and_sibling_to_main_clone(self):
        root = Path("/tmp/example/baloot-platform")
        self.assertEqual(
            wt.worktree_path("task-1", root),
            Path("/tmp/example/wt-task-1"),
        )

    def test_worktree_registry_matches_exact_paths(self):
        output = (
            "worktree /tmp/work/wt-review-12\n"
            "HEAD abc123\n"
            "detached\n\n"
            "worktree /tmp/work/wt-review-123\n"
            "HEAD def456\n"
        )
        paths = wt.parse_worktree_paths(output)
        self.assertIn(Path("/tmp/work/wt-review-12"), paths)
        self.assertNotIn(Path("/tmp/work/wt-review-1"), paths)


class CacheKeyTests(unittest.TestCase):
    def test_npm_key_contains_lock_hash_and_toolchain_platform(self):
        lock_hash = "a" * 64
        key = wt.npm_cache_key(lock_hash, "v24.1.0", "11.2.0", "linux-ubuntu24.04-x86_64-glibc2.39")
        self.assertIn(lock_hash, key)
        self.assertIn("node-v24.1.0", key)
        self.assertIn("npm-11.2.0", key)
        self.assertIn("linux-ubuntu24.04-x86_64-glibc2.39", key)
        self.assertNotEqual(key, wt.npm_cache_key(lock_hash, "v24.1.1", "11.2.0", "linux-ubuntu24.04-x86_64-glibc2.39"))

    def test_prisma_key_changes_when_any_lockfile_changes(self):
        base = wt.prisma_cache_key(["a" * 64, "b" * 64], "v24.1.0", "11.2.0", "linux-x64")
        changed = wt.prisma_cache_key(["a" * 64, "c" * 64], "v24.1.0", "11.2.0", "linux-x64")
        self.assertNotEqual(base, changed)

    def test_pub_cache_uses_pubspec_lock_and_toolchain(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            mobile = root / "apps" / "mobile"
            mobile.mkdir(parents=True)
            lockfile = mobile / "pubspec.lock"
            lockfile.write_text("packages: {}\n", encoding="utf-8")
            flutter_home = root / "flutter"
            version_file = flutter_home / "bin" / "cache" / "dart-sdk" / "version"
            version_file.parent.mkdir(parents=True)
            version_file.write_text("3.12.1\n", encoding="utf-8")
            actual = wt.pub_cache_path(root, flutter_home, "3.44.1")
            expected_hash = hashlib.sha256(lockfile.read_bytes()).hexdigest()
            self.assertIn(expected_hash, str(actual))
            self.assertIn("flutter-3.44.1", str(actual))
            self.assertIn("dart-3.12.1", str(actual))

    def test_flutter_dart_version_fallback_parses_banner_prefixed_machine_output(self):
        output = (
            "Building flutter tool...\nWelcome to Flutter!\n"
            + json.dumps({"frameworkVersion": "3.44.1", "dartSdkVersion": "3.12.1"})
        )
        completed = subprocess.CompletedProcess(args=[], returncode=0, stdout=output, stderr="")

        with tempfile.TemporaryDirectory() as temp_dir:
            flutter_home = Path(temp_dir) / "flutter-sdk"
            with patch.object(wt.subprocess, "run", return_value=completed) as run:
                self.assertEqual(wt.flutter_dart_version(flutter_home), "3.12.1")

            command = run.call_args.args[0]
            environment = run.call_args.kwargs["env"]
            self.assertEqual(
                command,
                [
                    str(flutter_home / "bin" / "flutter"),
                    "--disable-analytics",
                    "--version",
                    "--machine",
                ],
            )
            self.assertEqual(environment["CI"], "true")


class FlutterPinTests(unittest.TestCase):
    def test_workflows_are_used_when_no_fvmrc_exists(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            workflow_dir = root / ".github" / "workflows"
            workflow_dir.mkdir(parents=True)
            (workflow_dir / "mobile.yml").write_text(
                'with:\n  flutter-version: "3.44.1"\n', encoding="utf-8"
            )
            mobile_dir = root / "apps" / "mobile"
            mobile_dir.mkdir(parents=True)
            (mobile_dir / "pubspec.yaml").write_text(
                "environment:\n  sdk: '>=3.4.0 <4.0.0'\n", encoding="utf-8"
            )
            self.assertEqual(wt.read_flutter_pin(root), ("3.44.1", ".github/workflows/mobile.yml"))

    def test_fvmrc_overrides_duplicate_workflow_pin(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / ".fvmrc").write_text('{"flutter":"3.44.1"}\n', encoding="utf-8")
            self.assertEqual(wt.read_flutter_pin(root), ("3.44.1", ".fvmrc"))

    def test_disagreeing_workflows_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            workflow_dir = root / ".github" / "workflows"
            workflow_dir.mkdir(parents=True)
            (workflow_dir / "one.yml").write_text("flutter-version: 3.44.1\n", encoding="utf-8")
            (workflow_dir / "two.yml").write_text("flutter-version: 3.47.0\n", encoding="utf-8")
            with self.assertRaises(wt.ToolError):
                wt.read_flutter_pin(root)

    def test_mobile_bootstrap_creates_lock_in_private_cache_then_promotes_by_hash(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            home = Path(temp_dir) / "home"
            home.mkdir()
            root = Path(temp_dir) / "repo"
            workflows = root / ".github" / "workflows"
            workflows.mkdir(parents=True)
            (workflows / "mobile.yml").write_text("flutter-version: 3.44.1\n", encoding="utf-8")
            mobile = root / "apps" / "mobile"
            mobile.mkdir(parents=True)
            (mobile / "pubspec.yaml").write_text("name: sample\n", encoding="utf-8")
            flutter_home = Path(temp_dir) / "flutter-3.44.1"
            flutter_bin = flutter_home / "bin" / "flutter"
            flutter_bin.parent.mkdir(parents=True)
            flutter_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            dart_version = flutter_home / "bin" / "cache" / "dart-sdk" / "version"
            dart_version.parent.mkdir(parents=True)
            dart_version.write_text("3.12.1\n", encoding="utf-8")

            calls = []

            def fake_run(args, cwd, env, check):
                calls.append((args, Path(cwd), dict(env)))
                if args[-2:] == ["pub", "get"]:
                    (Path(cwd) / "pubspec.lock").write_text("packages: {}\n", encoding="utf-8")
                return wt.subprocess.CompletedProcess(args, 0)

            with patch.object(wt.Path, "home", return_value=home), patch.object(
                wt.subprocess, "run", side_effect=fake_run
            ):
                env, cache_path = wt.mobile_environment(root, flutter_home)

            expected_hash = hashlib.sha256((mobile / "pubspec.lock").read_bytes()).hexdigest()
            self.assertIn(expected_hash, str(cache_path))
            self.assertEqual(env["PUB_CACHE"], str(cache_path))
            self.assertTrue(cache_path.is_dir())
            self.assertEqual(len(calls), 2)
            self.assertIn(".bootstrap-", calls[0][2]["PUB_CACHE"])
            self.assertEqual(calls[1][2]["PUB_CACHE"], str(cache_path))
            self.assertTrue((home / ".cache" / "baloot-pub" / ".locks").is_dir())


if __name__ == "__main__":
    unittest.main()
