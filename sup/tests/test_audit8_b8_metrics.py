"""No-change owner accounting consumes completed outcomes, tolerating bad rows."""
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from sup import nochange_metrics as metrics

NOW = datetime(2026, 11, 12, 12, tzinfo=timezone.utc)
STAMP = '2026-11-12T11:00:00Z [prep1] '


class Metrics(unittest.TestCase):
    def collect(self, lines):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'log'; path.write_text('\n'.join(lines) + '\n')
            return metrics.collect([path], NOW)

    def test_F238_failed_launches_do_not_consume_owner_allowance(self):
        lines = []
        for n in range(2):
            lines += [STAMP + f'fixing PR #7 (round {n+1}, effort high) in /tmp/{n}',
                      STAMP + 'PR #7: fix agent did not run (INFRA, not counted)']
        result = self.collect(lines)
        self.assertEqual(result['nochange'], 0)
        self.assertNotIn('7', result['by_pr'])
        self.assertNotIn('nochange-owner', metrics.alerts(result))
        self.assertEqual(result['launch_failures'], 2)
        # Structured agent-not-run events have the same infrastructure meaning.
        result = self.collect([STAMP + f'NOCHANGE class=agent-not-run pr=7 round={n}' for n in [1, 2]])
        self.assertEqual(result['nochange'], 0)
        self.assertNotIn('7', result['by_pr'])

    def test_F243_starts_without_outcomes_cannot_prove_a_fix(self):
        result = self.collect([STAMP + f'fixing PR #{n} (round 1, effort high) in /tmp/{n}' for n in range(30)])
        self.assertEqual(result['rounds'], 0)
        self.assertEqual(result['incomplete'], 30)
        self.assertIsNone(result['nochange_rate'])
        self.assertFalse(metrics.proven_fixed(result))

    def test_F243_completed_nochange_rounds_are_unique_and_not_diluted(self):
        lines = [STAMP + f'fixing PR #{n} (round 1, effort high) in /tmp/{n}' for n in range(30)]
        for n in range(10):
            lines += [STAMP + f'NOCHANGE class=real pr={n} round=1', STAMP + f'PR #{n} fix round 1 produced no change']
        result = self.collect(lines)
        self.assertEqual((result['rounds'], result['nochange'], result['incomplete']), (10, 10, 20))
        self.assertEqual(result['nochange_rate'], 1)
        self.assertIn('nochange-rate', metrics.alerts(result))

    def test_F243_verified_outcomes_need_no_missing_telemetry_for_proof(self):
        # The current producer does not emit successful completed-round receipts.
        # A manually assembled result with starts alone is not such a receipt.
        result = self.collect([])
        result['rounds'] = 30
        self.assertFalse(metrics.proven_fixed(result))

    def test_F243_thirty_observed_completed_changes_can_prove_a_fix(self):
        lines = []
        for n in range(30):
            lines += [STAMP + f'fixing PR #{n} (round 1, effort high) in /tmp/{n}',
                      STAMP + f'PR #{n} fixed; pre-reviewing']
        result = self.collect(lines)
        self.assertEqual((result['rounds'], result['incomplete']), (30, 0))
        self.assertTrue(metrics.proven_fixed(result))

    def test_F243_mirrored_outcomes_do_not_double_owner_counts(self):
        with tempfile.TemporaryDirectory() as td:
            paths = [Path(td) / 'one', Path(td) / 'two']
            for path in paths:
                path.write_text(STAMP + 'NOCHANGE class=real pr=7 round=1\n')
            result = metrics.collect(paths, NOW)
        self.assertEqual(result['by_pr']['7']['count'], 1)
        self.assertNotIn('nochange-owner', metrics.alerts(result))

    def test_F238_health_never_escalates_two_launch_failures(self):
        import os
        import subprocess
        import sys
        from unittest.mock import Mock
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import health_invariants
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); path = root / 'log'
            path.write_text('\n'.join(STAMP + f'NOCHANGE class=agent-not-run pr=7 round={n}' for n in [1, 2]))
            marker = root / 'nochange-owner-since'; marker.touch()
            os.utime(marker, (NOW.timestamp()-3600, NOW.timestamp()-3600))
            with patch('time.time', return_value=NOW.timestamp()), patch('subprocess.run', return_value=Mock(stdout='[{"number": 7}]', returncode=0)):
                alerts = health_invariants.nochange_alerts([path], NOW, root)
            self.assertNotIn('nochange-owner', alerts)
            self.assertFalse((root / 'ESCALATE-7').exists())

    def test_F244_bad_calendar_or_minutes_does_not_discard_valid_events(self):
        for corrupt in ['2026-19-99T11:00:00Z [prep1] NOCHANGE class=real pr=8 round=1',
                        STAMP + 'NOCHANGE class=real pr=8 round=1 agent_minutes=1.2.3']:
            with self.subTest(corrupt=corrupt):
                result = self.collect([corrupt, STAMP + 'NOCHANGE class=real pr=7 round=1', STAMP + 'NOCHANGE class=real pr=7 round=2'])
                self.assertEqual(result['by_pr']['7']['count'], 2)
                self.assertIn('nochange-owner', metrics.alerts(result))
                self.assertIn('nochange-telemetry', metrics.alerts(result))
                self.assertEqual(len(result['corrupt_records']), 1)
                self.assertFalse(metrics.proven_fixed(result))

    def test_F244_bad_minutes_still_preserves_authoritative_nochange(self):
        result = self.collect([STAMP + 'NOCHANGE class=real pr=7 round=1 agent_minutes=1.2.3'])
        self.assertEqual(result['by_pr']['7']['count'], 1)
        self.assertEqual(result['by_pr']['7']['missing_minutes'], 1)


if __name__ == '__main__':
    unittest.main()
