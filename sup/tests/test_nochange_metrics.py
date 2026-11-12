import datetime
import tempfile
import unittest
from pathlib import Path

from sup import nochange_metrics


class NochangeMetricsTest(unittest.TestCase):
    def test_metrics_alerts_and_proof(self):
        now = datetime.datetime(2026, 11, 11, 12, tzinfo=datetime.timezone.utc)
        lines = []
        for i in range(10):
            lines.append(f'2026-11-11T11:{i:02}:00Z [prep1] fixing PR #{100+i} (round 1, effort high) in /tmp/run')
        # F243: starts alone do not establish completed denominator rounds.
        lines += [f'2026-11-11T11:{i:02}:20Z [prep1] PR #{100+i} fixed; pre-reviewing' for i in range(10) if i not in (1,2)]
        lines += [
            '2026-11-11T11:01:30Z [prep1] NOCHANGE class=UNCLASSIFIED pr=101 round=1 agent_minutes=1.5',
            '2026-11-11T11:02:30Z [prep1] NOCHANGE class=main pr=102 round=1 agent_minutes=2',
        ]
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'log'
            path.write_text('\n'.join(lines))
            result = nochange_metrics.collect([path], now, hours=24)
        self.assertEqual((result['rounds'], result['nochange']), (10, 2))
        self.assertEqual(result['nochange_rate'], 0.2)
        self.assertEqual(result['nochange_unclassified'], 1)
        self.assertEqual(result['nochange_preventable'], 1)
        self.assertEqual(result['unclassified'], 1)
        self.assertEqual(result['preventable'], 1)
        self.assertEqual(result['by_class']['main']['minutes'], 2)
        self.assertEqual(result['by_pr']['101']['count'], 1)
        self.assertFalse(nochange_metrics.proven_fixed(result))
        alerts = nochange_metrics.alerts(result)
        self.assertEqual(alerts['nochange-rate'][0], 'CRIT')
        self.assertEqual(alerts['nochange-unclassified'][0], 'WARN')
        self.assertEqual(alerts['nochange-preventable'][0], 'WARN')

    def test_reused_round_number_is_counted_for_each_start(self):
        now = datetime.datetime(2026, 11, 11, 12, tzinfo=datetime.timezone.utc)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'log'
            path.write_text('2026-11-11T11:00:00Z [prep1] fixing PR #7 (round 1, effort high) in /tmp/x\n'
                            '2026-11-11T11:01:00Z [prep1] PR #7 fix round 1 produced no change\n'
                            '2026-11-11T11:01:01Z [prep1] NOCHANGE class=main pr=7 round=1 agent_minutes=1\n'
                            '2026-11-11T11:02:00Z [prep1] fixing PR #7 (round 1, effort high) in /tmp/x\n'
                            '2026-11-11T11:03:00Z [prep1] NOCHANGE class=stale pr=7 round=1 agent_minutes=1\n')
            result = nochange_metrics.collect([path], now)
        self.assertEqual((result['rounds'], result['nochange']), (2, 2))
        self.assertEqual(result['preventable'], 2)
        self.assertIn('nochange-owner', nochange_metrics.alerts(result))

    def test_old_records_and_two_round_owner_alert(self):
        now = datetime.datetime(2026, 11, 11, 12, tzinfo=datetime.timezone.utc)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'log'
            path.write_text('2026-11-09T12:00:00Z [prep1] NOCHANGE class=main pr=7 round=1\n'
                            '2026-11-11T11:00:00Z [prep1] NOCHANGE class=stale pr=7 round=1\n'
                            '2026-11-11T11:02:00Z [prep1] NOCHANGE class=stale pr=7 round=2\n')
            result = nochange_metrics.collect([path], now, hours=24)
        self.assertEqual(result['nochange'], 2)
        self.assertIn('7', nochange_metrics.alerts(result)['nochange-owner'][1])

    def test_health_reads_parameterized_logs_and_fails_closed(self):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import health_invariants
        now = datetime.datetime(2026, 11, 11, 12, tzinfo=datetime.timezone.utc)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / 'one').write_text('2026-11-11T11:00:00Z [prep1] NOCHANGE class=UNCLASSIFIED pr=1 round=1\n')
            (root / 'two').write_text('')
            alerts = health_invariants.nochange_alerts([root / 'one', root / 'two'], now)
            self.assertIn('nochange-unclassified', alerts)
            (root / 'two').unlink()
            self.assertIn('nochange-telemetry', health_invariants.nochange_alerts([root / 'one', root / 'two'], now))

    def test_report_uses_explicit_logs_and_prints_trend(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'pilot.log'
            now = datetime.datetime.now(datetime.timezone.utc)
            stamp = now.strftime('%Y-%m-%dT%H:%M:%SZ')
            p.write_text(f'{stamp} [prep1] fixing PR #9 (round 1, effort high) in /tmp/x\n'
                         f'{stamp} [prep1] NOCHANGE class=main pr=9 round=1 agent_minutes=2\n')
            report = subprocess.run([sys.executable, 'sup/nochange-report.py', str(p)], capture_output=True, text=True, check=True).stdout
            self.assertIn('main', report)
            self.assertIn('9', report)
            self.assertIn('7-day trend', report)
            self.assertIn('2.0', report)
