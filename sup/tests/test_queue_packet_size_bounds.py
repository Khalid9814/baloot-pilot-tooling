"""Bounded queue inventory reads preserve claim readers and fail closed."""
import errno
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import importlib.machinery
import importlib.util
import sys

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
loader = importlib.machinery.SourceFileLoader('bounded_plan_inputs', str(SUP/'plan_inputs.py'))
spec = importlib.util.spec_from_loader(loader.name, loader)
plan_inputs = importlib.util.module_from_spec(spec)
loader.exec_module(plan_inputs)


class QueuePacketSizeBoundsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.state = self.root/'state'
        for name in ('priority-queue', 'dedicated-queue'):
            (self.state/name).mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self.tmp.cleanup()

    def packet(self, name, raw=b'EXPECTED_FILES: src/a.py\n'):
        path = self.state/'priority-queue'/name
        path.write_bytes(raw)
        return path

    def result(self, path):
        valid, bad = plan_inputs.queue_inventory(self.state)
        return valid, next((row for row in bad if row['packet'] == str(path.relative_to(self.state))), None)

    def test_packet_limit_is_1048576_literal(self):
        self.assertEqual(plan_inputs.MAX_QUEUE_PACKET_BYTES, 1048576)
        self.assertEqual(1048576 + 1, 1048577)

    def test_queue_inventory_exact_cap_is_admitted(self):
        prefix = b'EXPECTED_FILES: ["src/a.py"]\nOBJECTIVE: '
        path = self.packet('exact.md', prefix + b'x'*(1048576-len(prefix)))
        valid, bad = self.result(path)
        self.assertEqual([row[0] for row in valid], [path])
        self.assertEqual(bad, None)

    def test_queue_inventory_cap_plus_one_is_quarantined(self):
        small = self.packet('small.md')
        large = self.packet('large.md', b'EXPECTED_FILES: src/a.py\n' + b' '* (1048577-25))
        valid, bad = plan_inputs.queue_inventory(self.state)
        self.assertEqual([row[0] for row in valid], [small])
        row = next(item for item in bad if item['packet'] == 'priority-queue/large.md')
        self.assertEqual(row['reason'], 'queue packet exceeds 1048576 bytes')

    def test_missing_and_vanished_packets_keep_existing_result(self):
        valid, bad = plan_inputs.queue_inventory(self.state)
        self.assertEqual((valid, bad), ([], []))
        path = self.packet('gone.md')
        with patch.object(plan_inputs, 'queue_packet_bytes', side_effect=FileNotFoundError):
            valid, bad = plan_inputs.queue_inventory(self.state)
        self.assertEqual((valid, bad), ([], []))
        with patch.object(plan_inputs, 'queue_packet_bytes', return_value=None):
            valid, bad = plan_inputs.queue_inventory(self.state)
        self.assertEqual((valid, bad), ([], []))

    def test_queue_inventory_symlink_refuses_without_reading_target(self):
        target = self.root/'target'
        target.write_text('EXPECTED_FILES: src/a.py\n')
        path = self.state/'priority-queue'/'link.md'
        path.symlink_to(target)
        valid, bad = self.result(path)
        self.assertEqual(valid, [])
        self.assertEqual(bad['reason'], 'symlinked queue packet')

    def test_queue_inventory_dangling_symlink_refuses(self):
        path = self.state/'priority-queue'/'dangling.md'
        path.symlink_to(self.root/'missing')
        _, bad = self.result(path)
        self.assertEqual(bad['reason'], 'symlinked queue packet')

    def test_queue_inventory_directory_refuses(self):
        path = self.state/'priority-queue'/'folder.md'
        path.mkdir()
        _, bad = self.result(path)
        self.assertEqual(bad['reason'], 'queue packet is not a regular file')

    def test_queue_inventory_fifo_refuses_without_blocking(self):
        path = self.state/'priority-queue'/'pipe.md'
        os.mkfifo(path)
        result = []
        worker = threading.Thread(target=lambda: result.append(self.result(path)), daemon=True)
        worker.start()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result[0][1]['reason'], 'queue packet is not a regular file')

    def test_queue_inventory_eloop_keeps_existing_mapping(self):
        path = self.packet('eloop.md')
        with patch.object(plan_inputs, 'queue_packet_bytes', side_effect=OSError(errno.ELOOP, 'x')):
            _, bad = self.result(path)
        self.assertEqual(bad['reason'], 'symlinked queue packet')

    def test_queue_inventory_enxio_keeps_existing_mapping(self):
        path = self.packet('enxio.md')
        with patch.object(plan_inputs, 'queue_packet_bytes', side_effect=OSError(errno.ENXIO, 'x')):
            _, bad = self.result(path)
        self.assertEqual(bad['reason'], 'symlinked queue packet')

    def test_queue_inventory_other_oserror_keeps_existing_mapping(self):
        path = self.packet('other.md')
        with patch.object(plan_inputs, 'queue_packet_bytes', side_effect=OSError(errno.EIO, 'x')):
            _, bad = self.result(path)
        self.assertEqual(bad['reason'], 'queue packet could not be opened safely')

    def test_queue_inventory_growth_error_is_classified(self):
        path = self.packet('growth.md', b'x'*(1048577))
        error = ValueError('repair record exceeds byte limit')
        with patch.object(plan_inputs, 'queue_packet_bytes', side_effect=error):
            with patch.object(plan_inputs, 'queue_scope') as scope:
                _, bad = self.result(path)
        self.assertEqual(bad['reason'], 'queue packet exceeds 1048576 bytes')
        scope.assert_not_called()

    def test_queue_inventory_changed_error_is_classified(self):
        path = self.packet('changed.md')
        error = ValueError('repair record changed during read')
        with patch.object(plan_inputs, 'queue_packet_bytes', side_effect=error):
            with patch.object(plan_inputs, 'queue_scope') as scope:
                _, bad = self.result(path)
        self.assertEqual(bad['reason'], 'queue packet changed during read')
        scope.assert_not_called()

    def test_lstat_missing_after_reader_error_skips_item(self):
        path = self.packet('gone-error.md')
        real_lstat = os.lstat
        def remove_then_lstat(value):
            if Path(value) == path:
                path.unlink(missing_ok=True)
                raise FileNotFoundError(value)
            return real_lstat(value)
        with patch.object(plan_inputs, 'queue_packet_bytes', side_effect=ValueError('changed')):
            with patch.object(plan_inputs.os, 'lstat', side_effect=remove_then_lstat):
                self.assertEqual(plan_inputs.queue_inventory(self.state), ([], []))

    def test_lstat_oserror_after_reader_error_keeps_safe_open_reason(self):
        path = self.packet('lstat-error.md')
        with patch.object(plan_inputs, 'queue_packet_bytes', side_effect=ValueError('changed')):
            with patch.object(plan_inputs.os, 'lstat', side_effect=PermissionError('x')):
                _, bad = self.result(path)
        self.assertEqual(bad['reason'], 'queue packet could not be opened safely')

    def test_symlink_swap_after_reader_error_is_classified_before_regular(self):
        path = self.packet('swap.md')
        real_lstat = os.lstat
        def swap_then_lstat(value):
            if Path(value) == path:
                path.unlink()
                path.symlink_to(self.root/'missing-target')
            return real_lstat(value)
        with patch.object(plan_inputs, 'queue_packet_bytes', side_effect=ValueError('changed')):
            with patch.object(plan_inputs.os, 'lstat', side_effect=swap_then_lstat):
                _, bad = self.result(path)
        self.assertEqual(bad['reason'], 'symlinked queue packet')

    def test_changed_during_read_exact_cap_is_classified(self):
        path = self.packet('exact-changed.md', b'x'*1048576)
        with patch.object(plan_inputs, 'queue_packet_bytes', side_effect=ValueError('changed')):
            _, bad = self.result(path)
        self.assertEqual(bad['reason'], 'queue packet changed during read')

    def test_replacement_after_lstat_keeps_classification_snapshot(self):
        path = self.packet('snapshot.md', b'x'*1048577)
        real_lstat = os.lstat

        def replace_after_lstat(value):
            info = real_lstat(value)
            if Path(value) == path:
                path.unlink()
                path.write_bytes(b'EXPECTED_FILES: src/a.py\n')
            return info

        with patch.object(plan_inputs, 'queue_packet_bytes', side_effect=ValueError('changed')):
            with patch.object(plan_inputs.os, 'lstat', side_effect=replace_after_lstat):
                _, bad = self.result(path)
        self.assertEqual(bad['reason'], 'queue packet exceeds 1048576 bytes')

    def test_invalid_utf8_packet_refuses(self):
        encoded = json.dumps({'EXPECTED_FILES': 'PLACEHOLDER'}).replace(
            'PLACEHOLDER', 'src/__BAD__.py').encode().replace(b'__BAD__', b'\xff')
        path = self.packet('invalid.md', encoded)
        with patch.object(plan_inputs, 'queue_scope', wraps=plan_inputs.queue_scope) as scope:
            _, bad = self.result(path)
        self.assertEqual(bad['reason'], 'packet is not valid UTF-8')
        text = scope.call_args.args[2]
        self.assertEqual(text.encode('utf-8', errors='surrogateescape'), encoded)

    def test_valid_utf8_packet_twin_is_accepted(self):
        raw = 'EXPECTED_FILES: ["src/a.py"]\nOBJECTIVE: "café"\n'.encode('utf-8')
        path = self.packet('valid.md', raw)
        valid, bad = self.result(path)
        self.assertEqual(bad, None)
        self.assertEqual(valid[0][1], raw.decode('utf-8', errors='surrogateescape'))
        self.assertEqual(valid[0][1].encode('utf-8', errors='surrogateescape'), raw)

    def test_utf16_packet_refuses(self):
        path = self.packet('utf16.md', b'\xff\xfe' + 'EXPECTED_FILES: src/a.py\n'.encode('utf-16'))
        _, bad = self.result(path)
        self.assertEqual(bad['reason'], 'packet is not valid UTF-8')

    def test_reader_is_bounded_and_no_prefix_is_admitted(self):
        path = self.packet('large.md', b'EXPECTED_FILES: src/a.py\n' + b' '* (1048578-25))
        import repair_lifecycle.records as records
        real_read = records.read
        captured = []
        real_os_read = os.read
        def track_os_read(fd, size):
            data = real_os_read(fd, size)
            captured.append(len(data))
            return data
        def track_read(candidate, limit):
            self.assertEqual(limit, 1048576)
            return real_read(candidate, limit)
        with patch.object(records, 'read', side_effect=track_read):
            with patch.object(records.os, 'read', side_effect=track_os_read):
                with patch.object(plan_inputs, 'queue_scope', wraps=plan_inputs.queue_scope) as scope:
                    valid, bad = plan_inputs.queue_inventory(self.state)
        self.assertEqual(valid, [])
        self.assertTrue(sum(captured) <= 1048577)
        self.assertEqual(bad[0]['reason'], 'queue packet exceeds 1048576 bytes')
        scope.assert_not_called()

    def test_claim_packet_text_keeps_existing_behavior(self):
        path = self.root/'claim'
        path.write_bytes(b'claim\xff')
        self.assertEqual(plan_inputs.packet_text(path), 'claim\udcff')
        expected = [(path, 'claim\udcff', path.stat().st_mtime)]
        self.assertEqual(plan_inputs.read_texts([path, self.root/'missing']), expected)
        path.write_bytes(b'x'*1048577)
        self.assertEqual(len(plan_inputs.packet_text(path)), 1048577)


if __name__ == '__main__':
    unittest.main()
