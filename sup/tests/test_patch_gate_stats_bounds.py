import ast
import errno
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))


def _companion():
    spec = importlib.util.spec_from_file_location("patch_stats_companion", SUP / "tests" / "companion_gate_speed.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _emitted():
    source = (SUP / "patch-gate-stats.py").read_text()
    tree = ast.parse(source)
    payload = next(node.value for node in tree.body if isinstance(node, ast.AugAssign)
                   and isinstance(node.target, ast.Name) and node.target.id == "s")
    namespace = {
        "_json": json,
        "os": os,
        "Path": Path,
        "time": time,
        "CACHE_DIR": SUP,
    }
    emitted_source = eval(compile(ast.Expression(payload), "emitted-patch", "eval"), namespace)
    module = SimpleNamespace(**namespace)
    exec(compile(emitted_source, "emitted-patch", "exec"), module.__dict__)
    module.STATS_FILE = module.CACHE_DIR / "stats.tsv"
    return module


class PatchGateStatsBounds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readers = [("companion", _companion), ("emitted", _emitted)]

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def _module(self, factory):
        module = factory()
        module.CACHE_DIR = Path(self.temp.name)
        module._DUR = module.CACHE_DIR / "durations.json"
        module.STATS_FILE = module.CACHE_DIR / "stats.tsv"
        if module._DUR.is_symlink() or module._DUR.is_file() or module._DUR.is_fifo():
            module._DUR.unlink()
        elif module._DUR.is_dir():
            module._DUR.rmdir()
        if module.STATS_FILE.exists():
            module.STATS_FILE.unlink()
        return module

    def _exact_object(self):
        prefix = b'{"a":"'
        suffix = b'"}'
        return prefix + b"x" * (65536 - len(prefix) - len(suffix)) + suffix

    def _assert_refusal_message(self, module, expected, operation):
        with self.assertRaises(module._DurationPathRefused) as raised:
            operation()
        self.assertEqual(str(raised.exception), expected)

    def test_companion_exact_cap_accepted(self):
        module = self._module(_companion)
        module._DUR.write_bytes(self._exact_object())
        self.assertEqual(len(module._load_durations()["a"]), 65536 - len(b'{"a":"') - len(b'"}'))

    def test_emitted_patch_exact_cap_accepted(self):
        module = self._module(_emitted)
        module._DUR.write_bytes(self._exact_object())
        self.assertEqual(len(module._load_durations()["a"]), 65536 - len(b'{"a":"') - len(b'"}'))

    def test_emitted_regular_duration_file_records_stats(self):
        module = self._module(_emitted)
        module._DUR.write_text("{}")
        module.record_stats("abcdef012345", [], 0)
        self.assertEqual(module._DUR.read_bytes(), b"{}")
        self.assertEqual(len(module.STATS_FILE.read_text().splitlines()), 1)

    def test_emitted_missing_duration_file_saves_and_records_stats(self):
        module = self._module(_emitted)
        module.record_stats("abcdef012345", [], 0)
        self.assertEqual(module._DUR.read_bytes(), b"{}")
        self.assertEqual(len(module.STATS_FILE.read_text().splitlines()), 1)

    def test_both_cap_plus_one_returns_empty_before_decode(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                module._DUR.write_bytes(self._exact_object() + b" ")
                with mock.patch.object(module.codecs, "decode", side_effect=AssertionError("decoded")):
                    self.assertEqual(module._read_durations_state(), ({}, "oversize"))

    def test_both_read_budget_literal(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                module._DUR.write_text("{}")
                with mock.patch.object(module.os, "read", wraps=module.os.read) as reader:
                    self.assertEqual(module._load_durations(), {})
                self.assertEqual(reader.call_args.args[1], 65537)

    def test_both_missing_file_returns_empty_and_state(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                self.assertEqual(module._read_durations_state(), ({}, "missing"))
                self.assertEqual(module._load_durations(), {})

    def test_both_missing_state_creates_cache(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                module.record_stats("abcdef012345", [], 0)
                self.assertTrue(module._DUR.exists())
                self.assertEqual(len(module.STATS_FILE.read_text().splitlines()), 1)

    def test_both_invalid_json_returns_empty(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                module._DUR.write_text("{")
                self.assertEqual(module._load_durations(), {})

    def test_both_deep_json_returns_empty(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                module._DUR.write_bytes(b"{" + b'"x":' * 2000 + b"0" + b"}" * 2000)
                self.assertEqual(module._load_durations(), {})
                self.assertEqual(module._parse_durations(b"[" * 100000 + b"0" + b"]" * 100000), {})

    def test_both_non_object_roots_return_empty(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                for raw in (b"[1]", b"null"):
                    module._DUR.write_bytes(raw)
                    self.assertEqual(module._load_durations(), {})

    def test_both_invalid_utf8_and_utf16_refused(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                module._DUR.write_bytes(b'{"x":"\xff"}')
                self.assertEqual(module._load_durations(), {})
                module._DUR.write_bytes('{"x":1}'.encode("utf-16"))
                self.assertEqual(module._load_durations(), {})

    def test_both_symlink_refused(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                target = module.CACHE_DIR / "target"
                target.write_text("{}")
                module._DUR.symlink_to(target)
                self.assertEqual(module._load_durations(), {})
                self._assert_refusal_message(
                    module,
                    "durations.json symlink refused",
                    module._read_durations_bytes,
                )

    def test_both_directory_fifo_refused(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                module._DUR.mkdir()
                self.assertEqual(module._read_durations_state(), ({}, "unsafe"))
                module._DUR.rmdir()
                os.mkfifo(module._DUR)
                self.assertEqual(module._read_durations_state(), ({}, "unsafe"))

    def test_both_eloop_and_oserrors_refused(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                with mock.patch.object(module.os, "open", side_effect=OSError(errno.ELOOP, "loop")):
                    self._assert_refusal_message(
                        module,
                        "durations.json symlink refused",
                        module._read_durations_bytes,
                    )
                with mock.patch.object(module.os, "open", side_effect=PermissionError()):
                    self.assertEqual(module._read_durations_state(), ({}, "unsafe"))

    def test_both_non_eloop_open_error_has_exact_refusal_and_cause(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                error = PermissionError("permission denied")
                with mock.patch.object(module.os, "open", side_effect=error):
                    with self.assertRaises(module._DurationPathRefused) as raised:
                        module._read_durations_bytes()
                self.assertEqual(str(raised.exception), "durations.json could not be read safely")
                self.assertIs(raised.exception.__cause__, error)

    def test_both_read_oserror_has_exact_refusal_and_cause(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                module._DUR.write_text("{}")
                error = OSError("read failed")
                with mock.patch.object(module.os, "read", side_effect=error):
                    with self.assertRaises(module._DurationPathRefused) as raised:
                        module._read_durations_bytes()
                self.assertEqual(str(raised.exception), "durations.json could not be read safely")
                self.assertIs(raised.exception.__cause__, error)

    def test_both_regular_file_refusal_message_for_directory_and_fifo(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                module._DUR.mkdir()
                self._assert_refusal_message(
                    module,
                    "durations.json is not a regular file",
                    module._read_durations_bytes,
                )
                module._DUR.rmdir()
                os.mkfifo(module._DUR)
                self._assert_refusal_message(
                    module,
                    "durations.json is not a regular file",
                    module._read_durations_bytes,
                )

    def test_both_valid_duration_file_has_ok_state(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                module._DUR.write_text('{"a":1}')
                self.assertEqual(module._read_durations_state(), ({"a": 1}, "ok"))

    def test_both_open_flags_include_all_required_flags(self):
        required = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                module._DUR.write_text("{}")
                with mock.patch.object(module.os, "open", wraps=module.os.open) as opener:
                    module._read_durations_bytes()
                self.assertEqual(opener.call_args.args[1] & required, required)

    def test_both_reader_closes_opened_descriptor_once(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                module._DUR.write_text("{}")
                opened = []
                original_open = module.os.open

                def record_open(path, flags):
                    descriptor = original_open(path, flags)
                    opened.append(descriptor)
                    return descriptor

                with mock.patch.object(module.os, "open", side_effect=record_open):
                    with mock.patch.object(module.os, "close", wraps=module.os.close) as closer:
                        module._read_durations_bytes()
                self.assertEqual(closer.call_count, 1)
                self.assertEqual(closer.call_args.args[0], opened[0])

    def test_both_read_oserror_refused(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                module._DUR.write_text("{}")
                with mock.patch.object(module.os, "read", side_effect=OSError("read")):
                    self.assertEqual(module._read_durations_state(), ({}, "unsafe"))

    def test_both_oversize_regular_recovers(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                module._DUR.write_bytes(self._exact_object() + b" ")
                module.record_stats("abcdef012345", [], 0)
                self.assertLessEqual(module._DUR.stat().st_size, 65536)
                self.assertEqual(len(module.STATS_FILE.read_text().splitlines()), 1)

    def test_both_record_stats_keeps_unsafe_symlink_and_appends_row(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                target = module.CACHE_DIR / "target.json"
                target.write_text('{"keep":true}')
                before = target.stat().st_ino, target.read_bytes()
                module._DUR.symlink_to(target)
                module.record_stats("abcdef012345", [], 0)
                self.assertTrue(module._DUR.is_symlink())
                self.assertEqual((target.stat().st_ino, target.read_bytes()), before)
                self.assertEqual(len(module.STATS_FILE.read_text().splitlines()), 1)

    def test_both_swap_after_read_does_not_follow_leaf(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                module._DUR.write_text("{}")
                target = module.CACHE_DIR / "target.json"
                target.write_text('{"keep":true}')
                before = target.stat().st_ino, target.read_bytes()
                original_close = module.os.close
                swapped = False

                def swap_then_close(fd):
                    nonlocal swapped
                    if not swapped:
                        module._DUR.unlink()
                        module._DUR.symlink_to(target)
                        swapped = True
                    original_close(fd)

                with mock.patch.object(module.os, "close", side_effect=swap_then_close):
                    module.record_stats("abcdef012345", [], 0)
                self.assertFalse(module._DUR.is_symlink())
                self.assertEqual((target.stat().st_ino, target.read_bytes()), before)
                self.assertEqual(len(module.STATS_FILE.read_text().splitlines()), 1)

    def test_both_save_is_at_most_cap_and_private(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                module._save_durations({str(i): "x" * 100 for i in range(500)})
                self.assertLessEqual(module._DUR.stat().st_size, 65536)
                self.assertEqual(module._DUR.stat().st_mode & 0o777, 0o600)

    def test_both_save_handles_failures_before_temp_file_exists(self):
        for label, factory in self.readers:
            for failure in ("mkdir", "mkstemp"):
                with self.subTest(label=label, failure=failure):
                    module = self._module(factory)
                    module.CACHE_DIR = module.CACHE_DIR / "nested" / "cache"
                    module._DUR = module.CACHE_DIR / "durations.json"
                    if failure == "mkdir":
                        with mock.patch.object(Path, "mkdir", side_effect=OSError("failed")):
                            self.assertEqual(module._save_durations({"saved": 1}), None)
                    else:
                        with mock.patch.object(module.tempfile, "mkstemp", side_effect=OSError("failed")):
                            self.assertEqual(module._save_durations({"saved": 1}), None)

    def test_both_save_creates_nested_cache_and_reuses_existing_cache(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                module.CACHE_DIR = Path(self.temp.name) / label / "nested" / "cache"
                module._DUR = module.CACHE_DIR / "durations.json"
                self.assertEqual(module._save_durations({"first": 1}), None)
                self.assertEqual(module._DUR.read_bytes(), b'{"first": 1}')
                self.assertEqual(module._save_durations({"second": 2}), None)
                self.assertEqual(module._DUR.read_bytes(), b'{"second": 2}')

    def test_both_save_mkstemp_receives_exact_prefix_and_cache_dir(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                with mock.patch.object(module.tempfile, "mkstemp", wraps=module.tempfile.mkstemp) as mkstemp:
                    module._save_durations({"saved": 1})
                self.assertEqual(mkstemp.call_args.kwargs["prefix"], ".durations-")
                self.assertEqual(mkstemp.call_args.kwargs["dir"], module.CACHE_DIR)

    def test_both_save_exact_cap_minus_one_and_exact_cap(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                fixed = len(json.dumps({"a": ""}).encode("utf-8"))
                for size in (65535, 65536):
                    value = "x" * (size - fixed)
                    expected = json.dumps({"a": value}).encode("utf-8")
                    self.assertEqual(len(expected), size)
                    module._save_durations({"a": value})
                    self.assertEqual(module._DUR.read_bytes(), expected)

    def test_both_save_cap_plus_one_drops_oldest_entry_first(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                durations = {
                    "oldest": "a" * 34000,
                    "middle": "b" * 34000,
                    "newest": "c" * 34000,
                }
                expected = json.dumps({"newest": durations["newest"]}).encode("utf-8")
                self.assertGreater(len(json.dumps(durations).encode("utf-8")), 65536)
                module._save_durations(durations)
                self.assertEqual(module._DUR.read_bytes(), expected)
                self.assertEqual(list(json.loads(module._DUR.read_bytes())), ["newest"])

    def test_both_save_exact_cap_plus_one_drops_oldest_entry(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                fixed = len(json.dumps({"oldest": "", "newest": 1}).encode("utf-8"))
                durations = {
                    "oldest": "x" * (65537 - fixed),
                    "newest": 1,
                }
                self.assertEqual(len(json.dumps(durations).encode("utf-8")), 65537)
                module._save_durations(durations)
                self.assertEqual(module._DUR.read_bytes(), b'{"newest": 1}')

    def test_both_save_removes_oversized_entries(self):
        class BoundedTruthinessDict(dict):
            def __init__(self, values):
                super().__init__(values)
                self.checks = 0

            def __bool__(self):
                self.checks += 1
                return self.checks <= 2

        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                durations = BoundedTruthinessDict({
                    "oldest": "a" * 34000,
                    "middle": "b" * 34000,
                    "newest": "c" * 34000,
                })
                expected = json.dumps({"newest": "c" * 34000}).encode("utf-8")
                module._save_durations(durations)
                self.assertEqual(module._DUR.read_bytes(), expected)

    def test_both_save_single_oversized_entry_falls_back_to_empty_object(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                module._save_durations({"only": "x" * 65536})
                self.assertEqual(module._DUR.read_bytes(), b"{}")

    def test_both_save_fallback_is_empty_object(self):
        class FalseyDurations(dict):
            def __bool__(self):
                return False

        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                oversized = "x" * 65537
                with mock.patch.object(module._json, "dumps", return_value=oversized):
                    module._save_durations(FalseyDurations({"kept": 1}))
                self.assertEqual(module._DUR.read_bytes(), b"{}")

    def test_both_save_empty_object_content(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                module._save_durations({})
                self.assertEqual(module._DUR.read_bytes(), b"{}")

    def test_both_save_replace_failure_removes_temporary_file(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                with mock.patch.object(module.os, "replace", side_effect=OSError("replace failed")):
                    module._save_durations({"saved": 1})
                self.assertEqual(list(module.CACHE_DIR.glob(".durations-*")), [])
                self.assertFalse(module._DUR.exists())

    def test_both_save_ignores_cleanup_oserror_after_replace_failure(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                with mock.patch.object(module.os, "replace", side_effect=OSError("replace failed")):
                    with mock.patch.object(module.os, "unlink", side_effect=OSError("cleanup failed")) as unlink:
                        self.assertEqual(module._save_durations({"saved": 1}), None)
                unlink.assert_called_once()
                temp_path = Path(unlink.call_args.args[0])
                if temp_path.exists():
                    temp_path.unlink()

    def test_both_save_swallows_non_serializable_values_without_temp_files(self):
        for label, factory in self.readers:
            with self.subTest(label=label, failure="non_serializable"):
                module = self._module(factory)
                self.assertIsNone(module._save_durations({"x": object()}))
                self.assertEqual(list(module.CACHE_DIR.glob(".durations-*")), [])
            with self.subTest(label=label, failure="value_error"):
                module = self._module(factory)
                with mock.patch.object(module._json, "dumps", side_effect=ValueError("bad value")):
                    self.assertIsNone(module._save_durations({"x": 1}))
                self.assertEqual(list(module.CACHE_DIR.glob(".durations-*")), [])

    def test_both_state_reader_propagates_close_oserror(self):
        for label, factory in self.readers:
            with self.subTest(label=label):
                module = self._module(factory)
                module._DUR.write_text("{}")
                error = OSError("close failed")
                original_close = module.os.close

                def close_then_raise(fd):
                    original_close(fd)
                    raise error

                with mock.patch.object(module.os, "close", side_effect=close_then_raise):
                    with self.assertRaises(OSError) as raised:
                        module._read_durations_state()
                self.assertIs(raised.exception, error)


if __name__ == "__main__":
    unittest.main()
