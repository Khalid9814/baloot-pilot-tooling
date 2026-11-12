"""Lesson 356: the position instructions name the exact author value for both agents."""
import re
import unittest
from pathlib import Path

SRC = (Path(__file__).resolve().parents[1] / 'isolate.py').read_text()


class AuthorInstruction(unittest.TestCase):
    def test_author_value_is_given_verbatim(self):
        self.assertIn("author:'+config['position_agent']+' (exactly this spelling)", SRC)

    def test_no_identity_field_is_left_to_the_model(self):
        block = SRC[SRC.index("instructions = ('You are a FRESH"):SRC.index("Use header KEY: value lines")]
        for field in ('author', 'inputs_sha256', 'run_id', 'instance_id'):
            self.assertRegex(block, field + r":'\s*\+")


if __name__ == '__main__':
    unittest.main()
