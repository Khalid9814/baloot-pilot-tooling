"""Offline Telegram approvals: only fake config, public seed, injected transport."""
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from plan_owner import Owner, CHAIN
from sup.tests.owner_fixture import write
import owner_telegram as tg


class FakeTransport:
    def __init__(self):
        self.calls = []
        self.updates = []
        self.failures = []

    def __call__(self, method, payload):
        self.calls.append((method, copy.deepcopy(payload)))
        if self.failures:
            raise self.failures.pop(0)
        if method == 'sendMessage':
            return {'message_id': 71, 'chat': {'id': 123}, 'text': payload['text']}
        if method == 'getUpdates':
            return self.updates
        return True


from sup.tests.support.owner_telegram.presentation import PresentationMethods
from sup.tests.support.owner_telegram.text_answers import TextAnswersMethods
from sup.tests.support.owner_telegram.scope import ScopeMethods
from sup.tests.support.owner_telegram.receipts import ReceiptsMethods
from sup.tests.support.owner_telegram.channel_policy import ChannelPolicyMethods
from sup.tests.support.owner_telegram.release_recovery import ReleaseRecoveryMethods
from sup.tests.support.owner_telegram.retry_deadlines import RetryDeadlinesMethods
from sup.tests.support.owner_telegram.continuation import ContinuationMethods


class Telegram(PresentationMethods, TextAnswersMethods, ScopeMethods, ReceiptsMethods, ChannelPolicyMethods, ReleaseRecoveryMethods, RetryDeadlinesMethods, ContinuationMethods, unittest.TestCase):
    _test_api = sys.modules[__name__]
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        write(self.root)
        self.state = self.root/'state'
        self.config = self.root/'fake.env'
        self.config.write_text('TELEGRAM_BOT_TOKEN=FAKE_TOKEN\nTELEGRAM_CHAT_ID=123\n')
        self.config.chmod(0o600)
        self.transport = FakeTransport()
        generation = patch.object(tg.Bridge, 'release_generation', return_value='a'*64)
        self.generation = generation.start(); self.addCleanup(generation.stop)
        self.bridge = self.make()
        release_target = patch.object(tg, 'RELEASE_STATE', self.state)
        release_target.start(); self.addCleanup(release_target.stop)
        self.question = 'S1 approve?'

    def make(self):
        return tg.Bridge(self.state, self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json',
                         self.config, transport=self.transport, sleep=lambda _: None)

    def owner(self):
        return Owner(json.loads((self.root/'plan.json').read_text()),
                     (self.root/'ledger').read_text, (self.root/'chain.tsv').read_text,
                     state=self.state)

    def request(self):
        return self.bridge.ask('S1', self.question)

    def update(self, request, n=10, answer='a'):
        return {'update_id': n, 'callback_query': {'id': 'cb'+str(n), 'from': {'id': 123},
                'data': 'ot:'+request['nonce']+':'+answer,
                'message': {'message_id': 71, 'chat': {'id': 123}, 'text': self.question}}}

    def deliver(self, update):
        self.transport.updates = [update]
        self.bridge.poll_once()

    def extra_blocks(self):
        return self.owner().blocks()[14:]

    def free_request(self):
        from agreement_inputs import question_key
        self.question = 'LR119-F0: what measurable acceptance or cited primary source establishes completion of objective "repair"?'
        return self.bridge.ask(question_key('LR119-F0', self.question), self.question)

    def typed_update(self, request, n=10, answer='  المصدر docs/acceptance.md، والنجاح 100%  ', mid=80, legacy=False, hinted=False):
        return dict(update_id=n, message=dict(message_id=mid, chat=dict(id=123),
            **{'from': dict(id=123)}, text=answer,
            reply_to_message=dict(message_id=request['message_id'], chat=dict(id=123),
                text=request['question']+('\n\n'+tg.TEXT_REPLY_HINT if hinted and not legacy else ''))))

    def scope_request(self, paths=None):
        self.question = 'Add to EXPECTED_FILES for Khalid9814/baloot-platform #1726: '+json.dumps(sorted(paths or ['scripts/a.py']))+'?'
        (self.state/'ESCALATE-1726').write_text('1726 SCOPE_UPDATE_REQUIRED scripts/a.py\n')
        # A deliberately unrelated key proves dispatch depends on question bytes.
        return self.bridge.ask('unrelated immutable key', self.question)

    def stored_question(self, request):
        return json.loads(self.bridge.store.read_text())['questions'][request['id']]

    def continuation_request(self, incident=True):
        from owner_continuation import question, incident_digest
        from pr_lifecycle import save
        # Never invoke the live owner-ask subprocess from Telegram fixtures.
        ask = patch.object(tg.Bridge, 'ask_stopped_continuations')
        ask.start(); self.addCleanup(ask.stop)
        (self.state/'fixcount-1726').write_text('10')
        (self.state/'fix-round-limit').write_text('3')
        escalation = self.state/'ESCALATE-1726'
        escalation.write_text('1726 nochange-owner incident\n'); os.utime(escalation, (1, 1))
        digest = incident_digest(self.state, 1726)
        save(self.state/'pr-lifecycle-1726.json', dict(epoch=0, count=3, signature='', regate='',
             stopped=True, grant='', incident_sha256=digest))
        self.question = question(tg.REPO, 1726, 10, 3, digest if incident else '')
        return self.bridge.ask('UNRELATED-KEY', self.question)

    def assert_continue_release(self, release, update_id=10):
        row = json.loads((self.state/'pr-lifecycle-1726.json').read_text())
        release.assert_called_once_with(1726, dict(grant=row['grant'], epoch=1,
            handled=f'ESCALATE-1726.handled-telegram-{update_id}',
            escalation_sha256=hashlib.sha256(b'1726 nochange-owner incident\n').hexdigest()))

    def defer_continue(self):
        r = self.continuation_request()
        with patch.object(self.bridge, 'unhold', side_effect=tg.ReleaseDeferred('PR state changed during sync; release deferred')):
            self.deliver(self.update(r))
        self.transport.updates = []
        self.assertEqual(self.stored_question(r)['application'], 'release-deferred')
        self.assertTrue((self.state/'ESCALATE-1726').is_file())
        return r

    def externally_released_continue(self):
        request = self.exhaust_continue()
        data = self.bridge.load(); q = data['questions'][request['id']]
        (self.state/'ESCALATE-1726').rename(q['handled'])
        # Model the old false failure after a completed external release.
        q.update(application='failed', completion_pending=False, notification_pending=False,
                 application_message='تم استلام الاعتماد لكن تعذّر تطبيقه: regular open escalation required; handled destination must be absent')
        self.bridge.save(data)
        self.transport.calls.clear()
        return request

    def exhaust_continue(self):
        r = self.defer_continue()
        with patch.object(tg.Bridge, 'unhold', side_effect=tg.ReleaseDeferred('exact sync unavailable')):
            self.bridge.poll_once(); self.bridge.poll_once()
        self.assertEqual(self.stored_question(r)['release_attempts'], 3)
        return r

    def assert_continue_verification_rollback(self, previous):
        request = self.continuation_request()
        marker = self.state/'owner-continue-1726'
        if previous is not None: marker.write_bytes(previous)
        before = (self.state/'pr-lifecycle-1726.json').read_bytes()
        with patch('owner_continuation.verify_grant', side_effect=ValueError('fixture verification refused')), \
             patch.object(self.bridge, 'unhold') as release:
            self.deliver(self.update(request))
        release.assert_not_called()
        self.assertEqual(marker.read_bytes() if marker.exists() else None, previous)
        self.assertEqual((self.state/'pr-lifecycle-1726.json').read_bytes(), before)
        self.assertIn('continue-refused', (self.state/'owner-telegram.audit.jsonl').read_text())


if __name__ == '__main__': unittest.main()
