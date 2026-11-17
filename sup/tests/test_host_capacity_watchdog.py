"""Host capacity freshness is consumed independently by watchdog detector 11."""
import json
import time
import unittest
from unittest.mock import patch

from sup.tests.test_issue02_load_alerts import LoadAlertConsumer
from host_capacity import freshness


HOSTS = ('khalidWorks', 'sknana')


class HostCapacityWatchdog(LoadAlertConsumer):
    """Reuses the actual detector-11 consumer harness."""

    def record(self, host, observed_ns=None):
        directory = self.state / 'host-capacity'
        directory.mkdir(exist_ok=True)
        (directory / f'{host}.json').write_text(json.dumps({
            'host': host,
            'observed_ns': time.time_ns() if observed_ns is None else observed_ns,
            'load': 'green',
            'governor': None,
        }))

    def test_absent_exchange_is_quiet(self):
        self.snapshot(level='green')
        alerts = self.consume()
        self.assertFalse(any(key.startswith('host-capacity-') for key in alerts))

    def test_fresh_stale_and_malformed_records(self):
        self.snapshot(level='green')
        for host in HOSTS:
            self.record(host)
        alerts = self.consume()
        self.assertFalse(any(key.startswith('host-capacity-') for key in alerts))

        stale_host = HOSTS[0]
        self.record(stale_host, time.time_ns() - 901_000_000_000)
        alerts = self.consume()
        self.assertEqual(alerts[f'host-capacity-{stale_host}'][0], 'WARN')

        invalid_host = HOSTS[1]
        (self.state / 'host-capacity' / f'{invalid_host}.json').write_text('{bad json')
        alerts = self.consume()
        self.assertEqual(alerts[f'host-capacity-{invalid_host}'][0], 'CRIT')

    def test_reader_failure_is_warn_and_preserves_red_load(self):
        self.snapshot(level='red', since=1)
        self.state.joinpath('host-capacity').mkdir()
        with patch.object(freshness, 'alerts', side_effect=RuntimeError('unreadable')):
            alerts = self.consume()
        self.assertEqual(alerts['host-capacity-observation'][0], 'WARN')
        self.assertEqual(alerts['load-red'][0], 'CRIT')


# Only the new cases run here; the inherited load cases run in their own module.
for _name in [name for name in dir(LoadAlertConsumer) if name.startswith('test_')]:
    setattr(HostCapacityWatchdog, _name, None)


if __name__ == '__main__':
    unittest.main()
