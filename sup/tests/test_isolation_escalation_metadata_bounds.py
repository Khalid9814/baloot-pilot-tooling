"""Bounds and decoding rules for isolation escalation metadata."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SUP = ROOT/'sup'
sys.path.insert(0, str(SUP))
import isolation_escalations as escalation
from sup.tests.test_isolation_escalations import NEW, REASON


class IsolationEscalationMetadataBounds(unittest.TestCase):
    def setUp(self):
        from sup.tests.test_isolation_escalations import IsolationEscalations
        self.fixture = IsolationEscalations('test_unproven_refusal_kept')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.state = self.fixture.state
        self.path = self.fixture.path
        self.directory = self.state/'isolation'/self.path.name.removeprefix('ESCALATE-isolation-')

    def warning(self, error):
        alerts = escalation.reconcile(self.state, 1794528000)
        self.assertEqual(alerts, {'isolation-escalation-proof': ('WARN',
            f'isolation escalation kept open: {self.path.name}: {error}')})
        self.assertTrue(self.path.exists())
        self.assertFalse(list(self.state.glob(self.path.name+'.handled-*')))
        self.assertFalse((self.state.parent/'baloot-log.txt').exists())

    def later(self):
        return self.fixture.later()

    def replace_bytes(self, path, value):
        path.write_bytes(value)

    def metadata_path(self, name):
        return self.directory/name

    def mutate_text(self, path, operation):
        value = json.loads(path.read_text())
        operation(value)
        path.write_text(json.dumps(value, ensure_ascii=False))

    def bounded_probe(self, operation, *paths):
        script = '''import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1] + "/sup")
import isolation_escalations as escalation
operation = sys.argv[2]
try:
    if operation == "sealed":
        escalation.sealed_config(Path(sys.argv[3]))
    else:
        result = escalation.resolution(Path(sys.argv[3]), Path(sys.argv[4]))
        print(result)
except Exception as error:
    print(f"{type(error).__name__}: {error}")
'''
        result = subprocess.run(
            [sys.executable, '-B', '-c', script, str(ROOT), operation, *map(str, paths)],
            capture_output=True, text=True, timeout=2)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_receipt_exact_cap_supersedes(self):
        self.later()
        path = self.metadata_path('receipt.json')
        data = path.read_bytes()
        path.write_bytes(data+b' '* (524288-len(data)))
        self.assertEqual(escalation.reconcile(self.state, 1794528000), {})
        self.assertFalse(self.path.exists())

    def test_receipt_cap_plus_one_keeps_open(self):
        path = self.metadata_path('receipt.json')
        path.write_bytes(path.read_bytes()+b' '*524289)
        self.warning('ValueError: isolation artifact exceeds byte limit')

    def test_receipt_symlink_keeps_open(self):
        path = self.metadata_path('receipt.json')
        saved = path.read_bytes()
        path.unlink()
        target = self.state/'receipt-target'
        target.write_bytes(saved)
        path.symlink_to(target)
        self.warning('OSError: [Errno 40] Too many levels of symbolic links: \'receipt.json\'')

    def test_receipt_dangling_symlink_keeps_open(self):
        path = self.metadata_path('receipt.json')
        path.unlink()
        path.symlink_to(self.state/'missing')
        self.warning('OSError: [Errno 40] Too many levels of symbolic links: \'receipt.json\'')

    def test_receipt_directory_keeps_open(self):
        path = self.metadata_path('receipt.json')
        path.unlink()
        path.mkdir()
        self.warning('ValueError: isolation artifact is not a regular file')

    def test_receipt_peerless_fifo_returns_within_deadline(self):
        path = self.metadata_path('receipt.json')
        path.unlink()
        os.mkfifo(path)
        self.assertEqual(self.bounded_probe('sealed', self.directory),
                         'ValueError: isolation artifact is not a regular file\n')
        self.assertTrue(self.path.exists())

    def test_receipt_invalid_utf8_inside_valid_object_keeps_open(self):
        path = self.metadata_path('receipt.json')
        data = path.read_bytes().replace(b'prove', b'prov\xff', 1)
        path.write_bytes(data)
        error = "UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff in position 78: invalid start byte"
        self.warning(error)

    def test_receipt_valid_utf8_twin_supersedes(self):
        self.later()
        receipt = json.loads(self.metadata_path('receipt.json').read_text())
        receipt['reason'] = REASON+' é'
        receipt_bytes = json.dumps(receipt, ensure_ascii=False).encode('utf-8')
        self.metadata_path('receipt.json').write_bytes(receipt_bytes)
        note_bytes = ('Isolation failed closed; no unsandboxed retry.\n'+REASON+' é\n').encode('utf-8')
        self.path.write_bytes(note_bytes)
        self.assertIn('é'.encode('utf-8'), receipt_bytes)
        self.assertIn('é'.encode('utf-8'), note_bytes)
        self.assertEqual(escalation.reconcile(self.state, 1794528000), {})
        self.assertFalse(self.path.exists())

    def test_receipt_utf16_keeps_open(self):
        path = self.metadata_path('receipt.json')
        path.write_bytes(path.read_text().encode('utf-16'))
        self.warning("UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff in position 0: invalid start byte")

    def test_receipt_array_root_keeps_open(self):
        self.metadata_path('receipt.json').write_text('[1]')
        self.warning('ValueError: unbound isolation evidence')

    def test_receipt_null_root_keeps_open(self):
        self.metadata_path('receipt.json').write_text('null')
        self.warning('ValueError: unbound isolation evidence')

    def test_receipt_absent_keeps_open(self):
        self.metadata_path('receipt.json').unlink()
        self.warning("FileNotFoundError: [Errno 2] No such file or directory: 'receipt.json'")

    def test_receipt_100000_depth_inside_object_keeps_open(self):
        self.metadata_path('receipt.json').write_text('{"x":'+ '['*100000+'0'+']'*100000+'}')
        self.warning('ValueError: JSON evidence nesting limit exceeded')

    def test_config_exact_cap_reverifies(self):
        self.fixture.evidence(self.directory.name, self.fixture.config)
        path = self.metadata_path('config.json')
        data = path.read_bytes()
        path.write_bytes(data+b' '* (1048576-len(data)))
        config = json.loads(path.read_text())
        from isolation_audit import seal
        seal(self.directory, config, self.directory.name, 'prove', 0, True)
        self.assertEqual(escalation.reconcile(self.state, 1794528000), {})
        self.assertFalse(self.path.exists())

    def test_config_cap_plus_one_keeps_open(self):
        path = self.metadata_path('config.json')
        path.write_bytes(path.read_bytes()+b' '*1048577)
        self.warning('ValueError: isolation artifact exceeds byte limit')

    def test_config_symlink_keeps_open(self):
        self._config_link(False)

    def test_config_dangling_symlink_keeps_open(self):
        self._config_link(True)

    def _config_link(self, dangling):
        path = self.metadata_path('config.json')
        saved = path.read_bytes()
        path.unlink()
        target = self.state/'missing' if dangling else self.state/'config-target'
        if not dangling:
            target.write_bytes(saved)
        path.symlink_to(target)
        self.warning("OSError: [Errno 40] Too many levels of symbolic links: 'config.json'")

    def test_config_directory_keeps_open(self):
        path = self.metadata_path('config.json')
        path.unlink()
        path.mkdir()
        self.warning('ValueError: isolation artifact is not a regular file')

    def test_config_peerless_fifo_returns_within_deadline(self):
        path = self.metadata_path('config.json')
        path.unlink()
        os.mkfifo(path)
        self.assertEqual(self.bounded_probe('sealed', self.directory),
                         'ValueError: isolation artifact is not a regular file\n')
        self.assertTrue(self.path.exists())

    def test_config_invalid_utf8_inside_valid_object_keeps_open(self):
        path = self.metadata_path('config.json')
        path.write_bytes(path.read_bytes().replace(b'Codex', b'Cod\xffx', 1))
        self.warning("UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff in position 46: invalid start byte")

    def test_config_valid_utf8_twin_reverifies(self):
        config = dict(self.fixture.config, note='é')
        directory = self.fixture.evidence(
            self.fixture.path.name.removeprefix('ESCALATE-isolation-'), config)
        config_bytes = json.dumps(config, ensure_ascii=False).encode('utf-8')
        (directory/'config.json').write_bytes(config_bytes)
        from isolation_audit import seal
        seal(directory, config, directory.name, 'prove', 0, True)
        self.assertIn('é'.encode('utf-8'), config_bytes)
        self.assertEqual(escalation.reconcile(self.state, 1794528000), {})

    def test_config_utf16_keeps_open(self):
        path = self.metadata_path('config.json')
        path.write_bytes(path.read_text().encode('utf-16'))
        self.warning("UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff in position 0: invalid start byte")

    def test_config_array_root_keeps_open(self):
        self.metadata_path('config.json').write_text('[1]')
        self.warning('ValueError: unbound isolation evidence')

    def test_config_null_root_keeps_open(self):
        self.metadata_path('config.json').write_text('null')
        self.warning('ValueError: unbound isolation evidence')

    def test_config_absent_keeps_open(self):
        self.metadata_path('config.json').unlink()
        self.warning("FileNotFoundError: [Errno 2] No such file or directory: 'config.json'")

    def test_config_100000_depth_inside_object_keeps_open(self):
        self.metadata_path('config.json').write_text('{"x":'+ '['*100000+'0'+']'*100000+'}')
        self.warning('ValueError: JSON evidence nesting limit exceeded')

    def test_nonobject_receipt_precedes_missing_config(self):
        self.metadata_path('receipt.json').write_text('[1]')
        self.metadata_path('config.json').unlink()
        self.warning('ValueError: unbound isolation evidence')

    def test_candidate_exact_cap_supersedes(self):
        candidate = self.later()
        path = candidate/'config.json'
        data = path.read_bytes()
        path.write_bytes(data+b' '*(1048576-len(data)))
        from isolation_audit import seal
        seal(candidate, json.loads(path.read_text()), candidate.name, 'prove', 0, True)
        self.assertEqual(escalation.resolution(self.state, self.path)[0], 'superseded')

    def test_candidate_valid_utf8_twin_supersedes(self):
        from isolation_audit import access_events, seal, sha
        config = dict(self.fixture.config, note='é', sources={
            'isolation_audit.py': sha(SUP/'isolation_audit.py')})
        candidate = self.fixture.evidence(NEW, config)
        candidate_config = dict(config, run_id=NEW)
        config_bytes = json.dumps(candidate_config, ensure_ascii=False).encode('utf-8')
        (candidate/'config.json').write_bytes(config_bytes)
        events, complete = access_events(candidate, candidate_config, 'prove')
        (candidate/'access.json').write_text(json.dumps(events), encoding='utf-8')
        seal(candidate, candidate_config, NEW, 'prove', 0, complete)
        self.assertIn('é'.encode('utf-8'), config_bytes)
        self.assertEqual(escalation.resolution(self.state, self.path)[0], 'superseded')

    def test_candidate_peerless_fifo_is_skipped_within_deadline(self):
        candidate = self.later()
        (candidate/'config.json').unlink()
        os.mkfifo(candidate/'config.json')
        self.assertEqual(self.bounded_probe('resolution', self.state, self.path), 'None\n')

    def test_candidate_100000_depth_is_skipped_cleanly(self):
        candidate = self.later()
        (candidate/'config.json').write_text('{"x":'+ '['*100000+'0'+']'*100000+'}')
        self.assertIsNone(escalation.resolution(self.state, self.path))

    def test_candidate_2000_depth_is_parsed_and_skipped(self):
        candidate = self.later()
        (candidate/'config.json').write_text('{"x":'+ '['*2000+'0'+']'*2000+'}')
        self.assertIsNone(escalation.resolution(self.state, self.path))

    def test_candidate_invalid_forms_are_skipped(self):
        for form in ('cap', 'symlink', 'dangling', 'utf8', 'utf16', 'array', 'null', 'directory'):
            with self.subTest(form=form):
                self._candidate_invalid(form)

    def _candidate_invalid(self, form):
        candidate_path = self.state/'isolation'/NEW
        old_config = candidate_path/'config.json'
        if old_config.is_symlink():
            old_config.unlink()
        elif old_config.is_dir():
            old_config.rmdir()
        candidate = self.later()
        path = candidate/'config.json'
        if form == 'cap':
            path.write_bytes(path.read_bytes()+b' '*1048577)
        elif form in ('symlink', 'dangling'):
            value = path.read_bytes()
            path.unlink()
            target = candidate/'target'
            if form == 'symlink':
                target.write_bytes(value)
            path.symlink_to(target)
        elif form == 'directory':
            path.unlink()
            path.mkdir()
        elif form == 'utf8':
            path.write_bytes(b'{"x":"\xff"}')
        elif form == 'utf16':
            path.write_bytes('{"x":1}'.encode('utf-16'))
        else:
            path.write_text('[1]' if form == 'array' else 'null')
        self.assertIsNone(escalation.resolution(self.state, self.path))
        self.assertTrue(self.path.exists())

    def test_candidate_missing_config_is_skipped(self):
        candidate = self.later()
        (candidate/'config.json').unlink()
        self.assertIsNone(escalation.resolution(self.state, self.path))

    def test_note_exact_cap_supersedes(self):
        self.later()
        reason = 'r'*(65536-len('Isolation failed closed; no unsandboxed retry.\n')-1)
        receipt_path = self.metadata_path('receipt.json')
        receipt = json.loads(receipt_path.read_text())
        receipt['reason'] = reason
        receipt_path.write_text(json.dumps(receipt))
        self.path.write_text('Isolation failed closed; no unsandboxed retry.\n'+reason+'\n')
        self.assertEqual(len(self.path.read_bytes()), 65536)
        self.assertEqual(escalation.resolution(self.state, self.path)[0], 'superseded')

    def test_note_cap_plus_one_keeps_open(self):
        self.path.write_bytes(b'x'*65537)
        self.warning('ValueError: isolation artifact exceeds byte limit')

    def test_note_symlink_stays_open_silently(self):
        self._note_symlink(False)

    def test_note_dangling_symlink_stays_open_silently(self):
        self._note_symlink(True)

    def _note_symlink(self, dangling):
        value = self.path.read_bytes()
        self.path.unlink()
        target = self.state/'absent' if dangling else self.state/'note-target'
        if not dangling:
            target.write_bytes(value)
        self.path.symlink_to(target)
        self.assertEqual(escalation.reconcile(self.state, 1794528000), {})
        handled = list(self.state.glob(self.path.name+'.handled-*'))
        if handled:
            handled[0].rename(self.path)
        self.assertTrue(self.path.is_symlink())
        self.assertFalse((self.state.parent/'baloot-log.txt').exists())

    def test_note_directory_keeps_open(self):
        self.path.unlink()
        self.path.mkdir()
        self.warning('ValueError: isolation artifact is not a regular file')

    def test_note_peerless_fifo_returns_within_deadline(self):
        self.path.unlink()
        os.mkfifo(self.path)
        self.assertEqual(self.bounded_probe('resolution', self.state, self.path),
                         'ValueError: isolation artifact is not a regular file\n')
        self.assertTrue(self.path.exists())

    def test_note_missing_after_enumeration_warns(self):
        with patch.object(escalation, 'escalation_bytes', side_effect=FileNotFoundError(2, 'missing', self.path.name)):
            self.warning(f"FileNotFoundError: [Errno 2] missing: '{self.path.name}'")

    def test_note_unreadable_oserror_warns(self):
        with patch.object(escalation, 'escalation_bytes', side_effect=OSError('denied')):
            self.warning('OSError: denied')

    def test_mismatched_note_with_later_run_stays_open(self):
        self.later()
        self.path.write_text('wrong\n')
        self.later()
        self.assertIsNone(escalation.resolution(self.state, self.path))
        self.assertTrue(self.path.exists())
        self.assertFalse((self.state.parent/'baloot-log.txt').exists())

    def test_note_invalid_utf8_with_reason_warns(self):
        self.path.write_bytes(b'\xff')
        self.warning("UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff in position 0: invalid start byte")

    def test_note_valid_utf8_twin_supersedes(self):
        self.later()
        receipt = json.loads(self.metadata_path('receipt.json').read_text())
        receipt['reason'] = REASON+' é'
        receipt_bytes = json.dumps(receipt, ensure_ascii=False).encode('utf-8')
        self.metadata_path('receipt.json').write_bytes(receipt_bytes)
        note_bytes = ('Isolation failed closed; no unsandboxed retry.\n'+REASON+' é\n').encode('utf-8')
        self.path.write_bytes(note_bytes)
        self.assertIn('é'.encode('utf-8'), receipt_bytes)
        self.assertIn('é'.encode('utf-8'), note_bytes)
        self.assertEqual(escalation.reconcile(self.state, 1794528000), {})

    def test_note_crlf_matches(self):
        self.path.write_bytes(('Isolation failed closed; no unsandboxed retry.\r\n'+REASON+'\r\n').encode())
        self.later()
        self.assertEqual(escalation.resolution(self.state, self.path)[0], 'superseded')

    def test_verifying_original_ignores_mismatched_or_nonutf8_note(self):
        self.fixture.evidence(self.directory.name, self.fixture.config)
        for content in (b'wrong', b'\xff'):
            self.path.write_bytes(content)
            self.assertEqual(escalation.reconcile(self.state, 1794528000), {})
            handled = list(self.state.glob(self.path.name+'.handled-*'))
            if handled:
                handled[0].rename(self.path)

    def test_reverified_directory_note_keeps_open(self):
        self.fixture.evidence(self.directory.name, self.fixture.config)
        self.path.unlink()
        self.path.mkdir()
        self.warning('ValueError: isolation artifact is not a regular file')

    def test_reverified_peerless_fifo_returns_within_deadline(self):
        self.fixture.evidence(self.directory.name, self.fixture.config)
        self.path.unlink()
        os.mkfifo(self.path)
        self.assertEqual(self.bounded_probe('resolution', self.state, self.path),
                         'ValueError: isolation artifact is not a regular file\n')

    def test_recovery_cli_deep_receipt_persists_warning(self):
        self.metadata_path('receipt.json').write_text('{"x":'+ '['*100000+'0'+']'*100000+'}')
        result = subprocess.run([sys.executable, '-B', str(SUP/'health_invariants.py'), '--recover',
            '--state', str(self.state)], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0)
        report = json.loads((self.state/'health-recovery.json').read_text())
        expected = f'isolation escalation kept open: {self.path.name}: '
        expected += 'ValueError: JSON evidence nesting limit exceeded'
        self.assertEqual(report['alerts']['isolation-escalation-proof'], ['WARN', expected])

    def test_recovery_cli_peerless_fifo_receipt_returns_within_deadline(self):
        path = self.metadata_path('receipt.json')
        path.unlink()
        os.mkfifo(path)
        result = subprocess.run([sys.executable, '-B', str(SUP/'health_invariants.py'), '--recover',
            '--state', str(self.state)], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0)
        self.assertTrue(self.path.exists())
