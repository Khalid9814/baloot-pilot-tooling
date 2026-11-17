"""The watchdog surfaces repeated global reaper defers (issue #22)."""
import json
import unittest

from sup.tests.test_issue02_load_alerts import LoadAlertConsumer


class ReaperDeferAlert(LoadAlertConsumer):
    """Reuses the actual detector-11 consumer harness."""

    def defer(self, consecutive):
        (self.state / 'reaper-defer.json').write_text(json.dumps(dict(
            total=consecutive, consecutive=consecutive, last_reason='process references unknown')))

    def test_threshold_levels(self):
        self.snapshot(level='green')
        for count, expected in ((2, None), (3, 'WARN'), (6, 'CRIT')):
            with self.subTest(count=count):
                self.defer(count)
                alerts = self.consume()
                self.assertEqual(alerts.get('reaper-defer', (None,))[0], expected)
                self.assertNotIn('reaper-defer-observation', alerts)

    def test_absent_state_is_quiet_and_malformed_state_is_reported(self):
        self.snapshot(level='green')
        self.assertNotIn('reaper-defer', self.consume())
        (self.state / 'reaper-defer.json').write_text('{not json')
        alerts = self.consume()
        self.assertEqual(alerts['reaper-defer-observation'][0], 'WARN')


    def test_hostile_state_is_an_observation_and_keeps_load_alerts(self):
        # Overflow and deep nesting must not abort detector 11 (load alerts kept).
        for raw in ('{"consecutive": 1e999}', '[' * 100000):
            with self.subTest(raw=raw[:24]):
                self.snapshot(level='red', since=1)
                (self.state / 'reaper-defer.json').write_text(raw)
                alerts = self.consume()
                self.assertEqual(alerts['reaper-defer-observation'][0], 'WARN')
                self.assertEqual(alerts['load-red'][0], 'CRIT')


# Only the new cases run here; the inherited load cases run in their own module.
for _name in [n for n in dir(LoadAlertConsumer) if n.startswith('test_')]:
    setattr(ReaperDeferAlert, _name, None)

if __name__ == '__main__':
    unittest.main()
