#!/usr/bin/env python3
"""Tests for DAILY-POLISH P1 sup/lessons-digest.py. Run: python3 -m unittest sup/tests/test_lessons_digest.py"""
import importlib.util, os, tempfile, unittest

SUP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
_s = importlib.util.spec_from_file_location("ld", os.path.join(SUP, "lessons-digest.py")); ld = importlib.util.module_from_spec(_s); _s.loader.exec_module(ld)


class Digest(unittest.TestCase):
    def test_one_line_per_lesson_truncated_to_220(self):
        txt = "\nSTANDING LESSONS (Baloot):\n1. A substantive lesson with enough text to document the rule.\n\n2. " + "x" * 300 + "\n3. A detailed lesson head that describes the required action\n   continued line\n    1. inner list item\n"
        lines = ld.digest(txt).splitlines()
        self.assertEqual(lines[0], "STANDING LESSONS (Baloot):")
        self.assertEqual(lines[1], "1. A substantive lesson with enough text to document the rule.")
        self.assertEqual(lines[2], "2. " + "x" * 220)
        self.assertEqual(lines[3], "3. A detailed lesson head that describes the required action continued line 1. inner list item")
        self.assertEqual(len(lines), 4)

    def test_live_file_has_every_lesson_and_is_small(self):
        src = os.path.join(SUP, "..", "rules", "standing-lessons.md")
        full = open(src, encoding="utf-8").read()
        d = ld.digest(full)
        import re
        nums = [int(m) for m in re.findall(r"(?m)^(\d+)\. ", d)]
        self.assertEqual(nums, sorted(nums)); self.assertGreater(len(nums), 250)
        self.assertTrue(all(len(l) <= 220 + 6 for l in d.splitlines()[1:]))
        self.assertLess(len(d.encode()), len(full.encode()) * 0.6)

    def test_rewrites_only_on_change(self):
        with tempfile.TemporaryDirectory() as t:
            src, dst = os.path.join(t, "l.md"), os.path.join(t, "d.md")
            open(src, "w").write("1. The first lesson documents a complete substantive behavior.\n")
            ld.main(src, dst); os.utime(dst, (1000, 1000))
            ld.main(src, dst); self.assertEqual(os.path.getmtime(dst), 1000)
            open(src, "a").write("2. The second lesson documents a complete substantive behavior.\n"); ld.main(src, dst)
            self.assertIn("2. The second lesson", open(dst).read())


if __name__ == "__main__":
    unittest.main()
