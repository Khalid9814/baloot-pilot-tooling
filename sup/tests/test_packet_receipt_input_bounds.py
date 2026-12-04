"""Bounded packet and report reads through the packet receipt CLI."""
import errno
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import agreement_debate
import packet_receipt
from packet_receipt import encode


CAP = 1048576
PACKET = b'TASK_CODE: T\nEXPECTED_FILES: ["docs/a.md"]\n'
REPORT = dict(version=2, complete=True, blockers=[], verdict='SCOPE_OK',
              expected_files=['docs/a.md'], gaps=[], notes=[])


class PacketReceiptInputBounds(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        self.packet = self.root / 'packet.md'
        self.report = self.root / 'report.json'

    def packet_bytes(self, raw=PACKET):
        self.packet.write_bytes(raw)
        self.packet_hash = hashlib.sha256(raw).hexdigest()
        return self.packet_hash

    def install_packet_receipt(self, raw=PACKET):
        packet_hash = self.packet_bytes(raw)
        self.state.joinpath('packet-ok').mkdir(exist_ok=True)
        receipt = encode(packet_hash, raw.decode(), '2026-11-12T00:00:00Z',
                         reason='Recorded supervisor acceptance for this fixture')
        self.state.joinpath('packet-ok', packet_hash).write_bytes(receipt)

    def cli(self, command='dryrun', timeout=5):
        packet_hash = getattr(self, 'packet_hash', hashlib.sha256(PACKET).hexdigest())
        argv = [sys.executable, '-B', str(ROOT / 'packet_receipt.py'), command,
                str(self.state), packet_hash, str(self.packet)]
        if command == 'dryrun':
            argv.extend(['--report', str(self.report), '--issued-at', '2026-11-12T00:00:00Z',
                         '--reviewed-base', 'a' * 40])
        if command == 'accept':
            argv.extend(['--issued-at', '2026-11-12T00:00:00Z', '--reason',
                         'Recorded supervisor acceptance for this fixture'])
        env = dict(os.environ, BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0',
                   PYTHONDONTWRITEBYTECODE='1')
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)

    def write_valid_report(self, raw=None):
        data = json.dumps(REPORT, separators=(',', ':')).encode() if raw is None else raw
        self.report.write_bytes(data)

    def refused(self, result, message):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stderr, 'packet receipt refused: ' + message + '\n')

    def test_exact_packet_cap_is_accepted(self):
        raw = PACKET + b'WORK_BRANCH: ' + b'x' * (CAP - len(PACKET) - 14) + b'\n'
        self.packet_bytes(raw)
        self.write_valid_report()
        result = self.cli()
        self.assertEqual(len(raw), 1048576)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_packet_cap_plus_one_refuses(self):
        self.packet_bytes(PACKET + b' ' * (1048577 - len(PACKET)))
        self.refused(self.cli('check'), 'regular bounded repair record required: packet.md')

    def test_exact_report_cap_is_accepted(self):
        self.packet_bytes()
        base = json.dumps(REPORT, separators=(',', ':')).encode()
        self.write_valid_report(base + b' ' * (1048576 - len(base)))
        result = self.cli()
        self.assertEqual(self.report.stat().st_size, 1048576)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_report_cap_plus_one_refuses(self):
        self.packet_bytes()
        base = json.dumps(REPORT, separators=(',', ':')).encode()
        self.write_valid_report(base + b' ' * (1048577 - len(base)))
        self.refused(self.cli(), 'regular bounded repair record required: report.json')

    def test_check_command_bounds_packet(self):
        self.packet_bytes(PACKET + b' ' * (1048577 - len(PACKET)))
        self.refused(self.cli('check'), 'regular bounded repair record required: packet.md')

    def test_check_command_loads_existing_receipt(self):
        self.install_packet_receipt()
        result = self.cli('check')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_dryrun_command_bounds_packet(self):
        self.packet_bytes(PACKET + b' ' * (1048577 - len(PACKET)))
        self.write_valid_report()
        self.refused(self.cli(), 'regular bounded repair record required: packet.md')

    def test_accept_command_bounds_packet(self):
        self.packet_bytes(PACKET + b' ' * (1048577 - len(PACKET)))
        self.refused(self.cli('accept'), 'regular bounded repair record required: packet.md')

    def test_accept_command_returns_receipt(self):
        self.packet_bytes()
        result = self.cli('accept')
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertEqual(receipt['override']['kind'], 'supervisor-acceptance')

    def test_dryrun_command_bounds_report(self):
        self.packet_bytes()
        self.write_valid_report(b' ' * 1048577)
        self.refused(self.cli(), 'regular bounded repair record required: report.json')

    def test_packet_symlink_refuses(self):
        self.packet_bytes()
        target = self.root / 'target'
        target.write_bytes(PACKET)
        self.packet.unlink()
        self.packet.symlink_to(target)
        self.refused(self.cli('check'), f"[Errno {errno.ELOOP}] {os.strerror(errno.ELOOP)}: '{self.packet}'")

    def test_dangling_packet_symlink_refuses(self):
        self.packet_bytes()
        self.packet.unlink()
        self.packet.symlink_to(self.root / 'absent')
        self.refused(self.cli('check'), f"[Errno {errno.ELOOP}] {os.strerror(errno.ELOOP)}: '{self.packet}'")

    def test_dangling_packet_symlink_does_not_follow(self):
        self.packet_bytes()
        self.packet.unlink()
        self.packet.symlink_to(self.root / 'absent')
        result = self.cli('check')
        self.refused(result, f"[Errno {errno.ELOOP}] {os.strerror(errno.ELOOP)}: '{self.packet}'")

    def test_report_symlink_refuses(self):
        self.packet_bytes()
        target = self.root / 'target'
        target.write_text(json.dumps(REPORT))
        self.report.symlink_to(target)
        self.refused(self.cli(), f"[Errno {errno.ELOOP}] {os.strerror(errno.ELOOP)}: '{self.report}'")

    def test_dangling_report_symlink_refuses(self):
        self.packet_bytes()
        self.report.symlink_to(self.root / 'absent')
        self.refused(self.cli(), f"[Errno {errno.ELOOP}] {os.strerror(errno.ELOOP)}: '{self.report}'")

    def test_dangling_report_symlink_does_not_follow(self):
        self.packet_bytes()
        self.report.symlink_to(self.root / 'absent')
        result = self.cli()
        self.refused(result, f"[Errno {errno.ELOOP}] {os.strerror(errno.ELOOP)}: '{self.report}'")

    def test_packet_directory_refuses(self):
        self.packet_hash = hashlib.sha256(PACKET).hexdigest()
        self.packet.mkdir()
        self.refused(self.cli('check'), 'regular bounded repair record required: packet.md')

    def test_report_directory_refuses(self):
        self.packet_bytes()
        self.report.mkdir()
        self.refused(self.cli(), 'regular bounded repair record required: report.json')

    def _fifo(self, path, command):
        try:
            os.mkfifo(path)
        except (OSError, NotImplementedError) as error:
            self.skipTest(str(error))
        done = []
        thread = threading.Thread(target=lambda: done.append(self.cli(command, timeout=3)), daemon=True)
        thread.start()
        thread.join(5)
        self.assertFalse(thread.is_alive(), 'FIFO read blocked')
        self.assertEqual(len(done), 1)
        name = 'packet.md' if command == 'check' else 'report.json'
        self.refused(done[0], 'regular bounded repair record required: ' + name)

    def test_packet_fifo_refuses_without_blocking(self):
        self.packet_bytes()
        self.packet.unlink()
        self._fifo(self.packet, 'check')

    def test_packet_fifo_refuses(self):
        self.packet_bytes()
        self.packet.unlink()
        self._fifo(self.packet, 'check')

    def test_report_fifo_refuses_without_blocking(self):
        self.packet_bytes()
        self._fifo(self.report, 'dryrun')

    def test_report_fifo_refuses(self):
        self.packet_bytes()
        self._fifo(self.report, 'dryrun')

    def test_invalid_utf8_report_refuses(self):
        self.packet_bytes()
        raw = json.dumps(dict(REPORT, notes=['x' * 8 + 'PLACEHOLDERx']), separators=(',', ':')).encode()
        self.write_valid_report(raw.replace(b'PLACEHOLDER', b'\xff'))
        self.refused(self.cli(), "'utf-8' codec can't decode byte 0xff in position 123: invalid start byte")

    def test_invalid_utf8_report_errors_replace_refuses(self):
        self.packet_bytes()
        raw = json.dumps(dict(REPORT, notes=['x' * 8 + 'PLACEHOLDERx']), separators=(',', ':')).encode()
        self.write_valid_report(raw.replace(b'PLACEHOLDER', b'\xff'))
        self.refused(self.cli(), "'utf-8' codec can't decode byte 0xff in position 123: invalid start byte")

    def test_invalid_utf8_report_errors_ignore_refuses(self):
        self.packet_bytes()
        raw = json.dumps(dict(REPORT, notes=['x' * 8 + 'PLACEHOLDERx']), separators=(',', ':')).encode()
        self.write_valid_report(raw.replace(b'PLACEHOLDER', b'\xff'))
        self.refused(self.cli(), "'utf-8' codec can't decode byte 0xff in position 123: invalid start byte")

    def test_valid_utf8_report_is_accepted(self):
        self.packet_bytes()
        report = dict(REPORT, notes=['café'])
        raw = json.dumps(report, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
        self.write_valid_report(raw)
        self.assertEqual(self.cli().returncode, 0)

    def test_utf8_bom_report_keeps_json_refusal(self):
        self.packet_bytes()
        self.write_valid_report(b'\xef\xbb\xbf' + json.dumps(REPORT).encode())
        self.refused(self.cli(), 'Unexpected UTF-8 BOM (decode using utf-8-sig): line 1 column 1 (char 0)')

    def test_utf16_report_refuses(self):
        self.packet_bytes()
        self.write_valid_report(json.dumps(REPORT).encode('utf-16'))
        self.refused(self.cli(), "'utf-8' codec can't decode byte 0xff in position 0: invalid start byte")

    def test_invalid_utf8_packet_refuses(self):
        raw = PACKET + b'\xff'
        self.packet_bytes(raw)
        expected = "'utf-8' codec can't decode byte 0xff in position 43: invalid start byte"
        for command in ('check', 'dryrun', 'accept'):
            if command == 'dryrun':
                self.write_valid_report()
            self.refused(self.cli(command), expected)

    def test_invalid_utf8_packet_errors_replace_refuses(self):
        self.packet_bytes(PACKET + b'\xff')
        expected = "'utf-8' codec can't decode byte 0xff in position 43: invalid start byte"
        self.refused(self.cli('check'), expected)

    def test_invalid_utf8_packet_errors_ignore_refuses(self):
        self.packet_bytes(PACKET + b'\xff')
        expected = "'utf-8' codec can't decode byte 0xff in position 43: invalid start byte"
        self.refused(self.cli('check'), expected)

    def test_utf8_sig_packet_decode_refuses(self):
        raw = b'\xef\xbb\xbf' + PACKET
        self.packet_bytes(raw)
        captured = []
        stdout = SimpleNamespace(buffer=io.BytesIO())
        with patch.object(sys, 'argv', ['packet_receipt.py', 'accept', str(self.state),
                                        self.packet_hash, str(self.packet), '--issued-at',
                                        '2026-11-12T00:00:00Z', '--reason',
                                        'Recorded supervisor acceptance for this fixture']), \
             patch.object(sys, 'stdout', stdout), \
             patch.object(packet_receipt, 'encode', side_effect=lambda *args: captured.append(args[1]) or b'{}'):
            self.assertEqual(packet_receipt.main(), 0)
        self.assertEqual(captured, [raw.decode('utf-8')])

    def test_utf16_packet_refuses(self):
        self.packet_bytes(PACKET.decode().encode('utf-16'))
        self.refused(self.cli('check'), "'utf-8' codec can't decode byte 0xff in position 0: invalid start byte")

    def test_crlf_packet_is_accepted_and_normalized(self):
        raw = PACKET.replace(b'\n', b'\r\n')
        self.packet_bytes(raw)
        result = self.cli('accept')
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertEqual(receipt['packet_sha256'], hashlib.sha256(raw).hexdigest())
        self.assertIsNone(receipt['base'])
        normalized = []
        stdout = SimpleNamespace(buffer=io.BytesIO())
        with patch.object(sys, 'argv', ['packet_receipt.py', 'accept', str(self.state),
                                        self.packet_hash, str(self.packet), '--issued-at',
                                        '2026-11-12T00:00:00Z', '--reason',
                                        'Recorded supervisor acceptance for this fixture']), \
             patch.object(sys, 'stdout', stdout), \
             patch.object(packet_receipt, 'encode', side_effect=lambda *args: normalized.append(args[1]) or b'{}'):
            self.assertEqual(packet_receipt.main(), 0)
        self.assertEqual(normalized, [PACKET.decode()])

    def test_empty_packet_keeps_scope_refusal(self):
        self.packet_bytes(b'')
        self.refused(self.cli('accept'), 'receipt packet scope unavailable')

    def test_empty_report_keeps_json_refusal(self):
        self.packet_bytes()
        self.write_valid_report(b'')
        self.refused(self.cli(), 'Expecting value: line 1 column 1 (char 0)')

    def test_array_report_root_refuses(self):
        self.packet_bytes()
        self.write_valid_report(b'[]')
        self.refused(self.cli(), 'receipt version, packet, base or completeness mismatch')

    def test_null_report_root_refuses(self):
        self.packet_bytes()
        self.write_valid_report(b'null')
        self.refused(self.cli(), 'receipt version, packet, base or completeness mismatch')

    def test_500_level_report_json_loads(self):
        self.packet_bytes()
        self.write_valid_report(b'[' * 500 + b'0' + b']' * 500)
        self.refused(self.cli(), 'receipt version, packet, base or completeness mismatch')

    def test_30000_level_report_keeps_recursion_error(self):
        self.packet_bytes()
        self.write_valid_report(b'[' * 30000 + b'0' + b']' * 30000)
        result = self.cli()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('RecursionError', result.stderr)

    def test_100000_level_report_keeps_recursion_error(self):
        self.packet_bytes()
        self.write_valid_report(b'[' * 100000 + b'0' + b']' * 100000)
        result = self.cli()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('RecursionError', result.stderr)

    def test_100000_level_report_error_is_not_hidden(self):
        self.packet_bytes()
        self.write_valid_report(b'[' * 100000 + b'0' + b']' * 100000)
        result = self.cli()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('RecursionError', result.stderr)

    def test_growth_past_cap_refuses(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'receipt'
            path.write_bytes(b'a' * CAP)
            with patch.object(agreement_debate.os, 'read', side_effect=[b'a' * CAP, b'b']):
                with self.assertRaisesRegex(ValueError, 'exceeds 1048576 bytes'):
                    agreement_debate.capture_receipt(path)

    def test_in_place_growth_under_cap_keeps_capture_behavior(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'receipt'
            path.write_bytes(b'a')
            append_fd = os.open(path, os.O_WRONLY | os.O_APPEND)
            original_read = os.read
            calls = []

            def append_after_first_read(fd, size):
                chunk = original_read(fd, size)
                if not calls:
                    os.write(append_fd, b'b')
                    calls.append(True)
                return chunk

            try:
                with patch.object(agreement_debate.os, 'read', side_effect=append_after_first_read):
                    self.assertEqual(agreement_debate.capture_receipt(path), b'ab')
            finally:
                os.close(append_fd)

    def test_path_replacement_keeps_open_descriptor_bytes(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'receipt'
            path.write_bytes(b'old')
            original_open = agreement_debate.os.open
            def replace_after_open(*args, **kwargs):
                fd = original_open(*args, **kwargs)
                replacement = path.with_suffix('.new')
                replacement.write_bytes(b'new')
                os.replace(replacement, path)
                return fd
            with patch.object(agreement_debate.os, 'open', side_effect=replace_after_open):
                self.assertEqual(agreement_debate.capture_receipt(path), b'old')

    def test_other_open_oserror_maps_to_receipt_refusal(self):
        with patch.object(agreement_debate.os, 'open', side_effect=PermissionError):
            with self.assertRaisesRegex(ValueError, 'receipt could not be read safely'):
                agreement_debate.capture_receipt(self.packet)

    def test_missing_packet_keeps_cli_refusal(self):
        self.packet_hash = hashlib.sha256(PACKET).hexdigest()
        self.packet.unlink(missing_ok=True)
        result = self.cli('check')
        self.refused(result, f"[Errno 2] No such file or directory: '{self.packet}'")

    def test_missing_report_keeps_cli_refusal(self):
        self.packet_bytes()
        result = self.cli()
        self.refused(result, f"[Errno 2] No such file or directory: '{self.report}'")

    def test_duplicate_json_keys_still_refuse(self):
        self.packet_bytes()
        self.write_valid_report(b'{"version":2,"version":2}')
        self.refused(self.cli(), 'duplicate JSON key: version')

    def test_nonfinite_report_constant_still_refuses(self):
        self.packet_bytes()
        raw = (b'{"version":2,"complete":true,"blockers":[],"verdict":"SCOPE_OK",'
               b'"expected_files":["docs/a.md"],"gaps":[],"notes":[NaN]}')
        self.write_valid_report(raw)
        self.refused(self.cli(), 'non-JSON constant: NaN')

    def test_packet_identity_still_refuses(self):
        packet_hash = self.packet_bytes()
        self.state.joinpath('packet-ok').mkdir()
        receipt = encode('f' * 64, PACKET.decode(), '2026-11-12T00:00:00Z',
                         reason='Recorded supervisor acceptance for this fixture')
        self.state.joinpath('packet-ok', packet_hash).write_bytes(receipt)
        self.refused(self.cli('check'), 'receipt version, packet, base or completeness mismatch')

    def test_report_identity_still_refuses(self):
        self.packet_bytes()
        self.write_valid_report(json.dumps(dict(REPORT, expected_files=['docs/b.md'])).encode())
        self.refused(self.cli(), 'reviewed report identity, scope or verdict mismatch')

    def test_packet_scope_validation_still_refuses(self):
        self.packet_bytes(b'no packet scope')
        self.write_valid_report()
        self.refused(self.cli('dryrun'), 'receipt packet scope unavailable')


if __name__ == '__main__':
    unittest.main()
