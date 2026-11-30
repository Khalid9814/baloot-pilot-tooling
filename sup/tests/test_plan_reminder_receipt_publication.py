"""Reminder receipts are atomically and durably published through real files."""
import importlib.util
import io
import hashlib
import json
import os
import stat
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from plan_locks import Locks


def consumer_module():
    spec = importlib.util.spec_from_file_location('plan_reminders', SUP / 'plan-reminders.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ReceiptPublication(unittest.TestCase):
    def fixture(self, root):
        locks = Locks(root / 'locks', 100000, [], lambda number: 'BLOCKED', lambda slice_id: True)
        locks.acquire('S', ['module'])
        locks.bind('S', 7)
        locks.now += 86401
        locks.recover()
        reminder = next(locks.root.glob('*.reminder'))
        receipt = reminder.with_suffix('.published')
        return locks, reminder, receipt

    def run_cli(self, module, locks, state, pages=None, post=None, wake=None):
        with patch.object(module, 'pages', side_effect=pages or (lambda endpoint: [])), \
             patch.object(module, 'run', side_effect=post or (lambda args: 'https://fixture/comment')), \
             patch.object(module.subprocess, 'run', side_effect=wake or
                          (lambda args, **kwargs: subprocess.CompletedProcess(args, 0))), \
             patch.object(sys, 'argv', ['plan-reminders.py', '--locks', str(locks.root),
                                       '--state', str(state)]):
            return module.main()

    def assert_no_temps(self, receipt):
        self.assertEqual(list(receipt.parent.glob('.' + receipt.name + '*')), [])

    def test_each_receipt_transition_fsyncs_file_and_parent(self):
        module = consumer_module()
        for status in ('queued', 'delivered', 'failed', 'normalized', 'woken'):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                locks, reminder, receipt = self.fixture(root)
                token = 'PILOT-LOCK-REMINDER:' + hashlib.sha256(reminder.read_bytes()).hexdigest()
                receipt.write_text(json.dumps(dict(token=token, delivery_status='failed',
                                                   woken=False)) + '\n')
                if status in ('failed', 'normalized', 'woken'):
                    row = dict(token=token, url='https://fixture/legacy', woken=False)
                    if status == 'failed':
                        row['delivery_status'] = 'failed'
                    if status == 'woken':
                        row.update(url='https://fixture/posted', delivery_status='delivered')
                    receipt.write_text(json.dumps(row) + '\n')
                calls = []
                real_fsync, real_replace = os.fsync, os.replace
                def observe_fsync(fd):
                    calls.append(('fsync', os.fstat(fd).st_mode))
                    return real_fsync(fd)
                def observe_replace(source, destination):
                    self.assertEqual(Path(source).parent, receipt.parent)
                    self.assertTrue(Path(source).name.startswith('.' + receipt.name))
                    self.assertTrue(receipt.exists())
                    json.loads(receipt.read_text())
                    calls.append(('replace', None))
                    return real_replace(source, destination)
                pages = (lambda endpoint: [])
                post = (lambda args: 'https://fixture/comment')
                if status in ('queued', 'failed'):
                    post = lambda args: (_ for _ in ()).throw(subprocess.CalledProcessError(1, args))
                if status == 'normalized':
                    pages = lambda endpoint: self.fail('legacy url must skip lookup')
                with patch.object(module, 'pages', side_effect=pages), \
                     patch.object(module, 'run', side_effect=post), \
                     patch.object(module.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)), \
                     patch.object(module, 'save', wraps=module.save) as saved, \
                     patch.object(os, 'fsync', side_effect=observe_fsync), \
                     patch.object(os, 'replace', side_effect=observe_replace):
                    if status in ('queued', 'failed'):
                        with self.assertRaises(subprocess.CalledProcessError):
                            module.deliver(locks.root, root / 'state')
                    else:
                        module.deliver(locks.root, root / 'state')
                self.assertEqual(saved.call_count, {'queued': 2, 'delivered': 3, 'failed': 2,
                                                    'normalized': 2, 'woken': 2}[status])
                self.assertTrue(all(call.kwargs == {'text': True, 'durable': True}
                                    for call in saved.call_args_list))
                self.assertEqual([kind for kind, _ in calls].count('replace'), saved.call_count)
                self.assertGreaterEqual([kind for kind, _ in calls].count('fsync'), saved.call_count * 2)
                result = json.loads(receipt.read_text())
                if status == 'queued':
                    self.assertEqual(result['delivery_status'], 'failed')
                if status == 'failed':
                    self.assertEqual(result['delivery_status'], 'failed')
                if status == 'normalized':
                    self.assertEqual(result['delivery_status'], 'delivered')
                if status == 'woken':
                    self.assertTrue(result['woken'])
                self.assertEqual(stat.S_IMODE(receipt.stat().st_mode), 0o600)
                self.assert_no_temps(receipt)

    def test_queued_receipt_is_durable_and_atomic(self):
        self.assert_transition_failure('queued')

    def test_delivered_receipt_is_durable_and_atomic(self):
        self.assert_transition_failure('delivered')

    def test_legacy_receipt_normalization_is_durable(self):
        self.assert_transition_failure('normalized')

    def test_woken_receipt_is_durable_and_atomic(self):
        self.assert_transition_failure('woken')

    def assert_transition_failure(self, transition):
        module = consumer_module()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            locks, reminder, receipt = self.fixture(root)
            prior = {'token': 'prior', 'delivery_status': 'failed', 'woken': False}
            token = 'PILOT-LOCK-REMINDER:' + hashlib.sha256(reminder.read_bytes()).hexdigest()
            if transition == 'queued':
                prior = dict(token=token, delivery_status='queued', woken=False)
            if transition == 'normalized':
                prior = dict(token=token, url='https://fixture/legacy', woken=False)
            if transition == 'woken':
                prior = dict(token=token, url='https://fixture/posted', woken=False,
                             delivery_status='delivered')
            receipt.write_text(json.dumps(prior) + '\n')
            previous = receipt.read_bytes()
            real_replace = os.replace
            replacements = []
            fail_at = 2 if transition in ('queued', 'delivered') else 1
            def fail_replace(source, destination):
                if Path(destination) == receipt:
                    replacements.append(destination)
                    if len(replacements) == fail_at:
                        raise OSError('injected replace error')
                return real_replace(source, destination)
            post_error = OSError('injected replace error') if transition == 'queued' else None
            with patch.object(module, 'pages', return_value=[]), \
                 patch.object(module, 'run', side_effect=post_error,
                               return_value='https://fixture/posted'), \
                 patch.object(module.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)), \
                 patch.object(os, 'replace', side_effect=fail_replace), \
                 patch.object(sys, 'argv', ['plan-reminders.py', '--locks', str(locks.root),
                                           '--state', str(root / 'state')]), \
                 patch('sys.stderr', new_callable=io.StringIO) as stderr:
                result = module.main()
            self.assertEqual(result, 1)
            self.assertEqual(stderr.getvalue(), 'lock reminder refused: injected replace error\n')
            if transition == 'delivered':
                self.assertEqual(receipt.read_bytes(), json.dumps(dict(
                    token=token, url='https://fixture/posted', woken=False,
                    delivery_status='failed')).encode() + b'\n')
            else:
                self.assertEqual(receipt.read_bytes(), previous)
            self.assert_no_temps(receipt)

    def test_woken_receipt_contains_woken_true(self):
        module = consumer_module()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            locks, reminder, receipt = self.fixture(root)
            self.run_cli(module, locks, root / 'state')
            self.assertTrue(json.loads(receipt.read_text())['woken'])

    def test_failed_receipt_uses_durable_publication(self):
        module = consumer_module()
        for fault in ('replace', 'fsync'):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                locks, reminder, receipt = self.fixture(root)
                previous = dict(token='prior', url='https://fixture/prior', woken=False,
                                delivery_status='failed')
                receipt.write_text(json.dumps(previous) + '\n')
                previous_bytes = receipt.read_bytes()
                original = subprocess.CalledProcessError(1, ['gh'])
                with patch.object(module, 'pages', side_effect=original):
                    if fault == 'replace':
                        with patch.object(os, 'replace', side_effect=OSError('persistent replace error')):
                            with self.assertRaises(subprocess.CalledProcessError) as caught:
                                module.deliver(locks.root, root / 'state')
                    else:
                        with patch.object(os, 'fsync', side_effect=OSError('persistent fsync error')):
                            with self.assertRaises(subprocess.CalledProcessError) as caught:
                                module.deliver(locks.root, root / 'state')
                self.assertIs(caught.exception, original)
                self.assertEqual(receipt.read_bytes(), previous_bytes)
                self.assert_no_temps(receipt)



if __name__ == '__main__':
    unittest.main()
