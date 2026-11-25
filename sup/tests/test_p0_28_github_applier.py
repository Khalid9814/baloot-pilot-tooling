"""Exact GitHub owner approval application regressions."""
import json
import os
from pathlib import Path
import shutil
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import owner_telegram as telegram
from merge_enforcement import run as merge_run
from owner_delivery.ask import canonical


class GitHubApplierTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__('shutil').rmtree(self.root, ignore_errors=True))
        self.state = self.root/'state'
        self.bridge = telegram.Bridge(self.state, self.root/'ledger', self.root/'chain', self.root/'plan')

    def question(self):
        return 'توافق على تعديل .github في #7 head=' + 'a'*12 + ' diff=' + 'b'*12 + '؟'

    def test_exact_github_question_selects_registered_handler(self):
        fields = telegram.github_approval_question(self.question())
        self.assertEqual(fields, dict(pr=7, head_prefix='a'*12, diff_prefix='b'*12))
        self.assertIn((telegram.github_approval_question, 'apply_github_approval'), telegram.APPLIERS)

    def test_noncanonical_question_is_not_an_applier(self):
        self.assertIsNone(telegram.github_approval_question(self.question().replace('head=', 'HEAD=')))
        self.assertIsNone(telegram.github_approval_question('تدمج #7 head='+'a'*12+'؟'))

    def test_nonaffirmative_callback_refuses(self):
        fields = telegram.github_approval_question(self.question())
        with self.assertRaisesRegex(telegram.Refused, 'GitHub approval requires the exact affirmative button'):
            self.bridge.apply_github_approval({}, {'pending': {'answer': 'لا'}}, fields)

    def test_attempt_key_must_bind_active_reservation(self):
        self.setUpRepo()
        fields, q, _ = self.seedApproval()
        active_path = self.state/'owner-request.json'
        active = json.loads(active_path.read_text())
        active['active']['delivery']['ask']['attempt'] = 2
        active_path.write_text(json.dumps(active))
        with self.assertRaisesRegex(telegram.Refused, 'invalid GitHub approval key'):
            self.bridge.apply_github_approval({}, q, fields)
        self.assertFalse((self.state/'owner-approved-github-7').exists())

    def test_non_dict_active_delivery_refuses_cleanly(self):
        self.setUpRepo()
        fields, q, _ = self.seedApproval()
        active_path = self.state/'owner-request.json'
        active = json.loads(active_path.read_text())
        active['active']['delivery'] = []
        active_path.write_text(json.dumps(active))
        with self.assertRaisesRegex(telegram.Refused, '^invalid GitHub approval key$'):
            self.bridge.apply_github_approval({}, q, fields)
        self.assertFalse((self.state/'owner-approved-github-7').exists())

    def test_invalid_receipt_reference_refuses(self):
        fields = telegram.github_approval_question(self.question())
        key = canonical(dict(
            kind='GITHUB-APPROVAL', pr=7, head='a'*40, diff='b'*64,
        ))[0]
        q = {'key': key, 'pending': {'answer': 'اعتمد'},
             'receipt': {'reference': 'ledger:bad'}}
        with self.assertRaisesRegex(telegram.Refused, 'invalid GitHub approval receipt reference'):
            self.bridge.apply_github_approval({}, q, fields)

    def test_owner_refusal_writes_no_marker(self):
        q = {
            'question': self.question(),
            'pending': {'answer': 'لا', 'kind': 'callback', 'update_id': 19},
            'checkpoint_recorded': True,
            'receipt': {'line': 4, 'reference': 'ledger:2026-11-24T12:00:00Z#L4', 'block': 'owner'},
        }
        data = {'questions': {'row': q}}
        self.bridge.complete(data, q)
        self.assertEqual(q['application'], 'refused')
        self.assertEqual(q['application_message'], 'تم استلام الرفض؛ لم يُطبّق أي تغيير.')
        self.assertFalse((self.state/'owner-approved-github-7').exists())

    def setUpRepo(self, behind=False, fetched_mismatch=False, crlf=False):
        self.bridge = telegram.Bridge(
            self.state, self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json'
        )
        self.repo = self.root/'repo'
        self.remote = self.root/'origin.git'
        self.repo.mkdir()
        self.run_command(['git', 'init', '--bare', str(self.remote)], cwd=self.root)
        self.run_command(['git', 'init', '-b', 'main', str(self.repo)], cwd=self.root)
        self.run_command(['git', 'config', 'user.email', 'test@example.invalid'], cwd=self.repo)
        self.run_command(['git', 'config', 'user.name', 'Fixture'], cwd=self.repo)
        (self.repo/'.github').mkdir()
        workflow = self.repo/'.github/workflow.yml'
        if crlf:
            workflow.write_bytes(b'name: base\r\n')
        else:
            workflow.write_text('name: base\n')
        self.run_command(['git', 'add', '.'], cwd=self.repo)
        self.run_command(['git', 'commit', '-m', 'base'], cwd=self.repo)
        self.run_command(['git', 'remote', 'add', 'origin', str(self.remote)], cwd=self.repo)
        self.run_command(['git', 'push', 'origin', 'main'], cwd=self.repo)
        self.run_command(['git', 'fetch', 'origin', 'main'], cwd=self.repo)
        self.run_command(['git', 'update-ref', 'refs/remotes/origin/main', 'FETCH_HEAD'], cwd=self.repo)
        self.run_command(['git', 'checkout', '-b', 'change'], cwd=self.repo)
        if crlf:
            workflow.write_bytes(b'name: changed\r\n')
        else:
            workflow.write_text('name: changed\n')
        self.run_command(['git', 'add', '.'], cwd=self.repo)
        self.run_command(['git', 'commit', '-m', 'change'], cwd=self.repo)
        self.head = self.output(['git', 'rev-parse', 'HEAD'], cwd=self.repo)
        self.run_command(['git', 'push', 'origin', 'HEAD:refs/pull/7/head'], cwd=self.repo)
        if behind:
            self.run_command(['git', 'checkout', 'main'], cwd=self.repo)
            (self.repo/'later.txt').write_text('main moved\n')
            self.run_command(['git', 'add', '.'], cwd=self.repo)
            self.run_command(['git', 'commit', '-m', 'main moved'], cwd=self.repo)
            self.run_command(['git', 'push', 'origin', 'main'], cwd=self.repo)
            self.run_command(['git', 'fetch', 'origin', 'main'], cwd=self.repo)
            self.run_command(['git', 'update-ref', 'refs/remotes/origin/main', 'FETCH_HEAD'], cwd=self.repo)
            self.run_command(['git', 'checkout', 'change'], cwd=self.repo)
        if fetched_mismatch:
            self.run_command(
                ['git', 'push', '--force', 'origin', 'main:refs/pull/7/head'], cwd=self.repo
            )
        self.bridge.github_repository = self.repo
        bin_dir = self.root/'bin'
        bin_dir.mkdir(exist_ok=True)
        gh = bin_dir/'gh'
        gh.write_text('#!/bin/sh\nprintf "%s\\n" "$GITHUB_FIXTURE_HEAD"\n')
        gh.chmod(0o755)
        self.environment = dict(os.environ)
        self.environment['PATH'] = str(bin_dir)+os.pathsep+self.environment['PATH']
        self.environment['GITHUB_FIXTURE_HEAD'] = self.head
        self.environment.pop('REBASED_FROM', None)

    def seedApproval(
        self,
        reserved_diff=None,
        record_kind='GITHUB-APPROVAL',
        answer='اعتمد',
        message_id=91,
    ):
        from owner_record import record
        from sup.tests.owner_fixture import write

        write(self.root)
        diff = merge_run([
            'git', '-C', str(self.repo), 'diff', '--no-ext-diff', '--no-textconv',
            '--full-index', 'origin/main...HEAD', '--', '.github',
        ])
        digest = telegram.hashlib.sha256(diff.encode()).hexdigest()
        question = (
            f"توافق على تعديل .github في #7 head={self.head[:12]} diff={digest[:12]}؟"
        )
        ledger_key = (
            f'{record_kind} pr=#7 head={self.head} diff={digest}'
        )
        receipt = record(
            self.root/'ledger',
            self.root/'chain.tsv',
            self.root/'plan.json',
            ledger_key,
            question,
            answer,
            timestamp='2026-11-24T12:00:00Z',
        )
        active = {
            'kind': 'GITHUB-APPROVAL',
            'pr': 7,
            'head': self.head,
            'diff': reserved_diff or digest,
            'requested': 1795521600,
            'attempt': 1,
            'delivery': {
                'outbox': 'telegram',
                'block': question,
                'ask_question': question,
                'key': '',
                'wake': ['owner'],
                'marker': None,
                'attempts': 0,
                'next_retry': 0,
                'woken': False,
            },
        }
        active['delivery']['key'] = canonical(active)[0]
        attempt_key = active['delivery']['key']
        active['delivery']['ask'] = dict(
            channel='ask',
            attempts=1,
            attempt=active['attempt'],
            status='sent',
            receipt=dict(
                question_id=telegram.hashlib.sha256(attempt_key.encode()).hexdigest(),
                message_id=message_id,
                question_sha256=telegram.hashlib.sha256(question.encode()).hexdigest(),
            ),
        )
        request = {'active': active, 'retired': [], 'ruleset_next': None}
        (self.state/'owner-request.json').write_text(json.dumps(request))
        q = {
            'id': telegram.hashlib.sha256(attempt_key.encode()).hexdigest(),
            'question': question,
            'key': attempt_key,
            'message_id': message_id,
            'question_sha256': telegram.hashlib.sha256(question.encode()).hexdigest(),
            'pending': {'answer': 'اعتمد', 'kind': 'callback', 'update_id': 22},
            'receipt': receipt,
        }
        return telegram.github_approval_question(question), q, digest

    def applyApproval(self, **options):
        self.setUpRepo(**options)
        fields, q, digest = self.seedApproval()
        with patch.dict(os.environ, self.environment):
            self.bridge.apply_github_approval({}, q, fields)
        return q, digest

    @staticmethod
    def run_command(args, cwd):
        result = subprocess.run(args, cwd=cwd, capture_output=True, check=False)
        if result.returncode:
            raise AssertionError(result.stderr.decode())
        return result

    @classmethod
    def output(cls, args, cwd):
        return cls.run_command(args, cwd).stdout.decode().strip()

    def test_exact_github_tap_publishes_gate_marker(self):
        self.setUpRepo()
        fields, q, digest = self.seedApproval()
        q['checkpoint_recorded'] = True
        data = {'questions': {'exact-github': q}}
        with patch.dict(os.environ, self.environment):
            self.bridge.complete(data, q)
        marker = self.state/'owner-approved-github-7'
        self.assertEqual(q['application'], 'github-approved')
        self.assertEqual(q['application_message'], telegram.result_message(q))
        self.assertEqual(
            marker.read_text(),
            f'{digest} ledger:2026-11-24T12:00:00Z {self.head}',
        )
        import decision_inventory
        self.assertTrue(decision_inventory.verified(self.state, marker.name))

    def test_inflight_ask_defers_then_retry_publishes_marker_once(self):
        self.setUpRepo()
        fields, q, digest = self.seedApproval()
        active_path = self.state/'owner-request.json'
        active = json.loads(active_path.read_text())
        ask = active['active']['delivery']['ask']
        ask['status'] = 'inflight'
        ask.pop('receipt')
        active_path.write_text(json.dumps(active))
        q['checkpoint_recorded'] = True
        data = {'questions': {'inflight-github': q}}
        marker = self.state/'owner-approved-github-7'

        with patch.dict(os.environ, self.environment):
            self.bridge.complete(data, q)

        self.assertFalse(marker.exists())
        self.assertNotEqual(q.get('application'), 'failed')
        self.assertTrue(q['completion_pending'])

        ask['status'] = 'sent'
        ask['receipt'] = dict(
            question_id=q['id'],
            message_id=q['message_id'],
            question_sha256=q['question_sha256'],
        )
        active_path.write_text(json.dumps(active))
        with patch.dict(os.environ, self.environment):
            self.bridge.complete(data, q)
            self.bridge.complete(data, q)

        self.assertEqual(
            marker.read_text(),
            f'{digest} ledger:2026-11-24T12:00:00Z {self.head}',
        )
        self.assertEqual(q['application'], 'github-approved')
        self.assertFalse(q['completion_pending'])
        self.assertEqual(list(self.state.glob(marker.name+'.prev-*')), [])

    def test_mismatched_sent_ask_receipt_fails_terminally(self):
        self.setUpRepo()
        fields, q, _ = self.seedApproval()
        active_path = self.state/'owner-request.json'
        active = json.loads(active_path.read_text())
        active['active']['delivery']['ask']['receipt']['message_id'] += 1
        active_path.write_text(json.dumps(active))
        q['checkpoint_recorded'] = True
        data = {'questions': {'mismatched-github': q}}

        with patch.dict(os.environ, self.environment):
            self.bridge.complete(data, q)

        self.assertEqual(q['application'], 'failed')
        self.assertFalse(q['completion_pending'])
        self.assertFalse((self.state/'owner-approved-github-7').exists())

    def test_read_only_source_checkout_still_publishes_approval(self):
        self.setUpRepo()
        fields, q, digest = self.seedApproval()
        self.addCleanup(self.make_repo_writable)
        for path in sorted(self.repo.rglob('*'), key=lambda item: len(item.parts), reverse=True):
            mode = path.stat().st_mode
            path.chmod(mode & ~0o222)
        self.repo.chmod(self.repo.stat().st_mode & ~0o222)

        with patch.dict(os.environ, self.environment):
            self.bridge.apply_github_approval({}, q, fields)

        marker = self.state/'owner-approved-github-7'
        self.assertEqual(
            marker.read_text(),
            f'{digest} ledger:2026-11-24T12:00:00Z {self.head}',
        )

    def make_repo_writable(self):
        if not self.repo.exists():
            return
        for path in self.repo.rglob('*'):
            mode = path.stat().st_mode
            path.chmod(mode | (0o700 if path.is_dir() else 0o600))
        self.repo.chmod(self.repo.stat().st_mode | 0o700)

    def test_force_pushed_head_accepts_fresh_approval_and_refuses_stale_one(self):
        self.setUpRepo()
        old_fields, old_q, _ = self.seedApproval()
        with patch.dict(os.environ, self.environment):
            self.bridge.apply_github_approval({}, old_q, old_fields)

        (self.repo/'.github/workflow.yml').write_text('name: amended\n')
        self.run_command(['git', 'add', '.'], cwd=self.repo)
        self.run_command(['git', 'commit', '--amend', '--no-edit'], cwd=self.repo)
        self.head = self.output(['git', 'rev-parse', 'HEAD'], cwd=self.repo)
        self.run_command(
            ['git', 'push', '--force', 'origin', 'HEAD:refs/pull/7/head'], cwd=self.repo
        )
        self.environment['GITHUB_FIXTURE_HEAD'] = self.head

        fields, fresh_q, digest = self.seedApproval(message_id=92)
        with patch.dict(os.environ, self.environment):
            with self.assertRaisesRegex(
                telegram.Refused, '^invalid GitHub approval key$'
            ):
                self.bridge.apply_github_approval({}, old_q, old_fields)
            self.bridge.apply_github_approval({}, fresh_q, fields)

        marker = self.state/'owner-approved-github-7'
        self.assertEqual(
            marker.read_text(),
            f'{digest} ledger:2026-11-24T12:00:00Z {self.head}',
        )

    def test_receipt_reference_supplies_ledger_timestamp(self):
        q, _ = self.applyApproval()
        marker = self.state/'owner-approved-github-7'
        timestamp = q['receipt']['reference'].removeprefix('ledger:').split('#', 1)[0]
        self.assertIn(f' ledger:{timestamp} ', marker.read_text())

    def test_fetched_head_mismatch_refuses_without_marker(self):
        self.setUpRepo(fetched_mismatch=True)
        fields, q, _ = self.seedApproval()
        with patch.dict(os.environ, self.environment):
            with self.assertRaisesRegex(telegram.Refused, '^fetched head differs$'):
                self.bridge.apply_github_approval({}, q, fields)
        self.assertFalse((self.state/'owner-approved-github-7').exists())

    def test_behind_main_refuses_without_marker(self):
        self.setUpRepo(behind=True)
        fields, q, _ = self.seedApproval()
        expected = (
            'head is behind origin/main: sync the PR with main first, then ask the owner '
            'on the new head; refusing'
        )
        with patch.dict(os.environ, self.environment):
            with self.assertRaisesRegex(telegram.Refused, expected):
                self.bridge.apply_github_approval({}, q, fields)
        self.assertFalse((self.state/'owner-approved-github-7').exists())

    def test_active_reservation_full_diff_must_match_current_diff(self):
        self.setUpRepo()
        fields, q, digest = self.seedApproval()
        active_path = self.state/'owner-request.json'
        active = json.loads(active_path.read_text())
        active['active']['diff'] = digest[:12]+'f'*(64-12)
        active_path.write_text(json.dumps(active))
        with patch.dict(os.environ, self.environment):
            with self.assertRaisesRegex(telegram.Refused, '^GitHub approval active reservation changed$'):
                self.bridge.apply_github_approval({}, q, fields)
        self.assertFalse((self.state/'owner-approved-github-7').exists())

    def test_crlf_workflow_approval_publishes_and_changed_diff_refuses(self):
        self.setUpRepo(crlf=True)
        fields, q, digest = self.seedApproval()
        raw_diff = self.run_command(
            ['git', 'diff', '--no-ext-diff', '--no-textconv', '--full-index',
             'origin/main...HEAD', '--', '.github'],
            cwd=self.repo,
        ).stdout
        self.assertNotEqual(telegram.hashlib.sha256(raw_diff).hexdigest(), digest)
        with patch.dict(os.environ, self.environment):
            self.bridge.apply_github_approval({}, q, fields)
        marker = self.state/'owner-approved-github-7'
        self.assertEqual(marker.read_text().split()[0], digest)
        marker.unlink()

        active_path = self.state/'owner-request.json'
        active = json.loads(active_path.read_text())
        active['active']['diff'] = '0'*64
        active_path.write_text(json.dumps(active))
        with patch.dict(os.environ, self.environment):
            with self.assertRaisesRegex(
                    telegram.Refused,
                    '^GitHub approval active reservation changed$'):
                self.bridge.apply_github_approval({}, q, fields)
        self.assertFalse((self.state/'owner-approved-github-7').exists())

    def test_exact_owner_ledger_binding_required(self):
        from owner_record import record
        from sup.tests.owner_fixture import write

        for mode in ('absent', 'superseded', 'negative', 'other-tuple', 'malformed'):
            with self.subTest(mode=mode):
                self.root = Path(tempfile.mkdtemp())
                self.addCleanup(lambda root=self.root: shutil.rmtree(root, ignore_errors=True))
                self.state = self.root/'state'
                self.bridge = telegram.Bridge(
                    self.state, self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json'
                )
                self.setUpRepo()
                fields, q, digest = self.seedApproval()
                if mode == 'absent':
                    (self.root/'ledger').write_text('')
                elif mode == 'superseded':
                    record(
                        self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json',
                        f'GITHUB-APPROVAL pr=#7 head={self.head} diff={digest}',
                        q['question'], 'لا', timestamp='2026-11-24T12:01:00Z',
                    )
                elif mode == 'negative':
                    write(self.root)
                    record(
                        self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json',
                        f'GITHUB-APPROVAL pr=#7 head={self.head} diff={digest}',
                        q['question'], 'لا', timestamp='2026-11-24T12:00:00Z',
                    )
                elif mode == 'other-tuple':
                    write(self.root)
                    other_question = q['question'].replace('#7', '#8')
                    record(
                        self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json',
                        f'GITHUB-APPROVAL pr=#8 head={self.head} diff={digest}',
                        other_question, 'اعتمد', timestamp='2026-11-24T12:00:00Z',
                    )
                else:
                    (self.root/'ledger').write_text('malformed\n')
                with patch.dict(os.environ, self.environment):
                    with self.assertRaisesRegex(
                        telegram.Refused, '^ledger approval check failed; refusing$'
                    ):
                        self.bridge.apply_github_approval({}, q, fields)
                self.assertFalse((self.state/'owner-approved-github-7').exists())

    def test_merge_lock_timeout_refuses_without_marker(self):
        self.setUpRepo()
        fields, q, _ = self.seedApproval()
        with patch.dict(os.environ, self.environment), \
                patch.object(
                    telegram.fcntl,
                    'flock',
                    side_effect=[BlockingIOError, OSError('simulated wait limit')],
                ), \
                patch.object(telegram.time, 'monotonic', side_effect=[0, 601]), \
                patch.object(telegram.time, 'sleep') as sleep:
            with self.assertRaisesRegex(
                telegram.Refused, '^merge slot busy; approval was not recorded$'
            ):
                self.bridge.apply_github_approval({}, q, fields)
        sleep.assert_not_called()
        self.assertFalse((self.state/'owner-approved-github-7').exists())

    def test_rebased_from_refuses_without_marker(self):
        self.setUpRepo()
        fields, q, _ = self.seedApproval()
        env = dict(self.environment, REBASED_FROM='a'*64)
        with patch.dict(os.environ, env):
            with self.assertRaisesRegex(
                telegram.Refused,
                '^REBASED_FROM carry-forward is disabled \\(lesson 216\\); '
                'a fresh owner chat approval is required$',
            ):
                self.bridge.apply_github_approval({}, q, fields)
        self.assertFalse((self.state/'owner-approved-github-7').exists())

    def test_marker_write_is_locked_and_inventory_published(self):
        self.setUpRepo()
        fields, q, digest = self.seedApproval()
        import decision_inventory

        original = decision_inventory.run_mutation
        observed = []

        def observe(state, command, *, locked=False):
            lock_path = Path(state)/'.claimlock.mutex'
            with lock_path.open('a') as lock:
                with self.assertRaises(BlockingIOError):
                    telegram.fcntl.flock(lock, telegram.fcntl.LOCK_EX | telegram.fcntl.LOCK_NB)
            observed.append(locked)
            return original(state, command, locked=locked)

        with patch.dict(os.environ, self.environment), \
                patch.object(decision_inventory, 'run_mutation', side_effect=observe):
            self.bridge.apply_github_approval({}, q, fields)
        self.assertEqual(observed, [True])
        self.assertTrue(decision_inventory.verified(self.state, 'owner-approved-github-7'))

    def test_existing_marker_is_backed_up_before_replacement(self):
        self.setUpRepo()
        fields, q, digest = self.seedApproval()
        marker = self.state/'owner-approved-github-7'
        previous = b'prior marker bytes\n'
        marker.write_bytes(previous)
        from datetime import datetime, timezone
        suffix = datetime.now(timezone.utc).strftime('%m%d%H%M')
        with patch.dict(os.environ, self.environment):
            self.bridge.apply_github_approval({}, q, fields)
        self.assertEqual(marker.with_name(marker.name+'.prev-'+suffix).read_bytes(), previous)
        self.assertEqual(marker.read_text(), f'{digest} ledger:2026-11-24T12:00:00Z {self.head}')


if __name__ == '__main__':
    unittest.main()
