"""Durable atomic publication of isolation audit receipts."""
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sup.tests.test_isolation import PublicationFlowTests
from isolation_audit import seal
from pr_lifecycle import save


class ReceiptPublicationTests(PublicationFlowTests):
    def test_main_receipt_hidden_until_atomic_replace(self):
        original_replace = os.replace
        seen = []

        def replace(source, target):
            target = os.fspath(target)
            if target.endswith('/receipt.json'):
                self.assertFalse(os.path.exists(target))
                payload = open(source, 'rb').read()
                receipt = json.loads(payload)
                self.assertEqual(payload, (json.dumps(receipt, indent=2) + '\n').encode())
                seen.append('replace')
            return original_replace(source, target)

        with patch('pr_lifecycle.os.replace', side_effect=replace):
            rc, answer, _, receipt = self.invoke([0])
        self.assertEqual(rc, 0)
        self.assertEqual(answer, 'verified fixture answer')
        self.assertTrue(receipt['launcher_complete'])
        self.assertEqual(seen, ['replace'])

    def test_published_receipt_has_private_mode(self):
        import isolate

        original_seal = isolate.seal
        seen = []

        def seal_and_check(directory, *args):
            receipt = original_seal(directory, *args)
            target = Path(directory) / 'receipt.json'
            self.assertEqual(stat.S_IMODE(os.stat(target).st_mode), 0o600)
            seen.append('private_mode')
            return receipt

        with patch.object(isolate, 'seal', side_effect=seal_and_check):
            rc, _, _, _ = self.invoke([0])
        self.assertEqual(rc, 0)
        self.assertEqual(seen, ['private_mode'])

    def test_stray_receipt_temporary_fails_closed(self):
        import isolate
        from isolation_audit import verify

        original_verify = verify
        planted = []

        def verify_with_stray(directory):
            if not planted:
                (Path(directory) / '.receipt.jsonabc123').write_text('stray')
                planted.append(True)
            try:
                return original_verify(directory)
            except ValueError as error:
                self.assertEqual(str(error), 'evidence inventory differs')
                raise

        with patch.object(isolate, 'verify', side_effect=verify_with_stray):
            rc, _, _, receipt = self.invoke([0])
        self.assertEqual(rc, 125)
        self.assertEqual(planted, [True])
        self.assertEqual(
            receipt['refusals'],
            [dict(name='.receipt.jsonabc123', reason='unknown_name')],
        )

    def test_main_receipt_fsync_order(self):
        original_fsync = os.fsync
        original_replace = os.replace
        events = []

        def fsync(fd):
            info = os.fstat(fd)
            if stat.S_ISDIR(info.st_mode):
                events.append('directory_fsync')
            else:
                events.append('file_fsync')
            return original_fsync(fd)

        def replace(source, target):
            if os.fspath(target).endswith('/receipt.json'):
                events.append('replace')
            return original_replace(source, target)

        with patch('pr_lifecycle.os.fsync', side_effect=fsync), \
                patch('pr_lifecycle.os.replace', side_effect=replace):
            self.invoke([0])
        receipt_events = [event for event in events if event in
                          ('file_fsync', 'replace', 'directory_fsync')]
        self.assertEqual(receipt_events, ['file_fsync', 'replace', 'directory_fsync'])

    def test_main_one_shot_publication_fault_records_reason(self):
        original_fsync = os.fsync
        failed = False

        def fsync(fd):
            nonlocal failed
            if not failed and not stat.S_ISDIR(os.fstat(fd).st_mode):
                failed = True
                raise OSError('injected receipt file fsync failure')
            return original_fsync(fd)

        with patch('pr_lifecycle.os.fsync', side_effect=fsync):
            rc, _, _, receipt = self.invoke([0])
        self.assertEqual(rc, 125)
        self.assertEqual(receipt['exit_code'], 125)
        self.assertEqual(receipt['reason'], 'injected receipt file fsync failure')

    def test_publication_failure_removes_temporary_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            target = directory / 'receipt.json'
            with patch('pr_lifecycle.os.replace', side_effect=OSError('replace failed')):
                with self.assertRaisesRegex(OSError, '^replace failed$'):
                    save(target, '{}\n', text=True, durable=True)
            self.assertFalse(target.exists())
            self.assertEqual(list(directory.iterdir()), [])

    def test_persistent_publication_faults_escape_with_exact_errors(self):
        original_fsync = os.fsync
        original_replace = os.replace
        for boundary, expected in (
                ('file_fsync', 'file fsync failed'),
                ('replace', 'replace failed'),
                ('directory_fsync', 'directory fsync failed')):
            with self.subTest(boundary=boundary), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp)
                target = directory / 'receipt.json'

                def fsync(fd):
                    is_directory = stat.S_ISDIR(os.fstat(fd).st_mode)
                    if boundary == 'directory_fsync' and is_directory:
                        raise OSError(expected)
                    if boundary == 'file_fsync' and not is_directory:
                        raise OSError(expected)
                    return original_fsync(fd)

                def replace(source, destination):
                    if boundary == 'replace':
                        raise OSError(expected)
                    return original_replace(source, destination)

                with patch('pr_lifecycle.os.fsync', side_effect=fsync), \
                        patch('pr_lifecycle.os.replace', side_effect=replace):
                    with self.assertRaises(OSError) as caught:
                        seal(directory, {}, 'fixture', 'prove', 0, True)
                self.assertEqual(str(caught.exception), expected)
                self.assertEqual(list(directory.iterdir()),
                                 [target] if boundary == 'directory_fsync' else [])


if __name__ == '__main__':
    unittest.main()
