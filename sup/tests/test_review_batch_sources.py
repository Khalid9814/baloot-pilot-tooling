"""Offline coverage of review-batch's source retention and excerpt function."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "review-batch.sh"
HEAD = "a" * 40


class ReviewSources(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)

    def run_source(self, source, cap, data):
        return subprocess.run(
            ["bash", "-c", 'source "$1"; rb_source 93 "$2" "$3" "$4"',
             "test", str(SCRIPT), HEAD, source, str(cap)],
            input=data, capture_output=True, env={**os.environ, "S": str(self.state)},
        )

    def retained(self, source, data):
        digest = hashlib.sha256(data).hexdigest()
        return self.state / f"review-source-93-{HEAD}-{source}-{digest}"

    def check_excerpt(self, source, cap, data, shown):
        result = self.run_source(source, cap, data)
        self.assertEqual(result.returncode, 0, result.stderr)
        path = self.retained(source, data)
        self.assertEqual(path.read_bytes(), data)
        marker = (f"[truncated: shown {len(shown)} of {len(data)} bytes; "
                  f"full source sha256={hashlib.sha256(data).hexdigest()} at {path}]\n").encode()
        self.assertEqual(result.stdout, shown + (b"" if shown.endswith(b"\n") else b"\n") + marker)
        self.assertEqual(result.stdout.count(b"[truncated:"), 1)
        result.stdout.decode("utf-8")

    def test_above_each_cap(self):
        for source, cap in (("pre", 12000), ("luna", 6000), ("bot", 12000)):
            with self.subTest(source=source):
                data = b"finding\n" * (cap // 8 + 2)
                self.check_excerpt(source, cap, data, data[:cap])

    def test_fitting_sources_are_byte_identical(self):
        for source, cap in (("pre", 12000), ("luna", 6000), ("bot", 12000)):
            for data in (b"", "finding سلام\n\n".encode(), b"x" * cap):
                with self.subTest(source=source, size=len(data)):
                    result = self.run_source(source, cap, data)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, data)
                    self.assertEqual(self.retained(source, data).read_bytes(), data)

    def test_utf8_boundary(self):
        for source, cap in (("pre", 12000), ("luna", 6000), ("bot", 12000)):
            data = b"a" * (cap - 1) + "€tail\n".encode()
            self.check_excerpt(source, cap, data, b"a" * (cap - 1))

    def test_existing_source_is_never_overwritten(self):
        data = b"full finding"
        path = self.retained("pre", data)
        path.write_bytes(b"different")
        result = self.run_source("pre", 4, data)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, b"")
        self.assertEqual(path.read_bytes(), b"different")

    def test_same_source_can_be_reused(self):
        data = b"finding"
        self.assertEqual(self.run_source("pre", 4, data).returncode, 0)
        path = self.retained("pre", data)
        inode = path.stat().st_ino
        self.assertEqual(self.run_source("pre", 4, data).returncode, 0)
        self.assertEqual(path.stat().st_ino, inode)


if __name__ == "__main__":
    unittest.main()
