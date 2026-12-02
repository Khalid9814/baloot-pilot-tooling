"""Bounds and validates retained action results before remedy gate use."""
import errno
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import plan_remedy
from plan_remedy_parts import retained_result
from scope_production import storage


ENTRY = SUP / 'plan_remedy.py'
HOST_GATE = 'SKIP authoritative-host remedies only'
NOT_OBJECT = retained_result.NOT_OBJECT


class RetainedResultBoundsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root / 'state'
        self.results = self.state / 'plan-next-action-results'
        self.results.mkdir(parents=True)
        self.report = self.state / 'plan-next-action.json'
        self.log = self.root / 'baloot-log.txt'

    def write_result(self, raw, saved_bytes=None, digest=None):
        path = self.results / 'result.json'
        path.write_bytes(raw)
        saved = {
            'result_path': 'plan-next-action-results/result.json',
            'result_bytes': len(raw) if saved_bytes is None else saved_bytes,
            'result_sha256': hashlib.sha256(raw).hexdigest() if digest is None else digest,
            'details': {},
        }
        self.report.write_text(json.dumps(saved))
        return path

    def read_retained(self):
        saved = json.loads(self.report.read_text())
        return retained_result.read_retained_result(
            self.state, saved['result_path'], saved)

    def invoke(self, selection='NO_TASK', rc=1, cap=None):
        self.log.unlink(missing_ok=True)
        env = dict(os.environ)
        env.pop('PYTHONPATH', None)
        env.update(BALOOT_LOG=str(self.log), BALOOT_HOST='sknana', BALOOT2_SHADOW='1')
        args = [sys.executable, str(ENTRY), '--report', str(self.report), '--selection', selection,
                '--chooser-rc', str(rc), '--state', str(self.state), '--root', str(self.root)]
        if cap is None:
            proc = subprocess.run(args, env=env, capture_output=True, text=True, timeout=60)
        else:
            with patch.dict(os.environ, env), patch.object(retained_result, 'MAX_RESULT_BYTES', cap):
                proc = plan_remedy.main(args[2:])
            proc = subprocess.CompletedProcess(args, proc, '', '')
        return proc, self.log.read_text() if self.log.exists() else ''

    def assert_gate(self, result):
        proc, log = result
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(HOST_GATE, log)

    def assert_no_action(self, result):
        proc, log = result
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn(HOST_GATE, log)
        self.assertNotIn('ERROR', log)

    def assert_refusal(self, result, message):
        proc, log = result
        self.assertEqual(proc.returncode, 1, proc.stderr)
        prefix = ' [plan-remedy] unknown: ERROR '
        messages = [line.partition(prefix)[2] for line in log.splitlines() if prefix in line]
        self.assertEqual(messages, [message])
        self.assertNotIn(HOST_GATE, log)
        self.assertNotIn('Traceback', proc.stderr)

    def packet_result(self, **values):
        result = {'result': 'PACKET_REQUEST', 'packet_requests': [{'slice_id': 'X'}]}
        result.update(values)
        return json.dumps(result).encode('utf-8')

    def test_constants_are_pinned_by_literal(self):
        self.assertEqual(retained_result.MAX_RESULT_BYTES, 16777216)

    def test_exact_cap_is_accepted_and_cap_plus_one_refused(self):
        exact = self.packet_result(padding='x' * 130)
        with patch.object(retained_result, 'MAX_RESULT_BYTES', len(exact)):
            self.write_result(exact)
            self.assert_gate(self.invoke(cap=len(exact)))
            self.write_result(exact + b' ')
            self.assert_refusal(self.invoke(cap=len(exact)), retained_result.NONREGULAR)

    def test_missing_result_is_no_action(self):
        self.write_result(self.packet_result())
        (self.results / 'result.json').unlink()
        self.assertIsNone(self.read_retained())
        self.assert_no_action(self.invoke())

    def test_absent_path_errnos_return_no_action(self):
        self.write_result(self.packet_result())
        saved = json.loads(self.report.read_text())
        for error_number in (errno.ENOENT, errno.ENOTDIR, errno.EISDIR, errno.ELOOP):
            with self.subTest(error_number=error_number):
                with patch.object(
                        retained_result, 'read_regular',
                        side_effect=OSError(error_number, 'absent')):
                    self.assertIsNone(retained_result.read_retained_result(
                        self.state, saved['result_path'], saved))

    def test_not_a_directory_component_is_no_action(self):
        self.write_result(self.packet_result())
        (self.results / 'result.json').unlink()
        (self.results / 'component').write_text('x')
        self.report.write_text(json.dumps({
            'result_path': 'plan-next-action-results/component/child',
            'result_bytes': 1, 'result_sha256': hashlib.sha256(b'x').hexdigest(), 'details': {},
        }))
        self.assert_no_action(self.invoke())

    def test_directory_leaf_is_no_action(self):
        path = self.results / 'result.json'
        path.mkdir()
        self.report.write_text(json.dumps({
            'result_path': 'plan-next-action-results/result.json',
            'result_bytes': 0, 'result_sha256': hashlib.sha256(b'').hexdigest(), 'details': {},
        }))
        self.assert_no_action(self.invoke())

    def test_directory_leaf_does_not_leak_descriptors(self):
        path = self.results / 'result.json'
        path.mkdir()
        self.report.write_text(json.dumps({
            'result_path': 'plan-next-action-results/result.json',
            'result_bytes': 0, 'result_sha256': hashlib.sha256(b'').hexdigest(), 'details': {},
        }))
        before = len(os.listdir('/proc/self/fd'))
        for _ in range(4):
            self.assertEqual(plan_remedy.report_from_prep(self.report, 'NO_TASK', 1, self.state), {})
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_symlink_leaf_is_no_action(self):
        twin = self.results / 'twin.json'
        twin.write_bytes(self.packet_result())
        (self.results / 'result.json').symlink_to(twin)
        self.report.write_text(json.dumps({
            'result_path': 'plan-next-action-results/result.json',
            'result_bytes': twin.stat().st_size,
            'result_sha256': hashlib.sha256(twin.read_bytes()).hexdigest(), 'details': {},
        }))
        self.assert_no_action(self.invoke())

    def test_peerless_fifo_refuses_without_blocking(self):
        os.mkfifo(self.results / 'result.json')
        self.report.write_text(json.dumps({
            'result_path': 'plan-next-action-results/result.json',
            'result_bytes': 0, 'result_sha256': hashlib.sha256(b'').hexdigest(), 'details': {},
        }))
        self.assert_refusal(self.invoke(), retained_result.NONREGULAR)

    def test_unexpected_read_oserror_is_not_silent_no_action(self):
        self.write_result(self.packet_result())
        with patch.object(retained_result, 'read_regular', side_effect=PermissionError(13, 'denied')):
            proc, log = self.invoke(cap=retained_result.MAX_RESULT_BYTES)
        self.assertEqual(proc.returncode, 1)
        self.assertIn('[plan-remedy] unknown: ERROR [Errno 13] denied', log)
        self.assertNotIn(HOST_GATE, log)

    def test_symlinked_state_ancestor_is_allowed(self):
        alias = self.root / 'alias'
        alias.symlink_to(self.state, target_is_directory=True)
        self.write_result(self.packet_result())
        self.assert_gate(self.invoke_state_alias(alias))

    def invoke_state_alias(self, state):
        self.log.unlink(missing_ok=True)
        env = dict(os.environ)
        env.pop('PYTHONPATH', None)
        env.update(BALOOT_LOG=str(self.log), BALOOT_HOST='sknana', BALOOT2_SHADOW='1')
        proc = subprocess.run([sys.executable, str(ENTRY), '--report', str(self.report), '--selection',
                               'NO_TASK', '--chooser-rc', '1', '--state', str(state), '--root', str(self.root)],
                              env=env, capture_output=True, text=True, timeout=60)
        return proc, self.log.read_text() if self.log.exists() else ''

    def test_saved_byte_count_must_match(self):
        raw = self.packet_result()
        self.write_result(raw, saved_bytes=len(raw) + 1)
        self.assertIsNone(self.read_retained())
        self.assert_no_action(self.invoke())

    def test_saved_digest_must_match(self):
        raw = self.packet_result()
        self.write_result(raw, digest='0' * 64)
        self.assertIsNone(self.read_retained())
        self.assert_no_action(self.invoke())

    def test_utf16_encoded_result_refuses(self):
        self.write_result(json.dumps({'result': 'PACKET_REQUEST', 'packet_requests': []}).encode('utf-16'))
        self.assert_refusal(self.invoke(), NOT_OBJECT)

    def test_invalid_utf8_inside_a_json_string_refuses_but_valid_twin_passes(self):
        valid = self.packet_result(note='valid')
        self.write_result(valid)
        self.assert_gate(self.invoke())
        invalid = valid.replace(b'valid', b'\xffalid')
        self.write_result(invalid)
        self.assert_refusal(self.invoke(), NOT_OBJECT)

    def test_truncated_json_refuses(self):
        self.write_result(b'{"result":"PACKET_REQUEST"')
        self.assert_refusal(self.invoke(), NOT_OBJECT)

    def test_deeply_nested_json_refuses_without_traceback(self):
        raw = b'[' * 100000 + b'0' + b']' * 100000
        self.write_result(raw)
        self.assert_refusal(self.invoke(), NOT_OBJECT)

    def test_non_object_roots_refuse(self):
        for raw in (b'[1]', b'null'):
            with self.subTest(raw=raw):
                self.write_result(raw)
                self.assert_refusal(self.invoke(), NOT_OBJECT)

    def test_retained_slice_must_be_an_object(self):
        self.write_result(self.packet_result(slice=[]))
        self.assert_refusal(self.invoke(), 'retained action result slice must be an object')

    def test_retained_packet_requests_must_be_a_list(self):
        self.write_result(self.packet_result(packet_requests={}))
        self.assert_refusal(self.invoke(), 'retained action result packet_requests must be a list')

    def test_retained_request_rows_must_be_objects(self):
        self.write_result(self.packet_result(packet_requests=[None]))
        self.assert_refusal(self.invoke(), 'retained action result request rows must be objects')

    def test_retained_request_rows_reject_a_mixed_list(self):
        self.write_result(self.packet_result(packet_requests=[{'slice_id': 'X'}, None]))
        self.assert_refusal(self.invoke(), 'retained action result request rows must be objects')

    def test_retained_result_without_packet_requests_reaches_gate(self):
        raw = json.dumps({'result': 'ADMIT', 'slice': {'slice_id': 'X'}}).encode('utf-8')
        self.write_result(raw)
        self.assert_no_action(self.invoke(selection='X', rc=0))

    def test_fdopen_failure_closes_read_descriptor(self):
        path = self.results / 'result.json'
        path.write_bytes(b'{}')
        opened = []
        for failure in (OSError('fdopen failed'), ValueError('fdopen failed')):
            with self.subTest(failure=type(failure).__name__):
                before = len(opened)

                def fail_fdopen(fd, mode):
                    opened.append(fd)
                    raise failure

                with patch.object(storage.os, 'fdopen', side_effect=fail_fdopen):
                    with self.assertRaises(type(failure)) as error:
                        storage.read_regular(path, 2)
                self.assertEqual(str(error.exception), 'fdopen failed')
                self.assertEqual(len(opened), before + 1)
                with self.assertRaises(OSError) as closed:
                    os.fstat(opened[-1])
                self.assertEqual(closed.exception.errno, errno.EBADF)

    def test_fdopen_error_survives_descriptor_close_error(self):
        path = self.results / 'result.json'
        path.write_bytes(b'{}')
        real_close = os.close
        opened = []

        def fail_fdopen(fd, mode):
            opened.append(fd)
            raise OSError('fdopen failed')

        def fail_raw_close(fd):
            if fd in opened:
                raise OSError('close failed')
            real_close(fd)

        try:
            with patch.object(storage.os, 'fdopen', side_effect=fail_fdopen):
                with patch.object(storage.os, 'close', side_effect=fail_raw_close):
                    with self.assertRaises(OSError) as error:
                        storage.read_regular(path, 2)
            self.assertEqual(str(error.exception), 'fdopen failed')
        finally:
            for fd in opened:
                try:
                    real_close(fd)
                except OSError as close_error:
                    self.assertEqual(close_error.errno, errno.EBADF)

    def test_irrelevant_retained_result_is_validated_before_selection_filter(self):
        self.write_result(self.packet_result(slice_id='OTHER', packet_requests=None))
        self.assert_refusal(self.invoke(selection='OTHER', rc=0),
                            'retained action result packet_requests must be a list')


if __name__ == '__main__':
    unittest.main()
