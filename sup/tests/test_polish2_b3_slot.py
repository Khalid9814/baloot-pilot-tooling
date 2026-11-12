"""Final-candidate regressions; all GitHub and Git observations are fixtures."""
import copy
import json
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import merge_slot as slot
from sup.tests.ci_fixture import install as ci_evidence

HEAD, BASE = 'a'*40, 'b'*40


def target():
    repo = dict(full_name=slot.REPO)
    return dict(number=7, state='open', title='fix (TASK)', labels=[], body='',
                base=dict(ref='main', sha=BASE, repo=repo), head=dict(ref='topic', sha=HEAD, repo=repo))


class FinalCandidate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        (self.state/'MERGE_APPROVED').touch()
        self.row = target()
        self.checks = ci_evidence(self.state, HEAD, context='Quality / quality')
        self.calls = []

    def transport(self, argv):
        self.calls.append(argv)
        if argv[0] == 'bash':
            return self.checks
        if '/rules/branches/main' in argv[-1]:
            return json.dumps(['quality'])
        if '/issues?state=open' in argv[-1]:
            return '[]'
        return json.dumps(self.row)

    def git(self, repo, *args):
        if args == ('rev-parse', 'HEAD'): return HEAD
        if args == ('rev-parse', 'origin/main'): return BASE
        if args == ('rev-parse', '--abbrev-ref', 'HEAD'): return 'topic'
        raise AssertionError(args)

    def check(self, base=None):
        with patch.object(slot, 'run', side_effect=self.transport), \
             patch.object(slot, 'candidate', side_effect=lambda *a: copy.deepcopy(self.row)), \
             patch.object(slot, 'git', side_effect=self.git), \
             patch.object(slot, 'pages', return_value=[]), \
             patch.object(slot, 'review_pass', return_value=True), \
             patch.object(slot, 'threads_resolved', return_value=True), \
             patch('merge_producer.bot_verdict', return_value='clean'), \
             patch('merge_enforcement.merge_document', return_value={}), \
             patch('main_health.observe', return_value=dict(state='green')):
            slot.final_authorization(self.state, 7, HEAD, repo='/fixture/repo', base=base)

    def test_g009_priority_scan_cannot_replace_the_base_used_by_evidence(self):
        self.row['base']['sha'] = 'c'*40
        original = self.git
        self.git = lambda repo, *args: 'c'*40 if args == ('rev-parse', 'origin/main') else original(repo, *args)
        with self.assertRaises(ValueError): self.check(base=BASE)

    def test_g009_final_transaction_binds_repo_base_branch_and_base_sha(self):
        self.check()
        original = target()
        for mutate in [lambda p: p['base'].update(ref='release'),
                       lambda p: p['base'].update(sha='c'*40),
                       lambda p: p['head'].update(ref='different'),
                       lambda p: p['base'].update(repo=dict(full_name='other/repo')),
                       lambda p: p['head'].update(repo=dict(full_name='other/repo')),
                       lambda p: p.update(number=8)]:
            self.row = copy.deepcopy(original)
            mutate(self.row)
            with self.subTest(row=self.row), self.assertRaises(ValueError): self.check()

    def test_g009_ordering_uses_the_same_canonical_target_contract(self):
        p = dict(number=7, title='fix', headRefOid=HEAD, headRefName='topic', files=[], labels=[])
        def transport(argv):
            if argv[1:3] == ['pr', 'list']: return json.dumps([p])
            if '/rules/branches/main' in str(argv): return '["quality"]'
            return json.dumps(self.row)
        self.row['base']['ref'] = 'release'
        with patch.object(slot, 'run', side_effect=transport), patch.object(slot, 'collect_row') as collect:
            rows = slot.collect('/fixture/repo', self.state)
        self.assertTrue(rows[0]['held'])
        collect.assert_not_called()

    def test_g009_malformed_target_refuses_only_its_candidate(self):
        inputs = [dict(number=n, title='fix', headRefOid=HEAD, headRefName='topic', files=[], labels=[]) for n in (7, 8)]
        valid = dict(target(), number=8)
        def transport(argv):
            if argv[1:3] == ['pr', 'list']: return json.dumps(inputs)
            if '/rules/branches/main' in str(argv): return '["quality"]'
            return json.dumps([] if argv[-1].endswith('/7') else valid)
        with patch.object(slot, 'run', side_effect=transport), patch.object(slot, 'collect_row', return_value=dict(number=8, prepared=True)):
            rows = slot.collect('/fixture/repo', self.state)
        self.assertTrue(rows[0]['held'])
        self.assertTrue(rows[1]['prepared'])


if __name__ == '__main__': unittest.main()
