"""Host capacity freshness is consumed independently by watchdog detector 11."""
import json
import os
import time
import unittest
from unittest.mock import patch

from sup.tests.test_issue02_load_alerts import LoadAlertConsumer
from host_capacity import freshness



class HostCapacityWatchdog(LoadAlertConsumer):
    """Reuses the actual detector-11 consumer harness."""

    def setUp(self):
        super().setUp()
        # The central host holds only the sknana (peer) observation.
        env = patch.dict(os.environ, {'BALOOT_HOST': 'khalidWorks'})
        env.start()
        self.addCleanup(env.stop)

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

    def test_only_the_peer_record_is_required(self):
        # A healthy exchange stores only the peer record; no local-host WARN.
        self.snapshot(level='green')
        self.record('sknana')
        alerts = self.consume()
        self.assertFalse(any(key.startswith('host-capacity-') for key in alerts))

    def test_fresh_stale_and_malformed_peer_record(self):
        self.snapshot(level='green')
        self.record('sknana', time.time_ns() - 901_000_000_000)
        alerts = self.consume()
        self.assertEqual(alerts['host-capacity-sknana'][0], 'WARN')
        (self.state / 'host-capacity' / 'sknana.json').write_text('{bad json')
        alerts = self.consume()
        self.assertEqual(alerts['host-capacity-sknana'][0], 'CRIT')
        self.assertNotIn('host-capacity-khalidWorks', alerts)

    def test_missing_peer_record_warns(self):
        self.snapshot(level='green')
        self.state.joinpath('host-capacity').mkdir()
        self.assertEqual(self.consume()['host-capacity-sknana'][0], 'WARN')

    def test_unknown_local_host_is_an_observation(self):
        self.snapshot(level='green')
        self.record('sknana')
        with patch.dict(os.environ, {'BALOOT_HOST': ''}):
            alerts = self.consume()
        self.assertEqual(alerts['host-capacity-observation'][0], 'WARN')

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
