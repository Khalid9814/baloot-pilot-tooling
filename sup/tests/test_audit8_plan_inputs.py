"""Coherent plan bytes, bounded evidence and recoverable observation."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from plan_records import independent, sha
from plan_observe import observe
from plan_evidence import Provider
from sup.tests import test_enforce_0c as fixtures


class Inputs(unittest.TestCase):
    def test_a6_18_plan_digest_binds_the_parsed_bytes_once(self):
        spec = importlib.util.spec_from_file_location('audit8_plan_next', SUP / 'plan-next.py')
        pn = importlib.util.module_from_spec(spec); spec.loader.exec_module(pn)
        raw = json.dumps(dict(slices=[dict(slice_id='S', kind='PR', order=1)])).encode()
        with patch.object(Path, 'read_text', return_value=raw.decode()) as text_read, \
             patch.object(Path, 'read_bytes', side_effect=[raw, b'changed concurrently']) as read:
            result = pn.load_plan('fixture')
            self.assertEqual(result['_source_sha256'], sha(raw))
            self.assertEqual(read.call_count, 1)
            text_read.assert_not_called()
            # Parsing must use the exact bytes that were hashed, not a separate read.
            self.assertEqual(result['slices'][0]['slice_id'], 'S')

    def test_a6_14_another_instance_of_author_agent_is_not_independent(self):
        author = dict(agent='Codex', model='sol', instance='writer')
        review = dict(reviewer=dict(agent='Codex', model='terra', instance='second'),
                      outcome='PASS', slice_id='S', sha256='a'*64)
        self.assertFalse(independent(review, author, 'S', 'a'*64))
        review['reviewer']['agent'] = 'Claude'
        self.assertTrue(independent(review, author, 'S', 'a'*64))
        for agent in ('codex', 'CODEX', 'unknown'):
            review['reviewer']['agent'] = agent
            self.assertFalse(independent(review, author, 'S', 'a'*64))
        review['reviewer']['agent'] = 'Claude'
        author.pop('agent')
        self.assertFalse(independent(review, author, 'S', 'a'*64))

    def test_a6_21_unknown_queue_merge_advances_observation_outside_freeze(self):
        with tempfile.TemporaryDirectory() as d:
            plan = dict(base='a'*40, slices=[])
            merged = [dict(number=7, merge_commit_sha='b'*40)]
            identity = lambda _: (_ for _ in ()).throw(ValueError('missing queue identity'))
            result = observe(plan, d, 'b'*40, merged, set(), lambda _: False,
                             lambda old, new: ['b'*40], identity)
            self.assertEqual(result, [])
            self.assertEqual(Path(d, 'plan-observed-main').read_text().strip(), 'b'*40)
            result = observe(plan, d, 'c'*40, [dict(number=8, merge_commit_sha='c'*40)],
                             {'LR130-REAUDIT-3'}, lambda _: False,
                             lambda old, new: ['c'*40], identity)
            self.assertTrue(result)
            self.assertTrue(Path(d, 'audit-binding-invalid').exists())
            self.assertEqual(Path(d, 'plan-observed-main').read_text().strip(), 'c'*40)

    def test_a6_26_pr_and_run_evidence_must_precede_audited_commit(self):
        p = Provider.__new__(Provider)
        p.pr = lambda _: dict(merged_at='stamp', merge_commit_sha='b'*40)
        p.on_main = lambda _: True
        p.api = lambda _: dict(head_sha='b'*40, conclusion='success')
        p.git = lambda *args: subprocess.CompletedProcess(args, 1 if args[-1] == 'a'*40 else 0, '', '')
        for citation in (dict(kind='pr', number=7), dict(kind='run', id=10, head='b'*40)):
            self.assertFalse(p.resolve_citation(citation, 'a'*40))
            self.assertTrue(p.resolve_citation(citation, 'c'*40))


class CompletionAncestry(unittest.TestCase):
    def test_a6_20_unmerged_completion_requires_current_main_but_history_keeps_its_rule(self):
        # Execute the real completion predicate with the existing published-evidence
        # fixture; only ancestry changes between the positive and negative cases.
        f = fixtures.Core(); f.setUp(); s = fixtures.slice_('S', 'PR'); pr, _ = f.pr_fixture(s)
        engine = f.engine([s]); f.p.current = False
        from plan_pr import complete
        self.assertFalse(complete(pr, s, engine, require_merged=False))
        self.assertTrue(complete(pr, s, engine, require_merged=True))
        f.p.current = True
        self.assertTrue(complete(pr, s, engine, require_merged=False))
