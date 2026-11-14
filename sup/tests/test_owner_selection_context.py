"""Hosted regressions: candidate disclosure uses only an injected fake transport."""
import copy
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from owner_telegram_parts import selection_context as context_api
import owner_telegram as tg
from agreement_producer import Producer
from sup.tests import test_owner_telegram as fixture


class CandidateDisclosure(unittest.TestCase):
    make = fixture.Telegram.make

    def setUp(self):
        fixture.Telegram.setUp(self)
        self.candidates = self.root/'candidates'
        self.candidates.mkdir()
        packets = dict(A='APPROACH: Codex exact proposal\n'+('نص😀\n'*2200),
                       B='APPROACH: Claude exact proposal\nVERIFY: unchanged\n')
        manifest = dict(slice_id='S1', base='a'*40, inputs_sha256='b'*64,
                        packets={k:context_api.digest(v.encode()) for k,v in packets.items()})
        (self.candidates/'owner-candidates.json').write_bytes(json.dumps(manifest).encode())
        for choice, body in packets.items():
            (self.candidates/('owner-'+choice+'.md')).write_bytes(body.encode())
        self.key, self.question, self.context = context_api.load(self.candidates, 'S1')

    def ask(self, context=None):
        return self.bridge.ask(self.key, self.question, context=self.context if context is None else context)

    def test_full_disclosure_precedes_buttons_with_durable_exact_bytes(self):
        observed = []
        def transport(method, payload):
            self.assertEqual(method, 'sendMessage')
            current = next(iter(self.bridge.load()['questions'].values()))
            self.assertEqual(current['context'], self.context)
            self.assertEqual(current['context_sha256'], context_api.digest(context_api.serialized(self.context)))
            if 'reply_markup' in payload:
                self.assertEqual(len(current['context_message_ids']), len(current['context_messages']))
            observed.append(copy.deepcopy(payload))
            return dict(message_id=len(observed), chat=dict(id=123), text=payload['text'])
        self.bridge.injected_transport = transport
        result = self.ask()
        parts = context_api.messages(self.context)
        self.assertEqual([p['text'] for p in observed[-len(parts)-1:-1]], parts)
        self.assertTrue(all('reply_markup' not in p for p in observed[:-1]))
        self.assertEqual(observed[-1]['text'], self.question)
        buttons = observed[-1]['reply_markup']['inline_keyboard'][0]
        self.assertEqual([b['text'] for b in buttons], ['A (Codex)', 'B (Claude)'])
        self.assertTrue(all(len(p['text'].encode('utf-16-le'))//2 <= 3900 for p in observed))
        reconstructed = ''.join(part.split('\n', 1)[1] for part in parts)
        self.assertEqual(reconstructed, context_api.render(self.context))
        self.assertIn(self.context['packets']['A'], reconstructed)
        self.assertIn(self.context['packets']['B'], reconstructed)
        self.assertIn('-APPROACH: Codex exact proposal', reconstructed)
        self.assertIn('+APPROACH: Claude exact proposal', reconstructed)
        self.assertEqual(result['context_payload_sha256'], context_api.digest(context_api.serialized(parts)))
        self.assertEqual(result['context_message_ids'], list(range(len(observed)-len(parts), len(observed))))
        self.assertEqual(result['message_id'], len(observed))

    def test_invalid_context_is_refused_before_any_transport(self):
        cases = []
        bad = copy.deepcopy(self.context); bad['packets']['A'] += 'tamper'; cases.append(bad)
        bad = copy.deepcopy(self.context); del bad['packets']['B']; cases.append(bad)
        bad = copy.deepcopy(self.context); bad['manifest'] += '\n'; cases.append(bad)
        bad = copy.deepcopy(self.context); bad['packets']['C'] = 'extra'; cases.append(bad)
        bad = copy.deepcopy(self.context); bad['version'] = True; cases.append(bad)
        for bad in cases:
            with self.subTest(context=bad.keys()), self.assertRaises(tg.Refused): self.ask(bad)
        with self.assertRaises(tg.Refused):
            self.bridge.ask(self.key, self.question+' changed', context=self.context)
        self.assertEqual(self.transport.calls, [])
        self.assertEqual(self.bridge.load()['questions'], {})

    def test_partial_context_failure_never_sends_buttons_or_retries(self):
        count = 0
        def transport(method, payload):
            nonlocal count
            self.assertNotIn('reply_markup', payload)
            if payload['text'].startswith('سياق الاختيار '):
                count += 1
                if count == 2: raise OSError('ambiguous context delivery')
            return dict(message_id=90+count, chat=dict(id=123), text=payload['text'])
        self.bridge.injected_transport = transport
        with self.assertRaises(tg.Refused): self.ask()
        q = next(iter(self.bridge.load()['questions'].values()))
        self.assertEqual(q['status'], 'uncertain')
        self.assertEqual(q['context_message_ids'], [91])
        self.assertNotIn('message_id', q)
        with self.assertRaises(tg.Refused): self.ask()
        self.assertEqual(count, 2)

    def test_identical_resume_is_idempotent_and_caller_mutation_cannot_rewrite_intent(self):
        q = self.ask()
        calls = len(self.transport.calls)
        self.assertEqual(self.ask(), q)
        self.assertEqual(len(self.transport.calls), calls)
        self.context['packets']['A'] = 'mutated caller'
        stored = next(iter(self.bridge.load()['questions'].values()))
        self.assertNotEqual(stored['context'], self.context)
        with self.assertRaises(tg.Refused): self.ask()
        self.assertEqual(len(self.transport.calls), calls)

    def test_old_bare_selection_cannot_masquerade_as_delivered_context(self):
        self.bridge.ask(self.key, self.question)
        count = len(self.transport.calls)
        with self.assertRaisesRegex(tg.Refused, 'different candidate context'): self.ask()
        self.assertEqual(len(self.transport.calls), count)

    def test_generic_question_without_context_remains_compatible(self):
        q = self.bridge.ask('ordinary', 'S1 approve?')
        self.assertEqual(q['status'], 'sent')
        self.assertNotIn('context', q)
        self.assertEqual(self.bridge.ask('ordinary', 'S1 approve?'), q)

    def test_loader_rejects_changed_or_symlinked_candidate(self):
        path = self.candidates/'owner-A.md'
        path.write_text('tamper')
        with self.assertRaisesRegex(ValueError, 'candidate digest'): context_api.load(self.candidates, 'S1')
        path.unlink()
        path.symlink_to(self.candidates/'owner-B.md')
        with self.assertRaisesRegex(ValueError, 'regular immutable'): context_api.load(self.candidates, 'S1')

    def test_producer_queues_exact_context_once_and_never_falls_back_after_failure(self):
        callback = Mock()
        producer = SimpleNamespace(ask_owner=callback)
        status = {}
        Producer.queue_owner(producer, self.candidates, 'S1', status)
        callback.assert_called_once_with(self.key, self.question, context=self.context)
        self.assertTrue(status['owner_question_queued'])
        Producer.queue_owner(producer, self.candidates, 'S1', status)
        self.assertEqual(callback.call_count, 1)
        status = {}
        callback.reset_mock(); callback.side_effect = ValueError('context refused')
        Producer.queue_owner(producer, self.candidates, 'S1', status)
        self.assertFalse(status['owner_question_queued'])
        self.assertEqual(status['owner_delivery_error'], 'context refused')
        callback.assert_called_once_with(self.key, self.question, context=self.context)

    def test_producer_rechecks_legacy_queued_status_and_candidate_tampering(self):
        callback = Mock()
        producer = SimpleNamespace(ask_owner=callback)
        status = dict(owner_question_queued=True)
        Producer.queue_owner(producer, self.candidates, 'S1', status)
        callback.assert_called_once_with(self.key, self.question, context=self.context)
        (self.candidates/'owner-B.md').write_text('tamper')
        Producer.queue_owner(producer, self.candidates, 'S1', status)
        self.assertFalse(status['owner_question_queued'])
        self.assertIn('candidate digest', status['owner_delivery_error'])
        self.assertEqual(callback.call_count, 1)


if __name__ == '__main__': unittest.main()
