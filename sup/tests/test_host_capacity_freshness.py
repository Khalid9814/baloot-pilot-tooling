import json
import tempfile
import unittest
from pathlib import Path

from sup.host_capacity.freshness import alerts, read_capacity


NOW_NS = 1_763_340_000_000_000_000


class HostCapacityFreshnessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.state = Path(self.temp.name)
        self.directory = self.state / 'host-capacity'

    def tearDown(self):
        self.temp.cleanup()

    def write(self, value, host='sknana'):
        self.directory.mkdir(exist_ok=True)
        path = self.directory / f'{host}.json'
        if isinstance(value, str):
            path.write_text(value, encoding='utf-8')
        else:
            path.write_text(json.dumps(value), encoding='utf-8')
        return path

    def record(self, **changes):
        value = {
            'host': 'sknana', 'observed_ns': NOW_NS - 10_000_000_000,
            'load': 'green', 'governor': None,
        }
        value.update(changes)
        return value

    def read(self, max_age_s=900):
        return read_capacity(self.state, 'sknana', now_ns=NOW_NS,
                             max_age_s=max_age_s)

    def test_fresh_record_is_echoed_and_not_alerted(self):
        self.write(self.record())
        self.assertEqual(self.read(), {
            'host': 'sknana', 'status': 'ok', 'age_s': 10.0,
            'load': 'green', 'governor': None,
        })
        self.assertNotIn('host-capacity-sknana', alerts(
            self.state, now_ns=NOW_NS, hosts=('sknana',)))

    def test_old_record_is_stale_and_warns_with_age(self):
        self.write(self.record(observed_ns=NOW_NS - 901_000_000_000))
        self.assertEqual(self.read()['status'], 'stale')
        alert = alerts(self.state, now_ns=NOW_NS, max_age_s=900,
                       hosts=('sknana',))['host-capacity-sknana']
        self.assertEqual(alert[0], 'WARN')
        self.assertIn('sknana', alert[1])
        self.assertIn('stale', alert[1])
        self.assertIn('901 seconds', alert[1])

    def test_missing_directory_and_file_warn(self):
        self.assertEqual(self.read()['status'], 'missing')
        self.assertEqual(alerts(self.state, now_ns=NOW_NS,
                                hosts=('sknana',))['host-capacity-sknana'][0], 'WARN')
        self.directory.mkdir()
        self.assertEqual(self.read()['status'], 'missing')

    def test_invalid_records_are_critical(self):
        cases = [
            ('{', 'malformed JSON'),
            ([], 'non-dict'),
            (self.record(host='khalidWorks'), 'host mismatch'),
            (self.record(observed_ns='123'), 'string timestamp'),
            (self.record(observed_ns=True), 'boolean timestamp'),
            (self.record(load=2), 'invalid load'),
            (self.record(observed_ns=NOW_NS + 120_000_000_000), 'future timestamp'),
        ]
        for value, label in cases:
            with self.subTest(label=label):
                self.write(value)
                self.assertEqual(self.read()['status'], 'invalid')
                alert = alerts(self.state, now_ns=NOW_NS,
                               hosts=('sknana',))['host-capacity-sknana']
                self.assertEqual(alert[0], 'CRIT')
                self.assertIn('invalid', alert[1])

    def test_directory_and_file_symlinks_are_critical_without_reading_target(self):
        with tempfile.TemporaryDirectory() as outside:
            target_dir = Path(outside) / 'host-capacity'
            target_dir.mkdir()
            target = target_dir / 'sknana.json'
            target.write_text(json.dumps(self.record()), encoding='utf-8')
            self.directory.symlink_to(target_dir, target_is_directory=True)
            self.assertEqual(self.read()['status'], 'symlink')
            alert = alerts(self.state, now_ns=NOW_NS,
                           hosts=('sknana',))['host-capacity-sknana']
            self.assertEqual(alert[0], 'CRIT')
            self.assertIn('symlink', alert[1])
            self.directory.unlink()

            self.directory.mkdir()
            (self.directory / 'sknana.json').symlink_to(target)
            self.assertEqual(self.read()['status'], 'symlink')
            self.assertEqual(alerts(self.state, now_ns=NOW_NS,
                                    hosts=('sknana',))['host-capacity-sknana'][0], 'CRIT')

    def test_invalid_arguments_raise(self):
        with self.assertRaises(ValueError):
            read_capacity(self.state, 'other', now_ns=NOW_NS)
        with self.assertRaises(ValueError):
            read_capacity(self.state, 'sknana', now_ns=NOW_NS, max_age_s=0)
        for bad in (-1, 1.5, True, '900'):
            with self.subTest(max_age_s=bad), self.assertRaises(ValueError):
                read_capacity(self.state, 'sknana', now_ns=NOW_NS, max_age_s=bad)

    def test_invalid_clock_raises(self):
        self.write(self.record())
        for bad in (float('nan'), float('inf'), -1, 2 ** 63, 10 ** 400, None, True,
                    '1', NOW_NS + 0.5):
            with self.subTest(now_ns=bad):
                with self.assertRaises(ValueError):
                    read_capacity(self.state, 'sknana', now_ns=bad)
                with self.assertRaises(ValueError):
                    alerts(self.state, now_ns=bad, hosts=('sknana',))

    def test_hostile_records_are_invalid_not_raised(self):
        cases = {
            'huge int': '{"host": "sknana", "observed_ns": ' + '9' * 5000 + '}',
            'float overflow int': '{"host": "sknana", "observed_ns": ' + '9' * 400 + '}',
            'negative int': '{"host": "sknana", "observed_ns": -1}',
            'deep nesting': '[' * 100000 + ']' * 100000,
            'too large': ' ' * 70000 + '{}',
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.write(text)
                self.assertEqual(self.read()['status'], 'invalid')
                self.assertEqual(alerts(self.state, now_ns=NOW_NS,
                                        hosts=('sknana',))['host-capacity-sknana'][0], 'CRIT')

    def test_regular_file_in_place_of_directory_is_invalid(self):
        self.directory.write_text('not a directory', encoding='utf-8')
        self.assertEqual(self.read()['status'], 'invalid')

    def test_unrepresentable_state_directory_is_invalid_and_critical(self):
        for state_dir in (str(self.state) + '\0', str(self.state) + '\udcff'):
            with self.subTest(state_dir=repr(state_dir)):
                self.assertEqual(read_capacity(
                    state_dir, 'sknana', now_ns=NOW_NS)['status'], 'invalid')
                alert = alerts(
                    state_dir, now_ns=NOW_NS, hosts=('sknana',))['host-capacity-sknana']
                self.assertEqual(alert[0], 'CRIT')
                self.assertIn('invalid', alert[1])

    def test_fifo_is_invalid_without_blocking(self):
        import os
        self.directory.mkdir()
        os.mkfifo(self.directory / 'sknana.json')
        self.assertEqual(self.read()['status'], 'invalid')


if __name__ == '__main__':
    unittest.main()
