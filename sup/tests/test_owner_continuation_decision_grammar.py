"""Continuation receipts require the exact Telegram button answer."""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))

from plan_owner import AFFIRM, CHAIN, Owner
from sup.tests.owner_fixture import write
from sup.tests.test_owner_telegram import FakeTransport
import owner_telegram as tg


REFUSAL = 'continuation approval must be literal اعتمد; fresh Telegram approval required'
REPO = 'Khalid9814/baloot-platform'


class ContinuationDecisionGrammar(unittest.TestCase):
    def fixture(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        write(root)
        state = root / 'state'
        state.mkdir()
        config = root / 'fake.env'
        config.write_text('TELEGRAM_BOT_TOKEN=FAKE_TOKEN\nTELEGRAM_CHAT_ID=123\n')
        config.chmod(0o600)
        transport = FakeTransport()
        generation = patch.object(tg.Bridge, 'release_generation', return_value='a' * 64)
        generation.start()
        self.addCleanup(generation.stop)
        bridge = tg.Bridge(state, root / 'ledger', root / 'chain.tsv', root / 'plan.json',
                           config, transport=transport, sleep=lambda _: None)
        release_target = patch.object(tg, 'RELEASE_STATE', state)
        release_target.start()
        self.addCleanup(release_target.stop)
        return SimpleNamespace(root=root, state=state, config=config, transport=transport,
                               bridge=bridge)

    def continuation(self, fixture):
        from owner_continuation import incident_digest, question
        from pr_lifecycle import save
        (fixture.state / 'fixcount-1726').write_text('10')
        (fixture.state / 'fix-round-limit').write_text('3')
        escalation = fixture.state / 'ESCALATE-1726'
        escalation.write_text('1726 nochange-owner incident\n')
        os.utime(escalation, (1, 1))
        digest = incident_digest(fixture.state, 1726)
        save(fixture.state / 'pr-lifecycle-1726.json', dict(
            epoch=0, count=3, signature='', regate='', stopped=True, grant='',
            incident_sha256=digest))
        prompt = question(REPO, 1726, 10, 3, digest)
        stopped_asks = patch.object(fixture.bridge, 'ask_stopped_continuations')
        stopped_asks.start()
        self.addCleanup(stopped_asks.stop)
        request = fixture.bridge.ask('UNRELATED-KEY', prompt)
        return request, prompt

    def typed_update(self, fixture, request, answer, update_id=10):
        return dict(update_id=update_id, message=dict(
            message_id=80, chat=dict(id=123), **{'from': dict(id=123)}, text=answer,
            reply_to_message=dict(message_id=request['message_id'], chat=dict(id=123),
                                  text=request['question'])))

    def poll_typed_answer(self, fixture, request, answer, update_id=10):
        import owner_channel
        fixture.transport.updates = [self.typed_update(fixture, request, answer, update_id)]
        with patch.object(tg, 'text_answer', side_effect=lambda _key, _question, text: text), \
             patch.object(owner_channel, 'text_answer', side_effect=lambda _key, _question, text: text):
            fixture.bridge.poll_once()
            data = fixture.bridge.load()
            q = data['questions'][request['id']]
            q.pop('application', None)
            fields = tg.continue_grant(q['question'])
            self.assertIsNotNone(fields)
            with patch.object(fixture.bridge, 'release') as release:
                with self.assertRaisesRegex(tg.Refused, '^' + REFUSAL + '$'):
                    fixture.bridge.apply_continue(data, q, fields)
        return q, release

    def test_literal_callback_continuation_is_accepted(self):
        fixture = self.fixture()
        request, _prompt = self.continuation(fixture)
        callback = dict(update_id=10, callback_query=dict(
            id='cb10', from_={'id': 123}, data='ot:' + request['nonce'] + ':a',
            message=dict(message_id=request['message_id'], chat=dict(id=123),
                         text=request['question'])))
        callback['callback_query']['from'] = callback['callback_query'].pop('from_')
        fixture.transport.updates = [callback]
        with patch.object(fixture.bridge, 'unhold') as release:
            fixture.bridge.poll_once()
        row = json.loads((fixture.state / 'pr-lifecycle-1726.json').read_text())
        release.assert_called_once_with(1726, dict(
            grant=row['grant'], epoch=1,
            handled='ESCALATE-1726.handled-telegram-10',
            escalation_sha256=hashlib.sha256(b'1726 nochange-owner incident\n').hexdigest()))

    def test_typed_affirm_aliases_refuse_once_without_mutation(self):
        for alias in sorted(AFFIRM - {'اعتمد'}):
            with self.subTest(alias=alias):
                fixture = self.fixture()
                request, _prompt = self.continuation(fixture)
                lifecycle = fixture.state / 'pr-lifecycle-1726.json'
                before = lifecycle.read_bytes()
                q, release = self.poll_typed_answer(fixture, request, alias)
                self.assertEqual(q['receipt']['block'].split('Answer verbatim: «')[1][:-1], alias)
                release.assert_not_called()
                self.assertEqual(lifecycle.read_bytes(), before)
                self.assertFalse((fixture.state / 'owner-continue-1726').exists())
                self.assertFalse(list((fixture.state / 'owner-grants').glob('*'))
                                 if (fixture.state / 'owner-grants').exists() else [])
                audits = [json.loads(line) for line in
                          (fixture.state / 'owner-telegram.audit.jsonl').read_text().splitlines()]
                self.assertEqual(sum(row['event'] == 'continue-refused' for row in audits), 1)
                fixture.transport.updates = []
                fixture.bridge.poll_once()
                audits = [json.loads(line) for line in
                          (fixture.state / 'owner-telegram.audit.jsonl').read_text().splitlines()]
                self.assertEqual(sum(row['event'] == 'continue-refused' for row in audits), 1)

    def test_exact_token_variants_are_refused(self):
        variants = (' اعتمد', 'اعتمد ', 'اعتمد.', 'اعتمد!', 'اعتمد،', 'اعتمد؟',
                    'YES', 'Approved')
        for answer in variants:
            with self.subTest(answer=answer):
                fixture = self.fixture()
                request, _prompt = self.continuation(fixture)
                q, _release = self.poll_typed_answer(fixture, request, answer)
                self.assertEqual(q['receipt']['block'].split('Answer verbatim: «')[1][:-1], answer)

    def test_pre_cutover_manual_synonym_passes_channel_but_not_release_binding(self):
        from owner_continuation import incident_digest, question
        from owner_record import record
        from pr_lifecycle import save
        fixture = self.fixture()
        self.continuation(fixture)
        prompt = question(REPO, 1726, 10, 3, incident_digest(fixture.state, 1726))
        receipt = record(fixture.root / 'ledger', fixture.root / 'chain.tsv',
                         fixture.root / 'plan.json', 'CONTINUE-1726', prompt, 'yes')
        rows = CHAIN.decode((fixture.root / 'chain.tsv').read_text())
        (fixture.state / 'owner-approval-mode').write_text('telegram-only\n')
        (fixture.state / 'owner-approval-cutover.json').write_text(json.dumps(
            dict(rows=len(rows), head=rows[-1][3])))
        self.assertIn('Answer verbatim: «yes»', Owner(
            json.loads((fixture.root / 'plan.json').read_text()),
            (fixture.root / 'ledger').read_text, (fixture.root / 'chain.tsv').read_text,
            state=fixture.state).block(receipt['reference']))
        identity = hashlib.sha256(receipt['block'].encode()).hexdigest()
        marker = fixture.state / 'owner-continue-1726'
        grant = dict(allowance=3, checkpoint=10, evidence_url=receipt['reference'],
                     operation='continue', pr=1726, repo=REPO,
                     incident_sha256=incident_digest(fixture.state, 1726))
        marker.write_text(json.dumps(grant, sort_keys=True))
        receipts = fixture.state / 'owner-grants'
        receipts.mkdir()
        (receipts / f'continue-1726-{identity}.json').write_bytes(marker.read_bytes())
        row = json.loads((fixture.state / 'pr-lifecycle-1726.json').read_text())
        row.update(stopped=False, grant=identity)
        save(fixture.state / 'pr-lifecycle-1726.json', row)
        q = dict(question=prompt, pending=dict(answer='اعتمد'),
                 receipt=dict(block=receipt['block'], reference=receipt['reference']))
        with self.assertRaisesRegex(tg.Refused, '^' + REFUSAL + '$'):
            fixture.bridge.continue_release_binding(q, 1726)

    def test_post_cutover_manual_block_refuses_with_channel_message(self):
        from owner_record import record
        fixture = self.fixture()
        (fixture.state / 'owner-approval-mode').write_text('telegram-only\n')
        rows = CHAIN.decode((fixture.root / 'chain.tsv').read_text())
        (fixture.state / 'owner-approval-cutover.json').write_text(json.dumps(
            dict(rows=len(rows), head=rows[-1][3])))
        receipt = record(fixture.root / 'ledger', fixture.root / 'chain.tsv',
                         fixture.root / 'plan.json', 'S1', 'S1 approve?', 'yes')
        owner = Owner(json.loads((fixture.root / 'plan.json').read_text()),
                      (fixture.root / 'ledger').read_text, (fixture.root / 'chain.tsv').read_text,
                      state=fixture.state)
        with self.assertRaisesRegex(ValueError, 'new owner block requires TELEGRAM channel'):
            owner.block(receipt['reference'])


if __name__ == '__main__':
    unittest.main()
