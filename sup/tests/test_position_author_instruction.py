"""Lesson 356: the position instructions name the exact author value for both agents."""
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from isolate import position_instructions


class AuthorInstruction(unittest.TestCase):
    def test_author_value_is_given_verbatim(self):
        for agent in ('Codex', 'Claude'):
            prompt = position_instructions(dict(position_agent=agent, position={'inputs_sha256':'hash'},
                                                instance_id='instance'), 'run')
            self.assertIn('author:'+agent+' (exactly this spelling)', prompt)

    def test_no_identity_field_is_left_to_the_model(self):
        prompt = position_instructions(dict(position_agent='Claude', position={'inputs_sha256':'hash'},
                                            instance_id='instance'), 'run')
        for field, value in dict(author='Claude', inputs_sha256='hash', run_id='run', instance_id='instance').items():
            self.assertIn(field+':'+value, prompt)


if __name__ == '__main__':
    unittest.main()
