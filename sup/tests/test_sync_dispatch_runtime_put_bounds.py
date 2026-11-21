"""End-to-end bounds and atomicity checks for runtime-put."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]
SCRIPT = SUP / 'sync_dispatch.py'
LOG_LIMIT = 8 * 1024 * 1024
JSON_LIMIT = 1024 * 1024
HEARTBEAT = b'{"schema":1,"complete":true,"generated":1.5,"boot":"boot-id","processes":{"1":2.5}}'


class RuntimePutBounds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)

    def invoke(self, name, payload):
        env = dict(os.environ, BALOOT_STATE=str(self.state), BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0',
                   PYTHONDONTWRITEBYTECODE='1')
        return subprocess.run([sys.executable, '-B', str(SCRIPT), 'runtime-put ' + name], input=payload,
                              capture_output=True, env=env, timeout=30)

    def target(self, name, content=b'previous'):
        path = self.state / name
        path.write_bytes(content)
        return path

    def assert_no_temp(self):
        self.assertEqual(list(self.state.glob('.cmdlink-*')), [])

    def test_both_limits_accept_exact_and_refuse_limit_plus_one(self):
        for name, limit, exact in (('sknana-log.txt', LOG_LIMIT, b'x' * LOG_LIMIT),
                                   ('sknana-working.json', JSON_LIMIT,
                                    HEARTBEAT + b' ' * (JSON_LIMIT - len(HEARTBEAT)))):
            with self.subTest(name=name, size='limit'):
                target = self.target(name)
                result = self.invoke(name, exact)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(target.stat().st_size, limit)
            with self.subTest(name=name, size='over-limit'):
                prior = b'prior bytes'
                target = self.target(name, prior)
                over = exact + (b' ' if name.endswith('.json') else b'x')
                result = self.invoke(name, over)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b'REFUSE sync:', result.stderr)
                self.assertEqual(target.read_bytes(), prior)
                self.assert_no_temp()

    def test_valid_heartbeat_and_closed_schema_refusals(self):
        target = self.target('sknana-working.json')
        result = self.invoke(target.name, HEARTBEAT)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(target.read_bytes(), HEARTBEAT)
        cases = [b'{"schema":1}',
                 HEARTBEAT[:-1] + b',"extra":1}',
                 b'{"schema":1,"schema":1,"complete":true,"generated":1,"boot":"b","processes":{}}',
                 HEARTBEAT.replace(b'"schema":1', b'"schema":true'),
                 HEARTBEAT.replace(b'"complete":true', b'"complete":false'),
                 b'', b'{', HEARTBEAT.replace(b'"1":2.5', b'"01":2.5'),
                 HEARTBEAT.replace(b'"1":2.5', b'"1":true'),
                 HEARTBEAT.replace(b'"generated":1.5', b'"generated":true'),
                 HEARTBEAT.replace(b'"generated":1.5', b'"generated":NaN'),
                 HEARTBEAT.replace(b'"generated":1.5', b'"generated":Infinity'),
                 HEARTBEAT.replace(b'"generated":1.5', b'"generated":1e999')]
        for payload in cases:
            with self.subTest(payload=payload[:80]):
                target.write_bytes(b'preserve')
                result = self.invoke(target.name, payload)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b'REFUSE sync:', result.stderr)
                self.assertEqual(target.read_bytes(), b'preserve')
                self.assert_no_temp()

    def test_schema_bounds_refuse_with_specific_messages(self):
        target = self.target('sknana-working.json')
        cases = (
            (HEARTBEAT.replace(b'\"generated\":1.5', b'\"generated\":0'),
             'invalid heartbeat generation time'),
            (HEARTBEAT.replace(b'\"generated\":1.5', b'\"generated\":-1'),
             'invalid heartbeat generation time'),
            (HEARTBEAT.replace(b'\"boot\":\"boot-id\"', b'\"boot\":\"\"'),
             'invalid heartbeat boot ID'),
            (HEARTBEAT.replace(b'\"boot\":\"boot-id\"', b'\"boot\":1'),
             'invalid heartbeat boot ID'),
            (HEARTBEAT.replace(b'\"processes\":{\"1\":2.5}', b'\"processes\":[]'),
             'invalid heartbeat processes'),
            (HEARTBEAT.replace(b'\"1\":2.5', b'\"1\":0'),
             'invalid heartbeat process time'),
            (HEARTBEAT.replace(b'\"1\":2.5', b'\"1\":-1'),
             'invalid heartbeat process time'),
            (HEARTBEAT.replace(b'\"1\":2.5', b'\"1\":1e999'),
             'invalid heartbeat process time'),
        )
        for payload, message in cases:
            with self.subTest(payload=payload):
                target.write_bytes(b'preserve')
                result = self.invoke(target.name, payload)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stderr, ('REFUSE sync: ' + message + '\n').encode())
                self.assertEqual(target.read_bytes(), b'preserve')
                self.assert_no_temp()

    def test_deeply_nested_json_refuses_without_traceback(self):
        target = self.target('sknana-working.json')
        result = self.invoke(target.name, b'[' * 10000 + b']' * 10000)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'REFUSE sync:', result.stderr)
        self.assertNotIn(b'Traceback', result.stderr)
        self.assertEqual(target.read_bytes(), b'previous')
        self.assert_no_temp()

    def test_invalid_json_is_atomic_and_empty_log_is_valid(self):
        target = self.target('sknana-working.json')
        result = self.invoke(target.name, b'{}')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(target.read_bytes(), b'previous')
        self.assert_no_temp()
        log = self.target('sknana-log.txt', b'old log')
        result = self.invoke(log.name, b'')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(log.read_bytes(), b'')


if __name__ == '__main__':
    unittest.main()
