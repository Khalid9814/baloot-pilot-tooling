import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from sup.ci import format_guard


class FormatGuardTests(unittest.TestCase):
    def repo(self, base_text="x = 1\n", head_text=None, path="sample.py", symlink=False):
        directory = tempfile.TemporaryDirectory()
        root = Path(directory.name)
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        self.git(root, "config", "user.email", "test@example.com")
        self.git(root, "config", "user.name", "Format Guard Test")
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(base_text, encoding="utf-8")
        self.git(root, "add", "--", path)
        self.git(root, "commit", "-qm", "base")
        base = self.git(root, "rev-parse", "HEAD").stdout.strip()
        if head_text is not None:
            target.write_text(head_text, encoding="utf-8", newline="")
        if symlink:
            target.unlink()
            os.symlink("missing-target.py", target)
        self.git(root, "add", "-A", "--", path)
        staged = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=root)
        if staged.returncode:
            self.git(root, "commit", "-qm", "head")
        head = self.git(root, "rev-parse", "HEAD").stdout.strip()
        return directory, root, base, head

    def git(self, root, *args):
        return subprocess.run(
            ["git", *args], cwd=root, check=True, text=True, capture_output=True
        )

    def call(self, root, base, head, extra_env=None, timeout=None, text=True):
        env = os.environ.copy()
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [
                sys.executable,
                "-B",
                str(Path(format_guard.__file__).resolve()),
                "--git-root",
                str(root),
                "--base",
                base,
                "--head",
                head,
            ],
            text=text,
            capture_output=True,
            env=env,
            timeout=timeout,
        )

    def check(self, text, expected=1, path="sample.py", expected_output=None):
        directory, root, base, head = self.repo(head_text=text, path=path)
        self.addCleanup(directory.cleanup)
        result = self.call(root, base, head)
        self.assertEqual(result.returncode, expected, result.stderr + result.stdout)
        if expected == 1:
            self.assertEqual(result.stdout, expected_output)
            self.assertEqual(result.stderr, "")
        if expected == 2:
            self.assertEqual(result.stderr, format_guard.INSPECT_ERROR)
        if expected == 0:
            self.assertEqual(result.stderr, "")
        return result

    def test_main_callable_reports_findings(self):
        directory, root, base, head = self.repo("x = 1\n", "x = 1;\n")
        self.addCleanup(directory.cleanup)
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result = format_guard.main(
                ["--git-root", str(root), "--base", base, "--head", head]
            )
        self.assertEqual(result, 1, stderr.getvalue())
        self.assertEqual(stdout.getvalue(), "sample.py:1: x = 1;\n")
        self.assertEqual(stderr.getvalue(), "", stderr.getvalue())

    def test_real_diff_reports_added_overlong_line(self):
        original = "old = '" + ("x" * 130) + "'\n"
        added = "new = '" + ("y" * 121) + "'\n"
        directory, root, base, head = self.repo(original, original + added + "ok = 1\n")
        self.addCleanup(directory.cleanup)
        result = self.call(root, base, head)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout, f"sample.py:2: {added.rstrip()}\n")

    def test_inter_hunk_context_config_does_not_widen_changed_lines(self):
        base_text = "x = 1\na = 1; b = 2\ny = 1\n"
        directory, root, base, head = self.repo(base_text, "x = 2\na = 1; b = 2\ny = 2\n")
        self.addCleanup(directory.cleanup)
        self.git(root, "config", "diff.interHunkContext", "2")
        result = self.call(root, base, head)
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def test_real_diff_exempts_untouched_violation(self):
        old = "old = '" + ("x" * 130) + "'\n"
        directory, root, base, head = self.repo(old, old + "ok = 1\n")
        self.addCleanup(directory.cleanup)
        result = self.call(root, base, head)
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def test_real_diff_reports_statement_separator_only(self):
        self.check("a = 1; b = 2\n", expected_output="sample.py:1: a = 1; b = 2\n")

    def test_if_inline_body(self):
        self.check("if yes: pass\n", expected_output="sample.py:1: if yes: pass\n")

    def test_for_inline_body(self):
        self.check("for item in items: pass\n", expected_output="sample.py:1: for item in items: pass\n")

    def test_async_for_inline_body(self):
        self.check(
            "async def f():\n    async for item in items: pass\n",
            expected_output="sample.py:2:     async for item in items: pass\n",
        )

    def test_while_inline_body(self):
        self.check("while yes: pass\n", expected_output="sample.py:1: while yes: pass\n")

    def test_while_else_inline_body(self):
        self.check(
            "while yes:\n    pass\nelse: pass\n",
            expected_output="sample.py:3: else: pass\n",
        )

    def test_with_inline_body(self):
        self.check("with thing: pass\n", expected_output="sample.py:1: with thing: pass\n")

    def test_async_with_inline_body(self):
        self.check(
            "async def f():\n    async with thing: pass\n",
            expected_output="sample.py:2:     async with thing: pass\n",
        )

    def test_try_inline_body(self):
        self.check(
            "try: pass\nexcept Exception:\n    pass\n",
            expected_output="sample.py:1: try: pass\n",
        )

    def test_except_inline_body(self):
        self.check(
            "try:\n    pass\nexcept Exception: pass\n",
            expected_output="sample.py:3: except Exception: pass\n",
        )

    def test_if_elif_else_inline_body(self):
        self.check(
            "if a:\n    pass\nelif b:\n    pass\nelse: pass\n",
            expected_output="sample.py:5: else: pass\n",
        )

    def test_loop_else_inline_body(self):
        self.check(
            "for item in items:\n    pass\nelse: pass\n",
            expected_output="sample.py:3: else: pass\n",
        )

    def test_try_else_inline_body(self):
        self.check(
            "try:\n    pass\nexcept Exception:\n    pass\nelse: pass\n",
            expected_output="sample.py:5: else: pass\n",
        )

    def test_try_finally_inline_body(self):
        self.check("try:\n    pass\nfinally: pass\n", expected_output="sample.py:3: finally: pass\n")

    def test_def_inline_body(self):
        self.check("def f(): pass\n", expected_output="sample.py:1: def f(): pass\n")

    def test_async_def_inline_body(self):
        self.check("async def f(): pass\n", expected_output="sample.py:1: async def f(): pass\n")

    def test_class_inline_body(self):
        self.check("class C: pass\n", expected_output="sample.py:1: class C: pass\n")

    def test_deleted_python_file_is_skipped(self):
        directory, root, base, head = self.repo("x = 1\n")
        path = root / "sample.py"
        path.unlink()
        self.git(root, "add", "-u")
        self.git(root, "commit", "-qm", "delete")
        head = self.git(root, "rev-parse", "HEAD").stdout.strip()
        self.addCleanup(directory.cleanup)
        self.assertEqual(self.call(root, base, head).returncode, 0)

    def test_pep263_utf8_cookie_passes_and_latin1_refuses(self):
        self.check("# coding: utf-8\nx = 'é'\n", expected=0)
        self.check("# coding: latin-1\nx = 1\n", expected=2)

    def test_match_case_inline_body(self):
        self.check(
            "match value:\n    case 1: pass\n",
            expected_output="sample.py:2:     case 1: pass\n",
        )

    def test_except_star_inline_body(self):
        self.check(
            "try:\n    pass\nexcept* Exception: pass\n",
            expected_output="sample.py:3: except* Exception: pass\n",
        )

    def test_reads_head_blob_not_worktree(self):
        directory, root, base, head = self.repo("y = 1\n", "x = 1\n")
        (root / "sample.py").write_text("bad = 1; worse = 2\n", encoding="utf-8")
        self.addCleanup(directory.cleanup)
        self.assertEqual(self.call(root, base, head).returncode, 0)

    def test_worktree_fifo_is_not_opened(self):
        directory, root, base, head = self.repo("y = 1\n", "x = 1\n")
        path = root / "sample.py"
        path.unlink()
        os.mkfifo(path)
        self.addCleanup(directory.cleanup)
        result = []
        def run_guard():
            try:
                result.append(self.call(root, base, head, timeout=2))
            except subprocess.TimeoutExpired as error:
                result.append(error)

        worker = threading.Thread(target=run_guard)
        worker.daemon = True
        worker.start()
        worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertIsInstance(result[0], subprocess.CompletedProcess)
        self.assertEqual(result[0].returncode, 0)

    def test_invalid_utf8_refuses_and_valid_twin_passes(self):
        directory, root, base, head = self.repo()
        self.addCleanup(directory.cleanup)
        raw = b"x = 1\n\ny = \"PLACEHOLDER\"\n".replace(b"PLACEHOLDER", b"\xff")
        (root / "sample.py").write_bytes(raw)
        self.git(root, "add", "sample.py")
        self.git(root, "commit", "-qm", "invalid utf8")
        bad_head = self.git(root, "rev-parse", "HEAD").stdout.strip()
        result = self.call(root, base, bad_head)
        self.assertEqual((result.returncode, result.stderr), (2, format_guard.INSPECT_ERROR))
        (root / "sample.py").write_bytes(b'value = "valid"\n')
        self.git(root, "add", "sample.py")
        self.git(root, "commit", "-qm", "valid utf8")
        good_head = self.git(root, "rev-parse", "HEAD").stdout.strip()
        self.assertEqual(self.call(root, base, good_head).returncode, 0)

    def test_bom_refuses(self):
        self.check("\ufeffx = 1\n", expected=2)

    def test_binary_python_refuses(self):
        directory, root, base, head = self.repo()
        self.addCleanup(directory.cleanup)
        (root / "sample.py").write_bytes(b"\x00\xff\x00\n")
        self.git(root, "add", "sample.py")
        self.git(root, "commit", "-qm", "binary")
        head = self.git(root, "rev-parse", "HEAD").stdout.strip()
        result = self.call(root, base, head)
        self.assertEqual((result.returncode, result.stderr), (2, format_guard.INSPECT_ERROR))

    def test_bad_base_exits_two(self):
        directory, root, _, head = self.repo(head_text="x = 1\n")
        self.addCleanup(directory.cleanup)
        result = self.call(root, "missing-base", head)
        self.assertEqual((result.returncode, result.stderr), (2, format_guard.INSPECT_ERROR))

    def test_empty_refs_exit_two(self):
        directory, root, _, head = self.repo(head_text="x = 1\n")
        self.addCleanup(directory.cleanup)
        for base, candidate in (("", head), ("HEAD", "")):
            result = self.call(root, base, candidate)
            self.assertEqual((result.returncode, result.stderr), (2, format_guard.INSPECT_ERROR))

    def test_syntax_error_exits_two(self):
        self.check("if:\n", expected=2)

    def test_width_120_passes_121_fails(self):
        self.check("x = '" + ("a" * 114) + "'\n", expected=0)
        line = "x = '" + ("a" * 115) + "'"
        self.check(line + "\n", expected_output=f"sample.py:1: {line}\n")

    def test_width_counts_codepoints(self):
        self.check("x = '" + ("é" * 114) + "'\n", expected=0)

    def test_single_line_hunk_without_count(self):
        self.check("if yes: pass\n", expected_output="sample.py:1: if yes: pass\n")

    def test_deletion_only_hunk_reports_nothing(self):
        bad = "bad = 1; bad = 2\n"
        base_text = "ok = 1\n" + bad + "remove = 1\n"
        head_text = "ok = 1\n" + bad
        directory, root, base, head = self.repo(base_text, head_text)
        self.addCleanup(directory.cleanup)
        self.assertEqual(self.call(root, base, head).returncode, 0)

    def test_deletion_only_hunk_still_inspects_head_source(self):
        directory, root, base, head = self.repo("if:\nremove = 1\n", "if:\n")
        self.addCleanup(directory.cleanup)
        result = self.call(root, base, head)
        self.assertEqual((result.returncode, result.stderr), (2, format_guard.INSPECT_ERROR))

    def test_semicolons_inside_strings_are_ignored(self):
        self.check("text = ';'\nf = f\"{';'}\"\n", expected=0)

    def test_semicolon_inside_comment_is_ignored(self):
        self.check("x = 1  # ;\n", expected=0)

    def test_trailing_semicolon_is_reported(self):
        self.check("x = 1;\n", expected_output="sample.py:1: x = 1;\n")

    def test_width_and_separator_emit_one_finding(self):
        line = "x = 1; " + (" " * 115)
        self.check(line + "\n", expected_output=f"sample.py:1: {line}\n")

    def test_crlf_lines_have_stable_output(self):
        boundary = "x = '" + ("a" * 114) + "'\r\n"
        self.check(boundary, expected=0)
        directory, root, base, head = self.repo(head_text="x = 1;\r\n")
        self.addCleanup(directory.cleanup)
        result = self.call(root, base, head, text=False)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stderr, b"")
        self.assertEqual(result.stdout, b"sample.py:1: x = 1;\n")
        self.assertNotIn(b"\r", result.stdout)

    def test_unicode_line_separator_keeps_number(self):
        self.check(
            "x = ' ';\ny = 1;\n",
            expected_output="sample.py:1: x = ' ';\nsample.py:2: y = 1;\n",
        )

    def test_findings_sort_by_path_then_line(self):
        directory, root, base, head = self.repo("x = 1\n", path="z.py")
        (root / "a.py").write_text("x = 1;\n", encoding="utf-8")
        (root / "z.py").write_text("x = 1;\n", encoding="utf-8")
        self.git(root, "add", "-A")
        self.git(root, "commit", "-qm", "sort")
        head = self.git(root, "rev-parse", "HEAD").stdout.strip()
        self.addCleanup(directory.cleanup)
        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch.object(
            format_guard, "_changed_paths", return_value=["z.py", "a.py"]
        ), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result = format_guard.main(
                ["--git-root", str(root), "--base", base, "--head", head]
            )
        self.assertEqual(result, 1)
        self.assertEqual(stdout.getvalue(), "a.py:1: x = 1;\nz.py:1: x = 1;\n")
        self.assertEqual(stderr.getvalue(), "")

    def test_reindent_is_a_changed_line(self):
        directory, root, base, head = self.repo(" " * 120 + "\n", " " * 121 + "\n")
        self.addCleanup(directory.cleanup)
        result = self.call(root, base, head)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, f"sample.py:1: {' ' * 121}\n")
        self.assertEqual(result.stderr, "")

    def test_pure_rename_checks_moved_lines(self):
        directory, root, base, head = self.repo("if yes: pass\n", "if yes: pass\n")
        self.addCleanup(directory.cleanup)
        (root / "sample.py").rename(root / "renamed.py")
        self.git(root, "add", "-A")
        self.git(root, "commit", "-qm", "rename")
        head = self.git(root, "rev-parse", "HEAD").stdout.strip()
        result = self.call(root, base, head)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "renamed.py:1: if yes: pass\n")
        self.assertEqual(result.stderr, "")

    def test_space_and_non_ascii_paths_use_nul_names(self):
        result = self.check(
            "x = 1;\n",
            path="folder/café name.py",
            expected_output="folder/café name.py:1: x = 1;\n",
        )

    def test_git_call_timeout_exits_two(self):
        directory, root, base, head = self.repo(head_text="x = 2\n")
        self.addCleanup(directory.cleanup)
        shim_dir = root / "shim"
        shim_dir.mkdir()
        template = shim_dir / "git-template"
        template.write_text("#!/bin/sh\nsleep 20\n", encoding="utf-8")
        binary = shim_dir / "git"
        shutil.copy2(template, binary)
        os.chmod(binary, 0o755)
        result = self.call(root, base, head, {"PATH": f"{shim_dir}:{os.environ['PATH']}"})
        self.assertEqual((result.returncode, result.stderr), (2, format_guard.INSPECT_ERROR))

    def test_git_output_cap_exits_two(self):
        directory, root, base, head = self.repo(head_text="x = 1\n")
        self.addCleanup(directory.cleanup)
        shim_dir = root / "shim"
        shim_dir.mkdir()
        template = shim_dir / "git-template"
        template.write_text("#!/bin/sh\nhead -c 5000000 /dev/zero\n", encoding="utf-8")
        binary = shim_dir / "git"
        shutil.copy2(template, binary)
        os.chmod(binary, 0o755)
        result = self.call(root, base, head, {"PATH": f"{shim_dir}:{os.environ['PATH']}"})
        self.assertEqual((result.returncode, result.stderr), (2, format_guard.INSPECT_ERROR))

    def test_glob_path_is_literal(self):
        self.check(
            "x = 1;\n",
            path=":(exclude)guarded.py",
            expected_output=":(exclude)guarded.py:1: x = 1;\n",
        )

    def test_utf16_refuses(self):
        directory, root, base, head = self.repo()
        self.addCleanup(directory.cleanup)
        (root / "sample.py").write_bytes("x = 1\n".encode("utf-16"))
        self.git(root, "add", "sample.py")
        self.git(root, "commit", "-qm", "utf16")
        head = self.git(root, "rev-parse", "HEAD").stdout.strip()
        result = self.call(root, base, head)
        self.assertEqual((result.returncode, result.stderr), (2, format_guard.INSPECT_ERROR))

    def test_syntax_warning_is_captured(self):
        self.check('x = "\\d"\n', expected=0)

    def test_source_cap_is_accepted(self):
        source_cap = 1_048_576
        body = "x = 1\n"
        text = body + ("\n" * (source_cap - len(body)))
        self.check(text, expected=0)

    def test_source_cap_plus_one_refuses(self):
        source_cap = 1_048_576
        prefix = "x = 1\n"
        text = prefix + ("\n" * (source_cap + 1 - len(prefix)))
        self.check(text, expected=2)

    def test_symlink_and_dangling_modes_refuse(self):
        directory, root, base, head = self.repo("x = 1\n", symlink=True)
        self.addCleanup(directory.cleanup)
        result = self.call(root, base, head)
        self.assertEqual((result.returncode, result.stderr), (2, format_guard.INSPECT_ERROR))
        linked = tempfile.TemporaryDirectory()
        link_root = Path(linked.name)
        subprocess.run(["git", "init", "-q", str(link_root)], check=True)
        self.git(link_root, "config", "user.email", "test@example.com")
        self.git(link_root, "config", "user.name", "Format Guard Test")
        sample = link_root / "sample.py"
        sample.write_text("x = 1\n", encoding="utf-8")
        self.git(link_root, "add", "sample.py")
        self.git(link_root, "commit", "-qm", "base")
        link_base = self.git(link_root, "rev-parse", "HEAD").stdout.strip()
        (link_root / "target.py").write_text("x = 1\n", encoding="utf-8")
        sample.unlink()
        os.symlink("target.py", sample)
        self.git(link_root, "add", "-A")
        self.git(link_root, "commit", "-qm", "symlink")
        link_head = self.git(link_root, "rev-parse", "HEAD").stdout.strip()
        self.addCleanup(linked.cleanup)
        linked_result = self.call(link_root, link_base, link_head)
        self.assertEqual((linked_result.returncode, linked_result.stderr), (2, format_guard.INSPECT_ERROR))

    def test_gitlink_mode_refuses(self):
        directory, root, base, head = self.repo()
        self.addCleanup(directory.cleanup)
        self.git(root, "update-index", "--add", "--cacheinfo", f"160000,{head},module.py")
        self.git(root, "commit", "-qm", "gitlink")
        gitlink_head = self.git(root, "rev-parse", "HEAD").stdout.strip()
        result = self.call(root, base, gitlink_head)
        self.assertEqual((result.returncode, result.stderr), (2, format_guard.INSPECT_ERROR))
        for entry in (b"160000 blob", b"100644 commit"):
            record = entry + b" " + b"0" * 40 + b"\tmodule.py\0"
            with mock.patch.object(format_guard, "_git", return_value=record) as git_call:
                with self.assertRaises(format_guard.InspectError):
                    format_guard._source(root, "head", "module.py")
            git_call.assert_called_once()

    def test_recursion_error_exits_two(self):
        directory, root, base, head = self.repo(head_text="x = 2\n")
        self.addCleanup(directory.cleanup)
        for error in (RecursionError, MemoryError):
            stderr = io.StringIO()
            with mock.patch.object(format_guard, "_findings", side_effect=error):
                with contextlib.redirect_stderr(stderr):
                    result = format_guard.main(
                        ["--git-root", str(root), "--base", base, "--head", head]
                    )
            self.assertEqual(result, 2)
            self.assertEqual(stderr.getvalue(), format_guard.INSPECT_ERROR)

    def test_non_utf8_finding_path_exits_two(self):
        directory, root, base, _ = self.repo()
        self.addCleanup(directory.cleanup)
        raw_name = b"bad-\xff.py"
        path = os.path.join(os.fsencode(root), raw_name)
        with open(path, "wb") as source:
            source.write(b"x = 1;\n")
        subprocess.run([b"git", b"add", b"--", raw_name], cwd=os.fsencode(root), check=True)
        subprocess.run(["git", "commit", "-qm", "non-utf8 path"], cwd=root, check=True)
        head = self.git(root, "rev-parse", "HEAD").stdout.strip()
        result = self.call(root, base, head, {"PYTHONIOENCODING": "utf-8"})
        self.assertEqual((result.returncode, result.stderr), (2, format_guard.INSPECT_ERROR))

    def test_selftest_has_separate_format_guard_line(self):
        content = (Path(__file__).parents[1] / "selftest.sh").read_text(encoding="utf-8")
        lines = content.replace(" \\\n  ", " ").splitlines()
        line = (
            'python3 -B "$A/sup/ci/format_guard.py" --git-root '
            '"${PILOT_SIZE_GIT_ROOT:-$A}" --base "$TRUSTED_PR_BASE" --head HEAD '
            '&& ok "Python format guard" || bad "Python format guard"'
        )
        self.assertIn(line, lines)
        index = lines.index(line)
        self.assertTrue(lines[index - 1].endswith('|| bad "script size ratchet"'))
        self.assertNotIn("format_guard", lines[index - 1])


if __name__ == "__main__":
    unittest.main()
