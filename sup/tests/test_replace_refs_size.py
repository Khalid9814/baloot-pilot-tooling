"""Replacement refs must not change candidate size measurements."""

import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from sup.ci import format_guard
from sup.checks import size_guard
from sup.engine import diff_size


class SizeReplacementRefs(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "test")
        self.git("config", "user.email", "test@example.invalid")

    def git(self, *args):
        return subprocess.run(
            [shutil.which("git"), "-C", str(self.repo), *args],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ).stdout.decode().strip()

    def commit(self):
        self.git("add", "-A")
        self.git("-c", "core.hooksPath=/dev/null", "commit", "-qm", "snapshot", "--allow-empty")
        return self.git("rev-parse", "HEAD")

    def write(self, path, content):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")

    def policy(self):
        self.write("sup/checks/other-text-debt.json", json.dumps({
            "version": 2,
            "byte_limit": 262144,
            "exceptions": [],
        }))

    @staticmethod
    def lines(count):
        return "".join(f"value_{index} = {index}\n" for index in range(count))

    def test_size_guard_replace_ref_keeps_line_cap(self):
        self.write("production.py", self.lines(700))
        self.write("sup/checks/size-debt.json", "[]")
        self.policy()
        anchor = self.commit()
        anchor_blob = self.git("rev-parse", "HEAD:production.py")
        self.write("production.py", self.lines(600))
        debt = [{"path": "production.py", "base_blob": anchor_blob, "count": 700}]
        self.write("sup/checks/size-debt.json", json.dumps(debt))
        self.policy()
        base = self.commit()
        self.write("production.py", self.lines(700))
        self.write("sup/checks/size-debt.json", json.dumps(debt))
        self.policy()
        fake = self.commit()
        self.git("replace", base, fake)
        self.write("production.py", self.lines(601))
        self.write("sup/checks/size-debt.json", json.dumps(debt))
        self.policy()
        self.git("add", "-f", "production.py", "sup/checks/size-debt.json")
        with patch.object(size_guard, "ANCHOR", anchor), patch.dict(os.environ):
            os.environ.pop("GIT_NO_REPLACE_OBJECTS", None)
            result = size_guard.check(self.repo, base, git_root=self.repo)
        self.assertEqual(result, (["production.py: 601 > 600"], []))

    def test_diff_size_replace_ref_keeps_production_cap(self):
        base = self.commit()
        self.write("production.py", self.lines(401))
        candidate = self.commit()
        candidate_tree = self.git("rev-parse", "HEAD^{tree}")
        self.git("replace", candidate_tree, self.git("rev-parse", f"{base}^{{tree}}"))
        with patch.dict(os.environ):
            os.environ.pop("GIT_NO_REPLACE_OBJECTS", None)
            result = diff_size.measure_diff(
                self.repo, self.git("rev-parse", f"{base}^{{tree}}"), candidate_tree
            )
        self.assertIn("production: 401 (limit 400)", result["failures"])

    def format_repo(self, content):
        self.write("sample.py", "x = 1\n")
        base = self.commit()
        self.write("sample.py", content)
        head = self.commit()
        self.git("replace", head, base)
        return base, head

    def run_format_guard(self, base, head):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with patch.dict(os.environ):
            os.environ.pop("GIT_NO_REPLACE_OBJECTS", None)
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                status = format_guard.main([
                    "--git-root", str(self.repo), "--base", base, "--head", head
                ])
        return status, stdout.getvalue(), stderr.getvalue()

    def test_format_guard_replace_ref_keeps_source_byte_cap(self):
        base, head = self.format_repo("x = 1\n" + ("#" * 1_048_570) + "\n")
        self.assertEqual(self.run_format_guard(base, head), (
            2, "", "format_guard: cannot inspect Python diff\n"
        ))

    def test_format_guard_literal_diff_ignores_replacement_refs(self):
        base, head = self.format_repo("x = 1; y = 2\n")
        self.assertEqual(self.run_format_guard(base, head), (
            1, "sample.py:1: x = 1; y = 2\n", ""
        ))
