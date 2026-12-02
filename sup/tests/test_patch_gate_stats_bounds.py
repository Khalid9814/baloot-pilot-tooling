import ast
import errno
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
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
    module = _companion()
    namespace = module.__dict__
    for name in ("codecs", "errno", "stat", "tempfile"):
        namespace.pop(name)
    emitted_source = eval(compile(ast.Expression(payload), "emitted-patch", "eval"), namespace)
    exec(compile(emitted_source, "emitted-patch", "exec"), namespace)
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


if __name__ == "__main__":
    unittest.main()
