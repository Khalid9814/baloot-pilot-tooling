"""Ruleset objects keep their integration bindings from collection to readiness."""
import contextlib
import csv
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import merge_slot as slot
import required_checks

HEAD = 'a' * 40
CONTEXT = 'api-privacy-runtime-tests'
LIVE_REQUIRED = [dict(context=CONTEXT, integration_id=15368)]
STAMP = '2026-11-12T00:00:00Z'


class RequiredChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        self.required = LIVE_REQUIRED
        self.text = self.check(CONTEXT)
        self.p = dict(number=7, title='fix', headRefOid=HEAD, headRefName='topic',
                      files=[dict(path='.github/workflows/ci.yml')],
                      labels=[dict(name='autopilot:prepared')])
        repo = dict(full_name=slot.REPO)
        self.target = dict(number=7, state='open',
                           head=dict(ref='topic', sha=HEAD, repo=repo),
                           base=dict(ref='main', sha='b' * 40, repo=repo))
        ref = ['https://github.com/' + slot.REPO + '/pull/7#issuecomment-8', 8, STAMP]
        self.contract = dict(version=1, pr=7, head=HEAD, review_reference=ref,
                             input_sha256='c' * 64, execution=[], applicability=[],
                             task_required_contexts=[])
        self.install_contract([CONTEXT])
        self.enter(patch.object(slot, 'run', side_effect=self.run_command))
        self.enter(patch.object(slot, 'git', side_effect=lambda repo, *args:
                               HEAD if args[0] == 'rev-parse' else 'fixture diff'))
        self.enter(patch.object(slot.subprocess, 'run',
                               return_value=subprocess.CompletedProcess([], 0)))
        self.enter(patch.object(slot, 'pages', return_value=[]))
        self.enter(patch.object(slot, 'review_pass', return_value=True))
        self.enter(patch.object(slot, 'github_approval', return_value=True))

    def enter(self, mock):
        value = mock.start()
        self.addCleanup(mock.stop)
        return value

    def check(self, name, app_id=15368, **extra):
        meta = dict(provider='github-actions', head=HEAD, app_id=app_id, check_id=51,
                    job_id=51, run_id=11, workflow_id=9, attempt=1,
                    started_at='2026-11-12T00:01:00Z',
                    steps=[dict(name='Run tests', status='completed', conclusion='success',
                                started_at='2026-11-12T00:01:01Z')])
        meta.update(extra)
        out = io.StringIO()
        csv.writer(out, delimiter='\t', lineterminator='\n').writerow(
            ['CI / ' + name, 'completed', 'success', 'url', json.dumps(meta)])
        return out.getvalue()

    def install_contract(self, names):
        self.contract['execution'] = [dict(context='CI / ' + name, steps=['Run tests'])
                                      for name in names]
        (self.state / f'ci-contract-7-{HEAD}.json').write_text(json.dumps(self.contract))
        (self.state / f'ready-head-7-{HEAD}.json').write_text(json.dumps(
            dict(pr=7, head=HEAD, ready_at=STAMP, event_id='ready-event')))
        publication = dict(pr=7, head=HEAD, reference=self.contract['review_reference'],
                           deployment=dict(input_sha256=self.contract['input_sha256']),
                           record=dict(ci_execution=self.contract['execution'],
                                       ci_applicability=[], task_required_contexts=[]))
        (self.state / 'review-publications').mkdir(exist_ok=True)
        (self.state / 'review-publications/8.json').write_text(json.dumps(publication))

    def run_command(self, args):
        if args[:3] == ['gh', 'pr', 'list']:
            return json.dumps([self.p])
        if args[-1].endswith('rules/branches/main'):
            return json.dumps(self.required)
        if args[-1].endswith('/pulls/7'):
            return json.dumps(self.target)
        if args[0] == 'bash':
            return self.text
        self.fail('unexpected command: ' + repr(args))

    def green(self, required=None, with_state=True):
        kwargs = dict(state=self.state, head=HEAD, pr=7) if with_state else {}
        return slot.required_green(self.text, self.required if required is None else required, **kwargs)

    def test_live_object_shape_collects_and_orders(self):
        row = slot.collect('fixture', self.state)[0]
        self.assertTrue(row['green'])
        self.assertTrue(slot.ready(row))
        self.assertEqual([r['number'] for r in slot.ordered([row])], [7])
        out = io.StringIO()
        with patch.object(slot, 'ruleset_execution', return_value=None), contextlib.redirect_stdout(out):
            self.assertEqual(slot.main(['order', '--repo', 'fixture', '--state', str(self.state)]), 0)
        self.assertEqual(out.getvalue(), '7\n')

    def test_string_and_unbound_object_forms_still_work(self):
        for required in ([CONTEXT], [dict(context=CONTEXT)],
                         [dict(context=CONTEXT, integration_id=None)]):
            with self.subTest(required=required):
                self.required = required
                self.assertTrue(slot.collect('fixture', self.state)[0]['green'])
                self.assertTrue(self.green(with_state=False))

    def test_active_slot_summary_uses_shared_bound_requirements(self):
        for required in ([CONTEXT], [dict(context=CONTEXT)],
                         [dict(context=CONTEXT,integration_id=None)], LIVE_REQUIRED):
            with self.subTest(required=required):
                self.assertEqual(slot.inventory_summary(self.text,required,state=self.state,head=HEAD,pr=7),(0,0,True))
        self.text=self.check(CONTEXT,app_id=9)
        self.assertEqual(slot.inventory_summary(self.text,LIVE_REQUIRED,state=self.state,head=HEAD,pr=7),(0,0,False))
        for status,conclusion,expected in (('completed','failure',(1,1,False)),
                                           ('completed','cancelled',(1,0,False)),
                                           ('pending','',(0,0,False))):
            text=self.check(CONTEXT).replace('completed\tsuccess',status+'\t'+conclusion,1)
            self.assertEqual(slot.inventory_summary(text,LIVE_REQUIRED,state=self.state,head=HEAD,pr=7),expected)
        for text,required in (('truncated',LIVE_REQUIRED),(self.text,[dict(context=CONTEXT,integration_id=True)])):
            with self.assertRaisesRegex(ValueError,'invalid CI inventory'):
                slot.inventory_summary(text,required)

    def test_wrong_or_missing_integration_never_establishes_green(self):
        for app_id in (9, None, '15368'):
            with self.subTest(app_id=app_id):
                self.text = self.check(CONTEXT, app_id=app_id)
                row = slot.collect('fixture', self.state)[0]
                self.assertFalse(row['green'])
                self.assertFalse(slot.ready(row))
                self.assertFalse(slot.askable(dict(row, owner_merge=True), 'MERGE-APPROVAL'))
                self.assertFalse(self.green(with_state=False))

    def test_every_binding_for_same_context_must_match(self):
        self.required = LIVE_REQUIRED + [dict(context=CONTEXT, integration_id=9)]
        self.assertFalse(self.green())
        self.assertFalse(self.green(with_state=False))
        self.text += self.check(CONTEXT, app_id=9)
        self.assertTrue(self.green())
        self.assertTrue(self.green(with_state=False))

    def test_wrong_context_cannot_satisfy_bound_requirement(self):
        self.text = self.check('other-' + CONTEXT)
        self.assertFalse(self.green())
        self.assertFalse(self.green(with_state=False))

    def test_bound_requirement_requires_check_identity(self):
        self.text = self.check(CONTEXT, check_id=None, job_id=None)
        self.assertFalse(self.green())
        self.assertFalse(self.green(with_state=False))

    def test_malformed_requirements_refused_at_all_entry_points(self):
        for required in (None, [], {}, 'quality', [''], [None], [7], [{}],
                         [dict(context='')], [dict(context=CONTEXT, integration_id='15368')],
                         [dict(context=CONTEXT, integration_id=True)],
                         [dict(context=CONTEXT, integration_id=0)],
                         LIVE_REQUIRED + [dict(integration_id=15368)]):
            with self.subTest(required=required):
                self.required = required
                with self.assertRaisesRegex(ValueError, 'required contexts unreadable'):
                    slot.collect('fixture', self.state)
                self.assertFalse(slot.required_green(self.text, required))
                self.assertFalse(slot.required_green(self.text, required, state=self.state, head=HEAD, pr=7))
                if required is not None:  # None is the existing early-owner-question mode.
                    with self.assertRaisesRegex(ValueError, 'required contexts unreadable'):
                        slot.collect_row('fixture', self.state, self.p, required)
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(slot.main(['order', '--state', str(self.state)]), 1)

    def test_validation_uses_shared_policy(self):
        with patch.object(required_checks, 'valid', return_value=False) as valid:
            with self.assertRaisesRegex(ValueError, 'required contexts unreadable'):
                slot.collect('fixture', self.state)
            valid.assert_called_once_with(LIVE_REQUIRED)

    def test_final_authorization_rejects_wrong_integration(self):
        self.text = self.check(CONTEXT, app_id=9)
        with patch.object(slot, 'threads_resolved', return_value=True), \
                patch('main_health.observe', return_value={}):
            with self.assertRaisesRegex(ValueError, 'final candidate checks changed or incomplete'):
                slot.final_authorization(self.state, 7, HEAD)

    def test_lazy_collection_refuses_malformed_requirements(self):
        self.p['files'] = [dict(path='AGENTS.md')]
        self.required = [dict(context=CONTEXT, integration_id='15368')]
        with self.assertRaisesRegex(ValueError, 'required contexts unreadable'):
            slot.collect_row('fixture', self.state, self.p, None)

    def test_owner_merge_lazy_collection_accepts_objects(self):
        self.p['files'] = [dict(path='AGENTS.md')]
        row = slot.collect_row('fixture', self.state, self.p, None)
        self.assertTrue(row['owner_merge'])
        self.assertTrue(row['green'])

    def test_ruleset_readiness_preserves_all_integration_bindings(self):
        names = ['classifier', 'game-protocol-contract-index']
        self.required = [dict(context=name, integration_id=15368) for name in names]
        self.install_contract(names)
        self.text = ''.join(self.check(name) for name in names)
        row = slot.collect_row('fixture', self.state, self.p, self.required)
        self.assertTrue(row['ruleset_ready'])
        self.assertTrue(row['green'])
        for name in names:
            with self.subTest(context=name):
                self.text = ''.join(self.check(n, app_id=9 if n == name else 15368) for n in names)
                row = slot.collect_row('fixture', self.state, self.p, self.required)
                self.assertFalse(row['ruleset_ready'])
                self.assertFalse(row['green'])


if __name__ == '__main__':
    unittest.main()
