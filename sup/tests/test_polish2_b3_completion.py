"""B3 completion regressions, using the existing offline evidence provider."""
from sup.tests.packet_receipt_fixture import write_receipt
import sys
import json
import hashlib
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from plan_completion import Completion
from sup.tests import test_enforce_0c as fixtures
from sup.tests import test_plan_enforcement as chooser
rec, slice_ = fixtures.rec, fixtures.slice_


class CompletionPolicy(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.Core()
        self.fixture.setUp()
        self.p = self.fixture.p

    def engine(self, slices, records=()):
        return Completion(dict(slices=slices, ext_sources={}), list(records), self.p)

    def test_g045_merge_and_history_recheck_dependencies_and_admission_owner(self):
        s = slice_('S', kind='PR')
        self.fixture.pr_fixture(s)
        self.assertTrue(self.engine([s]).merge_ready(1))
        for fields in [dict(depends_on=['MISSING']),
                       dict(owner_gate_item='MISSING', owner_gate_stage='admission'),
                       dict(owner_gate='approval', owner_gate_stage='admission', owner_gate_item='MISSING')]:
            with self.subTest(fields=fields):
                guarded = dict(s, **fields)
                self.assertFalse(self.engine([guarded]).merge_ready(1))
                self.assertFalse(self.engine([guarded]).done('S'))

    def test_g045_generated_slice_needs_its_reviewed_admission(self):
        s = slice_('S', kind='PR', generated_by='CENSUS')
        self.fixture.pr_fixture(s)
        self.assertFalse(self.engine([s]).merge_ready(1))

    def test_g049_reverted_numbered_pr_and_direct_ext_stay_unresolved(self):
        s = slice_('S', kind='PR')
        pr, _ = self.fixture.pr_fixture(s)
        self.assertTrue(self.engine([s]).dependency('merged:#1'))
        self.p.reverts.add(1)
        e = self.engine([s])
        self.assertFalse(e.done('S'))
        self.assertFalse(e.ext_done('S', pr=pr))
        self.assertFalse(e.dependency('merged:#1'))
        self.p.before_base = lambda _: True
        self.assertFalse(self.engine([s]).dependency('merged:#1'))

    def test_g138_dropped_edge_is_shared_by_check_owner_and_merge(self):
        edge = dict(dep='BP4', dropped_when='OWN-PAST-CONFIRM (23) answered yes (owner_evidence (a)); kept on no or while unanswered')
        owner = slice_('OWN-PAST-CONFIRM', kind='OWNER')
        self.p.owner.answers[owner['slice_id']] = dict(answer='(23): yes', **{'class': 'a'})
        rows = [rec(owner['slice_id'], kind='OWNER')]
        check = slice_('CHECK', depends_on=['BP4'], conditional_edges=[edge])
        rows.append(self.fixture.command(check))
        decision = slice_('DECISION', kind='OWNER', depends_on=['BP4'], conditional_edges=[edge])
        self.p.owner.answers['DECISION'] = dict(answer='نعم')
        rows.append(rec('DECISION', kind='OWNER'))
        task = slice_('S', kind='PR', depends_on=['BP4'], conditional_edges=[edge])
        self.fixture.pr_fixture(task)
        e = self.engine([owner, check, decision, task], rows)
        self.assertTrue(e.done('CHECK'))
        self.assertTrue(e.done('DECISION'))
        self.assertTrue(e.merge_ready(1))
        self.p.owner.answers[owner['slice_id']]['answer'] = '(23): no'
        self.assertFalse(self.engine([owner, check, task], rows).merge_ready(1))

    def test_g139_graphql_open_pr_is_hydrated_before_identity(self):
        s = slice_('S', kind='PR')
        pr, _ = self.fixture.pr_fixture(s)
        self.p.open_prs = [dict(number=1, title=pr['title'], headRefName='topic', headRefOid=pr['head']['sha'], files=[])]
        self.assertTrue(self.engine([s]).ready_for_owner('S'))
        pr['body'] = 'a different task'
        self.assertFalse(self.engine([s]).ready_for_owner('S'))

    def test_g138_typed_readiness_is_live_and_historical_owner_merge_uses_exact_execution(self):
        task = slice_('S', kind='PR')
        pr, _ = self.fixture.pr_fixture(task)
        pr['merged_at'] = None
        owner = slice_('OWN-MERGE-S', kind='OWNER', depends_on=['S'], dependency_kinds={'S': 'READY_FOR_OWNER_MERGE'})
        self.p.open_prs = [dict(number=1, title=pr['title'], headRefName='topic', headRefOid=pr['head']['sha'])]
        e = self.engine([owner, task])
        self.assertFalse(e.done('S'))
        self.assertTrue(e.dependency('S', owner['slice_id']))
        self.p.open_prs = []
        pr['merged_at'] = '2026-11-11'
        self.assertTrue(self.engine([owner, task], [rec(owner['slice_id'], kind='OWNER')]).done(owner['slice_id']))
        self.p.owner.exact_ok = False
        self.assertFalse(self.engine([owner, task], [rec(owner['slice_id'], kind='OWNER')]).done(owner['slice_id']))

    def test_g145_bad_command_fields_are_per_slice_unresolved(self):
        bad = slice_('BAD')
        good = slice_('GOOD')
        good_row = self.fixture.command(good)
        for fields in [dict(output=7), dict(output=[]), dict(output=None), dict(run_id=8),
                       dict(command=['check BAD']), dict(exit_code=False), dict(output_sha256=[]),
                       dict(output_sha256='0'*64)]:
            with self.subTest(fields=fields):
                a = dict(slice_id='BAD', outcome='PASS', command='check BAD', run_id='run', exit_code=0,
                         output='output', output_sha256='0'*64)
                a.update(fields)
                bad_row = rec('BAD', **self.p.save('bad', a))
                e = self.engine([bad, good], [bad_row, good_row])
                self.assertFalse(e.done('BAD'))
                self.assertIn('BAD', e.problems)
                self.assertTrue(e.done('GOOD'))

    def test_g145_real_chooser_admits_independent_slice_and_records_bad_evidence(self):
        helper = chooser.Base()
        helper.setUp()
        self.addCleanup(helper.tearDown)
        bad = slice_('BAD', order=1, status='TODO')
        good = chooser.sl('GOOD', 2)
        packet = helper.packet(good)
        packet.write_text(packet.read_text().replace(', '.join(good['expected_files']), json.dumps(good['expected_files'])))
        write_receipt(helper.state,packet,helper.phash(packet))
        row = rec('BAD', **self.p.save('bad', dict(slice_id='BAD', outcome='PASS', command='check BAD', run_id='run', exit_code=0, output=7)))
        plan = dict(slices=[bad, good], execution_policy=dict(completion_records='v53'))
        env = helper.env()
        env.completion = Completion(plan, [row], self.p)
        out = chooser.PN.evaluate(plan, [], env)
        self.assertEqual(out['result'], 'ADMIT')
        self.assertEqual(out['slice']['slice_id'], 'GOOD')
        chooser.PN.publish_action(helper.state, plan, out)
        action = json.loads((helper.state/'plan-next-action.json').read_text())
        raw=(helper.state/action['result_path']).read_bytes()
        self.assertEqual(len(raw),action['result_bytes'])
        self.assertEqual(hashlib.sha256(raw).hexdigest(),action['result_sha256'])
        self.assertIn('BAD', json.loads(raw)['completion_problems'])


if __name__ == '__main__':
    unittest.main()
