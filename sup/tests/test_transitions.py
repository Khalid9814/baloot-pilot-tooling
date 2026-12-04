"""Tests for the static lifecycle transition ledger checker."""

import contextlib
import io
import os
import runpy
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from sup.engine.transitions import check_transitions, main


class Transitions(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "docs/engine").mkdir(parents=True)
        (self.root / "sup/tests").mkdir(parents=True)
        self.write_ledger("A")
        self.write_test()

    def tearDown(self):
        self.temp.cleanup()

    def write_test(self, source=None):
        path = self.root / "sup/tests/test_sample.py"
        path.write_text(source or "import unittest\nclass Case(unittest.TestCase):\n def test_ok(self): pass\n")

    def write_ledger(self, required="A", test="UNCOVERED", rows=None, header=None):
        header = header or (
            "| id | transition | implemented at | guard / decision | state read / written | "
            "lock / boundary | regression tests | coverage note |"
        )
        entries = rows or [f"| A | t | x | g | s | l | {test} | note |"]
        body = "\n".join(entries)
        source = f"## Required transition ids\n\n{required}\n\n{header}\n|---|---|---|---|---|---|---|---|\n{body}\n"
        (self.root / "docs/engine/transitions.md").write_text(source)

    def check(self, **kwargs):
        return check_transitions(self.root, **kwargs)

    def test_ledger_required_ids_are_generic(self):
        self.write_ledger("arbitrary")
        self.write_ledger("arbitrary", rows=["| arbitrary | t | x | g | s | l | UNCOVERED | n |"])
        self.assertEqual([], self.check())

    def test_caller_required_ids_override_ledger(self):
        self.assertEqual([], self.check(required_ids={"A"}))

    def test_caller_required_ids_replace_ledger_ids(self):
        self.assertEqual(["required transition missing: B"], self.check(required_ids={"B"}))

    def test_empty_caller_required_ids_replace_ledger_ids(self):
        row = "| A | t | x | g | s | l | UNCOVERED | n |"
        self.write_ledger("B", rows=[row])
        self.assertEqual([], self.check(required_ids=set()))

    def test_existing_test_id_passes(self):
        value = "`sup.tests.test_sample.Case.test_ok`"
        self.write_ledger("A", value)
        self.assertEqual([], self.check())

    def test_missing_test_id_refuses_exactly(self):
        value = "sup.tests.test_sample.Case.test_missing"
        self.write_ledger("A", value)
        self.assertEqual([f"transition A references missing test id: {value}"], self.check())

    def test_quoted_missing_test_ids_refuse_once(self):
        missing = "sup.tests.test_sample.Case.test_missing"
        for cell in [f"`{missing}`", f"sup.tests.test_sample.Case.test_ok; `{missing}`"]:
            with self.subTest(cell=cell):
                self.write_ledger("A", cell)
                self.assertEqual(
                    [f"transition A references missing test id: {missing}"],
                    self.check(),
                )

    def test_missing_test_id_stops_after_first_exactly(self):
        first = "sup.tests.test_sample.Case.test_missing_first"
        second = "sup.tests.test_sample.Case.test_missing_second"
        self.write_ledger("A", f"{first}; {second}")
        self.assertEqual([f"transition A references missing test id: {first}"], self.check())

    def test_empty_regression_cell_refuses_exactly(self):
        self.write_ledger("A", "")
        self.assertEqual(["transition A has no regression test or UNCOVERED"], self.check())

    def test_invalid_regression_cell_refuses_exactly(self):
        real_id = "sup.tests.test_sample.Case.test_ok"
        self.write_test(
            "import unittest\n"
            "class Case(unittest.TestCase):\n"
            " def test_ok(self): pass\n"
            " def helper(self): pass\n"
        )
        for cell in [
            "prose",
            "UNCOVERED; prose",
            "id1;id2",
            "id1, id2",
            "Nest.helper",
            f"{real_id};{real_id}",
            f"{real_id}, {real_id}",
            "sup.tests.test_sample.Case.helper",
        ]:
            with self.subTest(cell=cell):
                self.write_ledger("A", cell)
                self.assertEqual([f"transition A has invalid regression test cell: {cell}"], self.check())

    def test_uncovered_mixed_with_test_id_refuses_exactly(self):
        test_id = "sup.tests.test_sample.Case.test_ok"
        cell = f"UNCOVERED; {test_id}"
        self.write_ledger("A", cell)
        self.assertEqual([f"transition A has invalid regression test cell: {cell}"], self.check())

    def test_double_backticks_refuse_exactly(self):
        test_id = "sup.tests.test_sample.Case.test_ok"
        cell = f"``{test_id}``"
        self.write_ledger("A", cell)
        self.assertEqual([f"transition A has invalid regression test cell: {cell}"], self.check())

    def test_blank_transition_id_refuses_exactly(self):
        row = "|  | t | x | g | s | l | UNCOVERED | n |"
        self.write_ledger(rows=[row])
        self.assertEqual(["transition row id missing or duplicated"], self.check())

    def test_semicolon_space_separates_valid_test_ids(self):
        test_id = "sup.tests.test_sample.Case.test_ok"
        self.write_ledger("A", f"{test_id}; {test_id}")
        self.assertEqual([], self.check())

    def test_every_ledger_required_id_is_mandatory(self):
        self.write_ledger("A, B")
        self.assertEqual(["required transition missing: B"], self.check())

    def test_missing_required_transition_ids_are_sorted_exactly(self):
        expected = [
            "required transition missing: X1",
            "required transition missing: X2",
            "required transition missing: X3",
            "required transition missing: X4",
        ]
        self.write_ledger("X4, X3, X2, X1")
        self.assertEqual(expected, self.check())
        self.write_ledger("A")
        self.assertEqual(expected, self.check(required_ids={"X4", "X3", "X2", "X1"}))

    def test_required_ids_section_refuses_exactly(self):
        path = self.root / "docs/engine/transitions.md"
        original = path.read_text()
        path.write_text(original.replace("## Required transition ids", "## Other"))
        self.assertEqual(["required transition ids section missing or duplicated"], self.check())
        path.write_text(original + "\n## Required transition ids\n\nA\n")
        self.assertEqual(["required transition ids section missing or duplicated"], self.check())

    def test_required_ids_heading_must_be_exact(self):
        path = self.root / "docs/engine/transitions.md"
        original = path.read_text()
        self.assertEqual([], self.check())
        heading_variants = [
            "## Required transition ids ##",
            "##  Required transition ids",
            "Required transition ids\n---",
        ]
        message = ["required transition ids section missing or duplicated"]
        for heading in heading_variants:
            with self.subTest(heading=heading):
                path.write_text(original.replace("## Required transition ids", heading, 1))
                self.assertEqual(message, self.check())

    def test_duplicate_required_id_refuses_exactly(self):
        for text in ["", "A, A", "A,"]:
            self.write_ledger(text)
            self.assertEqual(["required transition id missing or duplicated"], self.check())

    def test_duplicate_transition_id_refuses_exactly(self):
        row = "| A | t | x | g | s | l | UNCOVERED | n |"
        self.write_ledger("A", rows=[row, row])
        self.assertEqual(["transition row id missing or duplicated"], self.check())

    def test_table_headers_are_exact(self):
        self.write_ledger(header="| id | wrong |")
        self.assertEqual(["transition table missing or malformed"], self.check())
        wrong_header = (
            "| id | wrong | implemented at | guard / decision | state read / written | "
            "lock / boundary | regression tests | coverage note |"
        )
        self.write_ledger(header=wrong_header)
        self.assertEqual(["transition table missing or malformed"], self.check())

    def test_header_only_table_refuses_exactly(self):
        path = self.root / "docs/engine/transitions.md"
        header = (
            "| id | transition | implemented at | guard / decision | state read / written | "
            "lock / boundary | regression tests | coverage note |"
        )
        path.write_text(
            "## Required transition ids\n\nA\n\n"
            + header
            + "\n|---|---|---|---|---|---|---|---|\n"
        )
        self.assertEqual(["transition table missing or malformed"], self.check())

    def test_malformed_row_width_refuses_exactly(self):
        self.write_ledger(rows=["| A | t | x | g | s | l | UNCOVERED | n | extra |"])
        self.assertEqual(["transition table missing or malformed"], self.check())
        self.write_ledger(rows=["| A | t | x | g | s | l | UNCOVERED |"])
        self.assertEqual(["transition table missing or malformed"], self.check())
        row = "| A | t | x | g | s | l | UNCOVERED | n\x0c |"
        self.write_ledger(rows=[row])
        self.assertEqual([], self.check())

    def test_control_characters_before_heading_preserve_line_mapping(self):
        path = self.root / "docs/engine/transitions.md"
        original = path.read_text()
        for character in ["\x0c", "\x85"]:
            with self.subTest(character=ord(character)):
                path.write_text("before" + character + "\n" + original)
                self.assertEqual([], self.check())

    def test_escaped_pipe_cell_uses_parser_metadata(self):
        row = r"| A | t\|x | x | g | s | l | UNCOVERED | n |"
        self.write_ledger(rows=[row])
        self.assertEqual([], self.check())

    def test_crlf_ledger_is_accepted(self):
        path = self.root / "docs/engine/transitions.md"
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual([], self.check())

    def test_source_paths_refuse_traversal_and_symlinked_parents_exactly(self):
        outside_file = self.root.parent / (self.root.name + "-outside.md")
        outside = self.root.parent / (self.root.name + "-outside")
        try:
            outside_file.write_text((self.root / "docs/engine/transitions.md").read_text())
            self.assertEqual(
                ["cannot read transition ledger: ../" + outside_file.name],
                self.check(table_path="../" + outside_file.name),
            )
            outside.mkdir()
            (outside / "transitions.md").write_text("external")
            (self.root / "docs/engine/linked").symlink_to(outside, target_is_directory=True)
            message = "cannot read transition ledger: docs/engine/linked/transitions.md"
            self.assertEqual([message], self.check(table_path="docs/engine/linked/transitions.md"))
        finally:
            (self.root / "docs/engine/linked").unlink(missing_ok=True)
            (outside / "transitions.md").unlink(missing_ok=True)
            if outside.exists():
                outside.rmdir()
            outside_file.unlink(missing_ok=True)

    def test_duplicate_transition_table_refuses_exactly(self):
        path = self.root / "docs/engine/transitions.md"
        path.write_text(path.read_text() + "\n| a | b |\n|---|---|\n| x | y |\n")
        self.assertEqual(["transition table missing or malformed"], self.check())

    def test_only_direct_testcase_methods_are_discoverable(self):
        sources = [
            "import unittest\nclass Case(unittest.TestCase):\n class Nest:\n  def test_ok(self): pass\n",
            "import unittest\nclass Case(unittest.TestCase):\n def helper(self): pass\n",
            "import unittest\nclass Parent(unittest.TestCase):\n def test_ok(self): pass\nclass Case(Parent): pass\n",
        ]
        expected = ["transition A references missing test id: sup.tests.test_sample.Case.test_ok"]
        for source in sources:
            self.write_test(source)
            self.write_ledger("A", "sup.tests.test_sample.Case.test_ok")
            self.assertEqual(expected, self.check())

    def test_project_fixture_base_is_refused(self):
        self.write_test("class Fixture: pass\nclass Case(Fixture):\n def test_ok(self): pass\n")
        self.write_ledger("A", "sup.tests.test_sample.Case.test_ok")
        message = "transition A references missing test id: sup.tests.test_sample.Case.test_ok"
        self.assertEqual([message], self.check())

    def test_directly_imported_testcase_is_discoverable(self):
        self.write_test(
            "from unittest import TestCase\n"
            "class Case(TestCase):\n"
            " def test_ok(self): pass\n"
        )
        self.write_ledger("A", "sup.tests.test_sample.Case.test_ok")
        self.assertEqual([], self.check())

    def test_foreign_testcase_import_is_refused(self):
        self.write_test(
            "from other import TestCase\n"
            "class Case(TestCase):\n"
            " def test_ok(self): pass\n"
        )
        self.write_ledger("A", "sup.tests.test_sample.Case.test_ok")
        message = "transition A references missing test id: sup.tests.test_sample.Case.test_ok"
        self.assertEqual([message], self.check())

    def test_non_testcase_unittest_import_alias_is_refused(self):
        self.write_test(
            "from unittest import SomethingElse as TestCase\n"
            "class Case(TestCase):\n"
            " def test_ok(self): pass\n"
        )
        self.write_ledger("A", "sup.tests.test_sample.Case.test_ok")
        message = "transition A references missing test id: sup.tests.test_sample.Case.test_ok"
        self.assertEqual([message], self.check())

    def test_function_local_testcase_import_is_refused(self):
        self.write_test(
            "class Case(TestCase):\n"
            " def test_ok(self): pass\n"
            "def helper():\n"
            " from unittest import TestCase\n"
        )
        self.write_ledger("A", "sup.tests.test_sample.Case.test_ok")
        message = "transition A references missing test id: sup.tests.test_sample.Case.test_ok"
        self.assertEqual([message], self.check())

    def test_nested_testcase_class_is_refused(self):
        self.write_test(
            "import unittest\n"
            "class Container:\n"
            " class Case(unittest.TestCase):\n"
            "  def test_ok(self): pass\n"
        )
        self.write_ledger("A", "sup.tests.test_sample.Case.test_ok")
        message = "transition A references missing test id: sup.tests.test_sample.Case.test_ok"
        self.assertEqual([message], self.check())

    def test_direct_run_adds_repository_root_to_import_path(self):
        module_path = Path(__file__).resolve().parents[1] / "engine" / "transitions.py"
        repository_root = module_path.parents[2]
        saved_sup_modules = {
            name: module
            for name, module in sys.modules.items()
            if name == "sup" or name.startswith("sup.")
        }
        try:
            for name in saved_sup_modules:
                sys.modules.pop(name, None)
            restricted_path = [
                item
                for item in sys.path
                if Path(item or ".").resolve() != repository_root
            ]
            with patch.object(sys, "path", restricted_path):
                with contextlib.redirect_stdout(io.StringIO()):
                    runpy.run_path(str(module_path), run_name="transitions_direct_probe")
        finally:
            for name in list(sys.modules):
                if name == "sup" or name.startswith("sup."):
                    sys.modules.pop(name, None)
            sys.modules.update(saved_sup_modules)

    def test_unimported_bare_testcase_is_refused(self):
        self.write_test(
            "class Case(TestCase):\n"
            " def test_ok(self): pass\n"
        )
        self.write_ledger("A", "sup.tests.test_sample.Case.test_ok")
        self.assertEqual(
            ["transition A references missing test id: sup.tests.test_sample.Case.test_ok"],
            self.check(),
        )

    def test_non_unittest_testcase_attribute_is_refused(self):
        self.write_test(
            "import arbitrary\n"
            "class Case(arbitrary.TestCase):\n"
            " def test_ok(self): pass\n"
        )
        self.write_ledger("A", "sup.tests.test_sample.Case.test_ok")
        self.assertEqual(
            ["transition A references missing test id: sup.tests.test_sample.Case.test_ok"],
            self.check(),
        )

    def test_async_test_methods_exist(self):
        self.write_test("import unittest\nclass Case(unittest.TestCase):\n async def test_ok(self): pass\n")
        self.write_ledger("A", "sup.tests.test_sample.Case.test_ok")
        self.assertEqual([], self.check())

    def test_ledger_read_failures_refuse_exactly(self):
        self.assertEqual(["cannot read transition ledger: docs/missing.md"], self.check(table_path="docs/missing.md"))
        path = self.root / "docs/engine/transitions.md"
        original = path.read_bytes()
        path.write_bytes(original + b" " * (262144 - len(original)))
        self.assertEqual([], self.check())
        path.write_bytes(original + b" " * (262145 - len(original)))
        self.assertEqual(["cannot read transition ledger: docs/engine/transitions.md"], self.check())
        path.write_bytes(b"\xff")
        self.assertEqual(["cannot read transition ledger: docs/engine/transitions.md"], self.check())
        path.write_bytes(b"\xff\xfe" + original)
        self.assertEqual(["cannot read transition ledger: docs/engine/transitions.md"], self.check())
        path.unlink()
        path.symlink_to("gone")
        self.assertEqual(["cannot read transition ledger: docs/engine/transitions.md"], self.check())
        path.unlink()
        path.mkdir()
        self.assertEqual(["cannot read transition ledger: docs/engine/transitions.md"], self.check())
        path.rmdir()
        os.mkfifo(path)
        result = []
        worker = threading.Thread(target=lambda: result.extend(self.check()), daemon=True)
        worker.start()
        worker.join(timeout=2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(["cannot read transition ledger: docs/engine/transitions.md"], result)

    def test_test_source_read_failures_refuse_exactly(self):
        self.write_ledger("A", "sup.tests.test_sample.Case.test_ok")
        self.assertEqual([], self.check())
        path = self.root / "sup/tests/test_sample.py"
        original = path.read_bytes()
        path.write_bytes(original + b" " * (524288 - len(original)))
        self.assertEqual([], self.check())
        path.write_bytes(original + b" " * (524289 - len(original)))
        self.assertEqual(["cannot read transition tests: sup/tests/test_sample.py"], self.check())
        path.write_bytes(b"x = '\xff'\n")
        self.assertEqual(["cannot read transition tests: sup/tests/test_sample.py"], self.check())
        path.write_bytes(b"\xff\xfe" + original)
        self.assertEqual(["cannot read transition tests: sup/tests/test_sample.py"], self.check())
        path.write_bytes(b"class Case(:\n")
        self.assertEqual(["cannot read transition tests: sup/tests/test_sample.py"], self.check())
        path.unlink()
        path.symlink_to("absent.py")
        self.assertEqual(["cannot read transition tests: sup/tests/test_sample.py"], self.check())
        path.unlink()
        path.mkdir()
        self.assertEqual(["cannot read transition tests: sup/tests/test_sample.py"], self.check())
        path.rmdir()
        os.mkfifo(path)
        result = []
        worker = threading.Thread(target=lambda: result.extend(self.check()), daemon=True)
        worker.start()
        worker.join(timeout=2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(["cannot read transition tests: sup/tests/test_sample.py"], result)

    def test_test_source_decode_and_depth_contract(self):
        base = "import unittest\nclass Case(unittest.TestCase):\n def test_ok(self):\n  "
        for expression in ["a." * 2000 + "b", "+".join(["1"] * 2000)]:
            self.write_test(base + expression + "\n")
            result = self.check()
            self.assertTrue(result == [] or result == ["cannot read transition tests: sup/tests/test_sample.py"])
        for expression in ["a." * 100000 + "b", "+".join(["1"] * 100000)]:
            self.write_test(base + expression + "\n")
            result = self.check()
            self.assertTrue(result == [] or result == [
                "cannot read transition tests: sup/tests/test_sample.py"
            ])

    def test_test_source_parser_failures_refuse_exactly(self):
        self.write_ledger("A", "sup.tests.test_sample.Case.test_ok")
        message = ["cannot read transition tests: sup/tests/test_sample.py"]
        with patch("sup.engine.transitions.ast.parse", side_effect=RecursionError):
            self.assertEqual(message, self.check())
        base = "import unittest\nclass Case(unittest.TestCase):\n def test_ok(self):\n  x = "
        for operator in ["-", "not "]:
            self.write_test(base + operator * 100000 + "True\n")
            self.assertEqual(message, self.check())

    def test_cli_success_contract(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = main([str(self.root)])
        self.assertEqual(0, result)
        self.assertEqual("transition coverage: pass\n", output.getvalue())

    def test_cli_default_root_uses_current_directory(self):
        output = io.StringIO()
        previous = Path.cwd()
        try:
            os.chdir(self.root)
            with contextlib.redirect_stdout(output), patch("sys.argv", ["transitions.py"]):
                result = main()
        finally:
            os.chdir(previous)
        self.assertEqual(0, result)
        self.assertEqual("transition coverage: pass\n", output.getvalue())

    def test_cli_failure_contract(self):
        self.write_ledger("A, B")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = main([str(self.root)])
        self.assertEqual(1, result)
        self.assertEqual("required transition missing: B\n", output.getvalue())

    def test_real_ledger_tracks_current_test_tree(self):
        self.assertEqual([], check_transitions(Path(__file__).resolve().parents[2]))


if __name__ == "__main__":
    unittest.main()
