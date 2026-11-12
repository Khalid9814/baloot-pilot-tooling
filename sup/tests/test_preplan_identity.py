"""Plan identity and completion share the PRE_PLAN_OPEN matching contract."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from plan_completion import Completion, resolve_identity
from merge_independent import identity
from sup.tests import test_enforce_0c as fixtures


class PrePlanIdentity(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.Core(); self.fixture.setUp()
        self.p = self.fixture.p
        self.sid = 'ROOTFIX6-B2B'
        self.s = fixtures.slice_(self.sid, kind='PR', packet_state='PRE_PLAN_OPEN')
        self.pr, record = self.fixture.pr_fixture(self.s, pre_plan=True, task_marker=None)
        record['objective'] = self.sid
        record['independent_review']['objective'] = self.sid
        self.fixture.publish(self.pr, record)
        self.pr['body'] = self.pr['body'].split('\n', 1)[1]
        self.plan = dict(slices=[self.s], ext_sources={})

    def engine(self):
        return Completion(self.plan, [], self.p)

    def test_preplan_title_only_resolves(self):
        self.assertEqual(resolve_identity(self.pr, self.plan, {}), self.sid)
        self.assertEqual(self.engine().identity_for(1), self.sid)
        self.assertEqual(identity(self.pr, self.p, self.plan), self.sid)

    def test_preplan_title_only_completes_with_evidence(self):
        self.assertTrue(self.engine().done(self.sid))
        self.assertTrue(self.engine().ext_done(self.sid, pr=self.pr))
        self.assertTrue(self.engine().dependency('merged:#1'))
        self.p.green = False
        self.assertFalse(self.engine().done(self.sid))

    def test_preplan_open_readiness_and_merge_share_identity(self):
        self.pr['merged_at'] = None
        self.p.open_prs = [dict(number=1)]
        self.assertTrue(self.engine().ready_for_owner(self.sid))
        self.assertTrue(self.engine().merge_ready(1))

    def test_normal_slice_still_requires_title_and_body_tokens(self):
        self.s['packet_state'] = 'TO_WRITE'
        self.p.open_prs = [dict(number=1)]
        with self.assertRaises(ValueError): resolve_identity(self.pr, self.plan, {})
        self.assertFalse(self.engine().done(self.sid))
        self.assertFalse(self.engine().ext_done(self.sid, pr=self.pr))
        self.assertFalse(self.engine().ready_for_owner(self.sid))
        with self.assertRaises(ValueError): self.engine().merge_ready(1)
        self.pr['body'] = '(' + self.sid + ')\n' + self.pr['body']
        self.assertEqual(resolve_identity(self.pr, self.plan, {}), self.sid)
        self.assertTrue(self.engine().done(self.sid))
        self.assertTrue(self.engine().ext_done(self.sid, pr=self.pr))
        self.assertTrue(self.engine().ready_for_owner(self.sid))
        self.assertTrue(self.engine().merge_ready(1))
        self.pr['title'] = 'other'
        self.pr['head']['ref'] = 'codex/impl-rootfix6-b2b'
        self.pr['task_marker'] = self.sid
        with self.assertRaises(ValueError): resolve_identity(self.pr, self.plan, {})
        self.assertFalse(self.engine().done(self.sid))

    def test_two_matching_slices_still_raise(self):
        other = fixtures.slice_('OTHER', kind='PR', packet_state='PRE_PLAN_OPEN')
        self.plan['slices'].append(other)
        self.pr['title'] += ' (OTHER)'
        with self.assertRaisesRegex(ValueError, 'missing/ambiguous'):
            resolve_identity(self.pr, self.plan, {})
        with self.assertRaises(ValueError): self.engine().identity_for(1)
        with self.assertRaises(ValueError): identity(self.pr, self.p, self.plan)
        self.assertFalse(self.engine().done(self.sid))
        self.assertFalse(self.engine().ext_done(self.sid, pr=self.pr))
        self.p.open_prs = [dict(number=1)]
        self.assertFalse(self.engine().ready_for_owner(self.sid))

    def test_ext_sources_and_registered_queue_keep_external_matching(self):
        self.plan['slices'] = []
        for source in ('ext_sources', 'registered'):
            with self.subTest(source=source):
                self.plan['ext_sources'] = {self.sid: 'packet'} if source == 'ext_sources' else {}
                registered = {self.sid: self.s} if source == 'registered' else {}
                self.p.queue_tasks = lambda: registered
                self.pr['title'] = 'fix (' + self.sid + ')'
                self.pr['head']['ref'] = 'topic'
                self.pr['task_marker'] = None
                self.assertEqual(resolve_identity(self.pr, self.plan, registered), self.sid)
                self.assertTrue(self.engine().done(self.sid))
                self.pr['title'] = 'other'
                self.pr['head']['ref'] = 'codex/impl-rootfix6-b2b'
                self.assertEqual(resolve_identity(self.pr, self.plan, registered), self.sid)
                self.pr['head']['ref'] += '-extra'
                with self.assertRaises(ValueError): resolve_identity(self.pr, self.plan, registered)
                self.pr['task_marker'] = self.sid
                self.assertEqual(resolve_identity(self.pr, self.plan, registered), self.sid)


if __name__ == '__main__': unittest.main()
