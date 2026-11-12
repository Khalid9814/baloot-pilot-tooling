"""Historical EXT prerequisites use the same main/base boundary as merged:#N."""
import copy
import unittest
from unittest.mock import Mock

from sup.tests import test_enforce_0c as fixtures
from plan_completion import Completion


class HistoricalExtDependency(unittest.TestCase):
    def setUp(self):
        self.p = fixtures.Provider()
        self.code = 'HISTORICAL'
        self.pr = dict(number=1700, title='fix (HISTORICAL)', body='',
                       head=dict(ref='topic', sha='a'*40), merged_at='2026-11-10',
                       merge_commit_sha='b'*40)
        self.p.prs[1700] = self.pr
        self.p.merged = [self.pr]
        self.p.before_base = lambda _: True
        self.plan = dict(slices=[], ext_sources={})

    def engine(self): return Completion(self.plan, [], self.p)

    def test_unique_prebase_identity_needs_no_registry_or_completion_chain(self):
        e = self.engine()
        e.ext_done = Mock(side_effect=AssertionError('historical tasks have no evidence'))
        self.assertTrue(e.dependency('EXT:' + self.code))
        self.assertTrue(e.dependency('merged:#1700'))
        e.ext_done.assert_not_called()

    def test_external_title_branch_and_marker_rules_and_preplan_slice(self):
        for field in ('title', 'branch', 'marker', 'preplan'):
            with self.subTest(field=field):
                self.pr['title'] = 'other'; self.pr['head']['ref'] = 'topic'
                self.pr.pop('task_marker', None); self.plan['slices'] = []
                if field in ('title', 'preplan'): self.pr['title'] = 'fix (HISTORICAL)'
                if field == 'branch': self.pr['head']['ref'] = 'codex/impl-historical'
                if field == 'marker': self.pr['task_marker'] = self.code
                if field == 'preplan':
                    self.plan['slices'] = [fixtures.slice_(self.code, kind='PR', packet_state='PRE_PLAN_OPEN')]
                self.assertTrue(self.engine().dependency('EXT:' + self.code))
        self.plan['slices'][0]['packet_state'] = 'TO_WRITE'
        self.assertFalse(self.engine().dependency('EXT:' + self.code))

    def test_ambiguous_reverted_offmain_unmerged_and_postbase_refuse(self):
        original = copy.deepcopy(self.pr)
        for case in ('two PRs', 'one reverted among two', 'reverted', 'off main', 'unmerged', 'post base', 'wrong identity', 'branch suffix'):
            with self.subTest(case=case):
                self.pr.clear(); self.pr.update(copy.deepcopy(original))
                self.p.merged = [self.pr]; self.p.reverts = set()
                self.p.on_main = lambda _: case != 'off main'
                self.p.before_base = lambda _: case != 'post base'
                if case in ('two PRs', 'one reverted among two'):
                    other = dict(copy.deepcopy(self.pr), number=1701)
                    self.p.prs[1701] = other; self.p.merged.append(other)
                    if case == 'one reverted among two': self.p.reverts.add(1701)
                if case == 'reverted': self.p.reverts.add(1700)
                if case == 'unmerged': self.pr['merged_at'] = None
                if case in ('wrong identity', 'branch suffix'):
                    self.pr['title'] = 'other'
                    self.pr['head']['ref'] = 'impl-historical-extra' if case == 'branch suffix' else 'topic'
                self.assertFalse(self.engine().dependency('EXT:' + self.code))

    def test_postbase_keeps_full_evidence_path(self):
        helper = fixtures.Core(); helper.setUp(); helper.p = self.p
        self.plan['ext_sources'][self.code] = 'packet'
        helper.pr_fixture(dict(slice_id=self.code, objective=self.code, expected_files=['a.txt']))
        self.p.before_base = lambda _: False
        self.assertTrue(self.engine().dependency('EXT:' + self.code))
        self.p.green = False
        self.assertFalse(self.engine().dependency('EXT:' + self.code))


if __name__ == '__main__': unittest.main()
