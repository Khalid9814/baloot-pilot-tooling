"""Exact owner plan-scope decisions, replayed through all scope gates offline."""
import json
import re
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import packet_agreement as pa
from plan_owner import Owner
from plan_completion import Completion
from sup.tests import test_agreement_producer as producer
from sup.tests import test_owner_ledger_chain as owner_chain
from sup.tests import test_enforce_0c as completion
from sup.tests import test_plan_enforcement as chooser


class PlanScope(unittest.TestCase):
    def setUp(self):
        self.f = producer.ProducerTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.s = self.f.slice
        self.s['expected_files'] = ['docs/original.md']
        self.paths = ['docs/original.md', 'docs/x.md']
        seed = owner_chain.OwnerChain(); seed.setUp()
        self.seed = seed.ledger
        self.plan = dict(seed.plan, slices=[self.s])
        self.before = json.dumps(self.plan, sort_keys=True)
        self.ledger = self.seed
        self.checkpoint = self.f.state/'owner-checkpoint.json'
        self.owner = Owner(self.plan, lambda: self.ledger, lambda: self.chain,
                           expected_head=lambda: owner_chain.CHAIN.checkpoint_head(self.checkpoint))
        self.f.p.owner = self.owner
        self.set_records([])
        self.positions_scope(self.paths)

    def positions_scope(self, paths):
        for agent in ('Codex', 'Claude'):
            path = self.f.fixture.d/(agent.lower()+'-position.md')
            meta, body = pa.document(path)
            body = re.sub(r'(?m)^EXPECTED_FILES:.*$', 'EXPECTED_FILES: '+json.dumps(paths), body)
            producer.doc(path, meta, body); self.f.fixture.reseal(agent)

    def question(self, paths=None, sid='S1'):
        return 'Approve plan scope for '+sid+' EXPECTED_FILES: '+json.dumps(self.paths if paths is None else paths)+'?'

    def block(self, question=None, answer='نعم', subject='PLAN-SCOPE S1', second=0):
        return ('- 2026-11-12T09:00:0'+str(second)+'Z OWNER chat '+subject+' Question: «'+
                (question or self.question())+'» Answer verbatim: «'+answer+'»\n')

    def set_records(self, records):
        self.ledger = self.seed+''.join(records)
        rows = owner_chain.CHAIN.inventory(self.ledger, self.plan)
        self.chain = owner_chain.CHAIN.encode(rows)
        self.checkpoint.unlink(missing_ok=True)
        owner_chain.CHAIN.record_checkpoint(self.checkpoint,rows[-1][3],'chat:offline-plan-scope-fixture')

    def scope(self):
        from plan_scope import effective_expected_files
        return effective_expected_files(self.s, self.owner)

    def test_positive_producer_accepts_matching_independent_positions_and_reports_receipt(self):
        self.set_records([self.block()])
        out = self.f.produce()
        self.assertEqual(out['status'], 'agreed', out)
        self.assertEqual(out['plan_scope']['expected_files'], self.paths)
        self.assertEqual(out['plan_scope']['evidence_url'], 'ledger:2026-11-12T09:00:00Z#L2312')
        meta, _ = pa.document(self.f.agreements/'S1/agreement.md')
        self.assertEqual(meta['plan_scope'], out['plan_scope'])
        self.assertEqual(json.dumps(self.plan, sort_keys=True), self.before)

    def test_missing_approval_keeps_pilot_supplied_plan_scope(self):
        self.assertEqual(self.scope()['expected_files'], self.s['expected_files'])
        self.assertIsNone(self.scope()['evidence_url'])
        self.positions_scope(self.s['expected_files'])
        out = self.f.produce()
        self.assertEqual(out['status'], 'agreed', out)
        self.assertEqual(producer.ap.exact_files((self.f.agreements/'S1/packet.md').read_text()), set(self.s['expected_files']))
        self.assertEqual(self.s['expected_files'], ['docs/original.md'])

    def test_other_slices_approval_cannot_override_pilot_scope(self):
        self.set_records([self.block(self.question(sid='OTHER'), subject='PLAN-SCOPE OTHER')])
        self.assertEqual(self.scope()['expected_files'], self.s['expected_files'])
        self.assertIsNone(self.scope()['evidence_url'])
        self.positions_scope(self.s['expected_files'])
        out = self.f.produce()
        self.assertEqual(out['status'], 'agreed', out)
        self.assertEqual(producer.ap.exact_files((self.f.agreements/'S1/packet.md').read_text()), set(self.s['expected_files']))

    def test_agreeing_positions_cannot_expand_scope_without_owner_approval(self):
        # 4428afe binds positions as well as the final packet to pilot scope.
        out = self.f.produce()
        self.assertEqual(out['status'], 'failed', out)
        self.assertIn('EXPECTED_FILES differs from binding pilot scope', out['reason'])
        self.assertFalse(self.f.posted)

    def test_invalid_decisions_keep_plan_and_refuse_producer(self):
        cases = {
            'wrong bytes': self.block(self.question().replace(', ', ',')),
            'negative': self.block(answer='no'),
            'unsorted': self.block(self.question(list(reversed(self.paths)))),
            'duplicate': self.block(self.question([self.paths[0]]*2)),
            'empty': self.block(self.question([])),
            'malformed JSON': self.block('Approve plan scope for S1 EXPECTED_FILES: broken?'),
            'malformed pair': self.block().replace('Answer verbatim:', 'Answer:'),
        }
        for path in ('../x.md', '/x.md', './x.md', 'docs//x.md', 'docs/../x.md', 'docs/*.md', 'docs/[x].md', 'docs/x?.md', 'docs\\x.md'):
            cases[path] = self.block(self.question([path]))
        for name, block in cases.items():
            with self.subTest(name=name):
                self.set_records([block])
                scope = self.scope()
                self.assertEqual(scope['expected_files'], self.s['expected_files'])
                self.assertIsNone(scope['evidence_url'])
                self.assertTrue(scope['error'])
                out = self.f.produce(retry=True)
                self.assertNotEqual(out['status'], 'agreed', out)
                self.assertFalse(self.f.reviewed)

    def test_later_plan_scope_subject_supersedes_even_if_malformed(self):
        self.set_records([self.block(), self.block('S1 scope withdrawn?', 'no', second=1)])
        self.assertEqual(self.scope()['expected_files'], self.s['expected_files'])
        self.assertIn('error', self.scope())
        self.assertNotEqual(self.f.produce()['status'], 'agreed')
        with self.assertRaisesRegex(ValueError, 'superseded'):
            self.owner.approved('S1', dict(kind='PLAN-SCOPE', expected_files=self.paths,
                                         evidence_url='ledger:2026-11-12T09:00:00Z#L2312'))

    def test_later_valid_approval_replaces_complete_set_and_unrelated_action_does_not(self):
        latest = ['docs/replacement.md']
        self.set_records([self.block(), self.block(self.question(latest), second=1),
                          self.block('Approve S1?', subject='S1', second=2)])
        self.assertEqual(self.scope()['expected_files'], latest)
        self.assertEqual(self.scope()['evidence_url'], 'ledger:2026-11-12T09:00:01Z#L2313')

    def test_unverified_ledger_never_grants_scope(self):
        self.set_records([self.block()]); self.chain = self.chain.replace('PLAN-SCOPE', 'TAMPERED')
        self.assertEqual(self.scope()['expected_files'], self.s['expected_files'])
        self.assertTrue(self.scope()['error'])
        self.assertNotEqual(self.f.produce()['status'], 'agreed')

    def test_canonical_bytes_required_even_if_plan_has_adopted_question(self):
        wrong = self.question().replace(', ', ',')
        self.s['question_en'] = wrong
        self.set_records([self.block(wrong)])
        self.assertEqual(self.scope()['expected_files'], self.s['expected_files'])
        self.assertTrue(self.scope()['error'])

    def test_dotted_sibling_slice_does_not_supersede(self):
        self.set_records([self.block(), self.block(self.question(sid='S1.OTHER'), subject='PLAN-SCOPE S1.OTHER', second=1)])
        self.assertEqual(self.scope()['expected_files'], self.paths)

    def test_slice_id_in_another_scopes_filename_is_not_its_subject(self):
        self.set_records([self.block(), self.block(self.question(['docs/S1'], sid='OTHER'), subject='PLAN-SCOPE OTHER', second=1)])
        self.assertEqual(self.scope()['expected_files'], self.paths)

    def test_malformed_later_lowercase_plan_scope_subject_retires_approval(self):
        self.set_records([self.block(), self.block('Withdraw S1?', 'no', subject='plan-scope S1', second=1)])
        self.assertEqual(self.scope()['expected_files'], self.s['expected_files'])
        self.assertTrue(self.scope()['error'])

    def test_valid_approval_can_replace_a_plan_placeholder(self):
        self.s['expected_files'] = ['docs/<placeholder>.md']
        self.set_records([self.block()])
        self.assertEqual(self.scope()['expected_files'], self.paths)
        self.assertIsNone(self.scope()['error'])

    def test_pure_split_conserves_effective_parent_scope(self):
        from plan_evidence import Provider
        from plan_records import sha
        child = dict(self.s, slice_id='CHILD', expected_files=self.paths)
        children = [child]
        p = object.__new__(Provider); p.plan = self.plan; p.state = self.f.state; p.inputs = {}; p.owner = self.owner
        receipt = dict(kind='PURE_SPLIT', author={'role':'supervisor'}, parent='S1',
                       objective=self.s['objective'], children=children,
                       assents=[dict(agent=x, assent='AGREE') for x in ('Claude','Codex')])
        raw = json.dumps(receipt).encode(); p.read = lambda url: raw
        proposal = dict(parent='S1', objective=self.s['objective'], children=children,
                        supervisor_receipt=dict(url='https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-1', sha256=sha(raw)))
        (p.state/'plan-splits').mkdir()
        (p.state/'plan-splits/CHILD.json').write_text(json.dumps(proposal))
        self.set_records([self.block()])
        self.assertTrue(p.pure_split(child))
        self.set_records([])
        self.assertFalse(p.pure_split(child))

    def test_existing_agreement_is_rechecked_after_scope_withdrawal(self):
        self.set_records([self.block()])
        self.assertEqual(self.f.produce()['status'], 'agreed')
        self.set_records([self.block(), self.block(answer='no', second=1)])
        self.assertNotEqual(self.f.produce()['status'], 'agreed')

    def test_plan_next_admission_uses_same_scope_and_evidence(self):
        h = chooser.Base(); h.setUp(); self.addCleanup(h.tearDown)
        h.packet(self.s, ef=self.paths)
        env = h.env(); provider = completion.Provider(); provider.owner = self.owner
        plan = dict(self.plan, execution_policy=dict(self.plan['execution_policy'], completion_records='v53'))
        env.completion = Completion(plan, [], provider)
        self.set_records([self.block()])
        out = chooser.PN.evaluate(plan, [], env)
        self.assertEqual(out['result'], 'ADMIT', out)
        self.assertEqual(out['slice']['expected_files'], self.paths)
        self.assertEqual(out['slice']['plan_scope']['evidence_url'], self.scope()['evidence_url'])
        self.set_records([])
        out = chooser.PN.evaluate(plan, [], env)
        self.assertEqual(out['result'], 'PACKET_REQUEST', out)
        self.assertIn('EXPECTED_FILES', out['packet_requests'][0]['why'])

    def test_completion_and_merge_readiness_use_same_scope_and_evidence(self):
        h = completion.Core(); h.setUp()
        h.pr_fixture(self.s); h.p.owner = self.owner; h.p.paths = self.paths
        self.set_records([self.block()])
        e = Completion(self.plan, [], h.p)
        self.assertTrue(e.done('S1'), e.problems)
        self.assertTrue(e.merge_ready(1), e.problems)
        self.assertEqual(e.scope_receipts['S1']['evidence_url'], self.scope()['evidence_url'])
        self.set_records([])
        e = Completion(self.plan, [], h.p)
        self.assertFalse(e.done('S1'))
        self.assertFalse(e.merge_ready(1))
        self.assertIn('expected_files', e.problems['S1'])


if __name__ == '__main__':
    unittest.main()
