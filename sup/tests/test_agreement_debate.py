"""Focused, offline checks of explicit model adoption and binding comparisons."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agreement_debate as debate
import isolate
from packet_fields import POSITION_KEYS, section


class ConvergenceTests(unittest.TestCase):
    scope = dict(expected_files=['docs/x.md', 'docs/y.md'])

    def body(self, **changes):
        fields = dict.fromkeys(POSITION_KEYS, 'fixture')
        fields.update(EXPECTED_FILES=json.dumps(self.scope['expected_files']), UNRESOLVED_QUESTIONS='none')
        fields.update(changes)
        return ''.join(key+': '+value+'\n' for key, value in fields.items())

    def context(self, **changes):
        return dict(positions=dict(Codex=self.body(), Claude=self.body(**changes)))

    def test_adoption_copies_exact_peer_text_and_comparator_uses_it(self):
        context = self.context(PR_TITLE='docs: peer title', APPROACH='A peer proposal\nwith two lines')
        revised = self.body(PR_TITLE='docs: peer title', APPROACH='A peer proposal\nwith two lines')
        meta = dict(field_decisions={key: dict(action='ADOPT', **{'from': 'Claude'})
                                    for key in ('PR_TITLE', 'APPROACH')})
        debate.check_revision(meta, revised, context, 'Codex')
        self.assertEqual(debate.differences(dict(Codex=revised, Claude=context['positions']['Claude']), self.scope), [])

    def test_marker_cannot_supply_or_paraphrase_peer_text(self):
        context = self.context(PR_TITLE='docs: peer title')
        meta = dict(field_decisions=dict(PR_TITLE=dict(action='ADOPT', **{'from': 'Claude'})))
        for title in ('fixture', 'docs:  peer title', 'ADOPT Claude'):
            with self.subTest(title=title), self.assertRaisesRegex(ValueError, 'exact text'):
                debate.check_revision(meta, self.body(PR_TITLE=title), context, 'Codex')

    def test_silent_matching_text_still_requires_explicit_decision(self):
        context = self.context(PR_TITLE='docs: peer title')
        for meta in ({}, dict(field_decisions={})):
            with self.subTest(meta=meta), self.assertRaises(ValueError):
                debate.check_revision(meta, context['positions']['Claude'], context, 'Codex')

    def test_objection_retains_substantive_difference(self):
        context = self.context(APPROACH='delete runtime validation')
        meta = dict(field_decisions=dict(APPROACH=dict(action='OBJECTION', reason='Runtime validation is required for safety.')))
        debate.check_revision(meta, context['positions']['Codex'], context, 'Codex')
        self.assertEqual(debate.differences(context['positions'], self.scope), ['APPROACH'])
        for reason in ('', '   ', None):
            meta['field_decisions']['APPROACH']['reason'] = reason
            with self.subTest(reason=reason), self.assertRaises(ValueError):
                debate.check_revision(meta, context['positions']['Codex'], context, 'Codex')

    def test_binding_mismatches_cannot_be_waived_by_prose_adoption(self):
        for key in debate.BINDING_KEYS:
            value = '["docs/other.md"]' if key == 'EXPECTED_FILES' else 'different binding value'
            context = self.context(**{key: value})
            self.assertIn(key, debate.differences(context['positions'], self.scope))
            meta = dict(field_decisions={key: dict(action='ADOPT', **{'from': 'Claude'})})
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'binding fields'):
                debate.check_revision(meta, context['positions']['Codex'], context, 'Codex')

    def test_only_file_order_is_normalized_not_quoted_command_whitespace(self):
        bodies = dict(Codex=self.body(), Claude=self.body(EXPECTED_FILES='[ "docs/y.md", "docs/x.md" ]'))
        self.assertEqual(debate.differences(bodies, self.scope), [])
        bodies = dict(Codex=self.body(VERIFICATION="check 'two  spaces'"),
                      Claude=self.body(VERIFICATION="check 'two spaces'"))
        self.assertEqual(debate.differences(bodies, self.scope), ['VERIFICATION'])

    def test_proposal_preserves_converged_prose_and_rejects_wrong_scope(self):
        task = dict(slice_id='S1', title='Task', objective='Do task')
        body = self.body(APPROACH='adopted text\nwith two lines')
        final = debate.proposal(task, self.scope, body, 'a'*40, dict(primary_evidence=[]))
        self.assertEqual(section(final.splitlines(), 'APPROACH').strip(), 'adopted text\nwith two lines')
        self.assertIn('BASE_BRANCH: main\nWORK_BRANCH: codex/s1\n', final)
        with self.assertRaisesRegex(ValueError, 'binding pilot scope'):
            debate.proposal(task, self.scope, self.body(EXPECTED_FILES='["other.md"]'), 'a'*40, {})

    def test_saved_legacy_debates_keep_their_original_comparison_rules(self):
        bodies = dict(Codex=self.body(PR_TITLE='docs: two  spaces'),
                      Claude=self.body(PR_TITLE='docs: two spaces', EXPECTED_FILES='["other.md"]',
                                       UNRESOLVED_QUESTIONS='no'))
        self.assertEqual(debate.differences(bodies, self.scope, legacy=True), [])
        self.assertTrue(debate.resolved(bodies, self.scope, legacy=True))
        self.assertEqual(debate.differences(bodies, self.scope), ['EXPECTED_FILES', 'PR_TITLE', 'UNRESOLVED_QUESTIONS'])

    def test_revision_prompt_explains_protocol_and_round_one_stays_independent(self):
        config = dict(position_agent='Codex', instance_id='fresh', position=dict(inputs_sha256='a'*64))
        independent = isolate.position_instructions(config, 'run')
        self.assertIn('Never read other positions, candidates or GitHub packet text', independent)
        self.assertNotIn('field_decisions', independent)
        self.assertNotIn('revision.json', independent)
        config['position']['round'] = 2
        revised = isolate.position_instructions(config, 'run')
        for text in ('field_decisions', 'ADOPT', 'OBJECTION', 'EXACT', 'Silence is never adoption',
                     'Binding fields', 'round 5', 'Telegram'):
            self.assertIn(text, revised)


if __name__ == '__main__':
    unittest.main()
