"""Position formatting regressions; the prose fixture is an unchanged failed answer."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import agreement_producer as ap
import isolate
import packet_agreement as pa


class PositionContractTests(unittest.TestCase):
    def compliant(self):
        return '\n'.join(key+': '+(json.dumps(['docs/x.md']) if key == 'EXPECTED_FILES' else
                         'none' if key == 'UNRESOLVED_QUESTIONS' else 'fixture')
                         for key in pa.POSITION_KEYS)+'\n\nAdditional reasoning.\n'

    def test_actual_claude_prose_is_malformed(self):
        _, body = pa.document(SUP/'tests/fixtures/claude-position-prose.md')
        with self.assertRaisesRegex(ValueError, 'EXPECTED_FILES header missing or not an exact list'):
            pa.validate_position(body)

    def test_compliant_answer_passes_with_prose_after_headers(self):
        fields = pa.validate_position(self.compliant())
        self.assertEqual(fields['EXPECTED_FILES'], '["docs/x.md"]')
        self.assertEqual(fields['UNRESOLVED_QUESTIONS'], 'none')
        self.assertEqual(ap.exact_files(self.compliant()), {'docs/x.md'})

    def test_retained_claude_numbered_approach_is_accepted(self):
        _, body = pa.document(SUP/'tests/fixtures/claude-position-multiline.md')
        fields = pa.validate_position(body)
        self.assertIn('\n1. Section 0', fields['APPROACH'])
        self.assertIn('\n5. A closing note:', fields['APPROACH'])
        self.assertEqual(fields['APPROACH'], pa.section(body.splitlines(), 'APPROACH').strip())
        self.assertTrue(fields['RISKS'].startswith('(1)'))
        self.assertTrue(fields['UNRESOLVED_QUESTIONS'].startswith('(1)'))

    def test_prose_sections_use_next_header_and_final_blank_line(self):
        body = self.compliant().replace('APPROACH: fixture', 'APPROACH:\n1. First\n\n2. Second')
        body = body.replace('RISKS: fixture', 'RISKS: First risk\n- Second risk')
        body = body.replace('UNRESOLVED_QUESTIONS: none', 'UNRESOLVED_QUESTIONS:\n1. Question\n2. Question')
        fields = pa.validate_position(body)
        self.assertEqual(fields['APPROACH'], '1. First\n\n2. Second')
        self.assertEqual(fields['RISKS'], 'First risk\n- Second risk')
        self.assertEqual(fields['UNRESOLVED_QUESTIONS'], '1. Question\n2. Question')
        self.assertNotIn('Additional reasoning.', fields['UNRESOLVED_QUESTIONS'])
        self.assertEqual(pa.validate_position(body.split('\n\nAdditional')[0]), fields)
        self.assertEqual(pa.validate_position(body.replace('\n\nAdditional', '\n \t\nAdditional')), fields)
        continued = self.compliant().replace('\n\nAdditional', '\nAdditional')
        self.assertEqual(pa.validate_position(continued)['UNRESOLVED_QUESTIONS'],
                         'none\nAdditional reasoning.')

    def test_every_single_line_key_refuses_continuations(self):
        for key in pa.POSITION_KEYS[:-3]:
            body = self.compliant()
            line = next(line for line in body.splitlines() if line.startswith(key+':'))
            with self.subTest(key=key), self.assertRaises(ValueError):
                pa.validate_position(body.replace(line, line+'\ncontinuation'))

    def test_prose_key_presence_order_duplicates_and_nonempty_enforced(self):
        body = self.compliant()
        cases = [body.replace('RISKS: fixture\n', ''),
                 body.replace('APPROACH: fixture\nRISKS: fixture', 'RISKS: fixture\nAPPROACH: fixture')]
        for key in ('APPROACH', 'RISKS', 'UNRESOLVED_QUESTIONS'):
            line = next(line for line in body.splitlines() if line.startswith(key+':'))
            cases.extend((body.replace(line, key+':'), body+'\n'+line+'\n',
                          body.replace(line, line+'\n'+line)))
        for malformed in cases:
            with self.subTest(body=malformed), self.assertRaises(ValueError):
                pa.validate_position(malformed)

    def test_fenced_header_block_and_fences_inside_prose_are_refused(self):
        for fence in ('```', '~~~'):
            cases = [fence+'text\n'+self.compliant()+fence+'\n',
                     self.compliant().replace('APPROACH: fixture',
                                              'APPROACH: fixture\n'+fence+'\ncode\n'+fence)]
            for malformed in cases:
                with self.subTest(body=malformed), self.assertRaises(ValueError):
                    pa.validate_position(malformed)

    def test_optional_blank_lines_between_metadata_and_headers(self):
        import tempfile
        for separator in ('', '\n', ' \t\n\t\n'):
            with self.subTest(separator=separator), tempfile.TemporaryDirectory() as tmp:
                answer = Path(tmp)/'answer.md'
                answer.write_text('```json\n{}\n```\n'+separator+self.compliant())
                _, body = pa.document(answer)
                self.assertEqual(pa.validate_position(body)['EXPECTED_FILES'], '["docs/x.md"]')

    def test_heading_bullet_and_prose_before_block_still_refused(self):
        for prefix in ('# Position', '- Position', 'Here is my position:'):
            with self.subTest(prefix=prefix), self.assertRaisesRegex(ValueError, 'EXPECTED_FILES'):
                pa.validate_position(' \n'+prefix+'\n'+self.compliant())

    def test_blank_line_inside_block_still_refused(self):
        for blank in ('', ' \t'):
            with self.subTest(blank=blank), self.assertRaisesRegex(ValueError, 'SAFETY_CHECK'):
                pa.validate_position(self.compliant().replace('SAFETY_CHECK:', blank+'\nSAFETY_CHECK:'))

    def test_json_bad_paths_refused_by_the_producer_parser(self):
        for paths in (['../escape.md'], ['/absolute.md'], ['docs/*.md'], ['docs/./x.md'],
                      ['docs/good.md', 'docs/bad path.md'], [7], []):
            with self.subTest(paths=paths):
                body = self.compliant().replace('["docs/x.md"]', json.dumps(paths))
                with self.assertRaisesRegex(ValueError, 'EXPECTED_FILES header missing or not an exact list'):
                    pa.validate_position(body)

    def test_no_missing_duplicate_reordered_or_multiline_single_line_headers(self):
        body = self.compliant()
        lines = body.splitlines()
        cases = [body.replace('SAFETY_CHECK: fixture\n', ''),
                 body.replace('SAFETY_CHECK: fixture', 'SAFETY_CHECK: '),
                 body.replace('SAFETY_CHECK: fixture', 'SAFETY_CHECK:fixture'),
                 '\n'.join([lines[1], lines[0], *lines[2:]]),
                 body+'\nEXPECTED_FILES: ["docs/x.md"]\n',
                 body.replace('EXPECTED_FILES: ["docs/x.md"]\n', ''),
                 body.replace('["docs/x.md"]', 'docs/x.md'),
                 body.replace('["docs/x.md"]', '[\n"docs/x.md"\n]'),
                 '# Preamble\n'+body]
        for malformed in cases:
            with self.subTest(body=malformed), self.assertRaises(ValueError):
                pa.validate_position(malformed)

    def test_both_agents_receive_identical_contract_text(self):
        config = dict(position={'inputs_sha256':'a'*64}, instance_id='instance')
        prompts = [isolate.position_instructions(dict(config, position_agent=agent), 'run')
                   for agent in ('Codex', 'Claude')]
        contract = pa.position_contract()
        for prompt in prompts:
            self.assertEqual(prompt.count(contract), 1)
        self.assertEqual(prompts[0].split(contract)[1], prompts[1].split(contract)[1])
        self.assertNotIn('For Codex', prompts[0])
        self.assertNotIn('For Codex', prompts[1])
        for rule in ('single-line', 'APPROACH, RISKS and UNRESOLVED_QUESTIONS',
                     'first blank or whitespace-only line', 'duplicates', 'section()'):
            self.assertIn(rule, contract)

    def test_owner_fields_are_pilot_supplied_in_the_shared_contract(self):
        for key in ('ISSUE_NUMBER', 'TASK_CODE', 'TASK_TITLE', 'OBJECTIVE', 'BASE_BRANCH', 'WORK_BRANCH'):
            self.assertNotIn(key, pa.POSITION_KEYS)
            self.assertIn(key, pa.position_contract())
        self.assertIn('pilot supplies', pa.position_contract())
        self.assertIn('ignored', pa.position_contract())

    def test_template_is_derived_from_parser_keys(self):
        keys = tuple(line.partition(':')[0] for line in pa.position_template().splitlines())
        self.assertEqual(keys, pa.POSITION_KEYS)
        self.assertEqual(tuple(key for key in pa.COMPLETE if key not in
                               ('ISSUE_NUMBER', 'TASK_CODE', 'TASK_TITLE', 'OBJECTIVE', 'BASE_BRANCH', 'WORK_BRANCH')),
                         pa.POSITION_KEYS[:-3])
        with patch.object(ap.chooser(), 'parse_expected', wraps=ap.chooser().parse_expected) as parser:
            # The function shared by the chooser is also used for position validation.
            # Patch its defining module to observe that call through both exports.
            module = sys.modules[parser._mock_wraps.__module__]
            with patch.object(module, 'parse_expected', parser):
                pa.validate_position(self.compliant())
            parser.assert_called_once()
        module = sys.modules[pa.position_template.__module__]
        with patch.object(module, 'POSITION_KEYS', (*pa.POSITION_KEYS, 'FUTURE_REQUIRED_KEY')):
            self.assertTrue(pa.position_template().endswith('FUTURE_REQUIRED_KEY: <value>\n'))
            with self.assertRaisesRegex(ValueError, 'FUTURE_REQUIRED_KEY'):
                pa.validate_position(self.compliant())
        self.assertIs(ap.chooser().parse_expected, module.parse_expected)
