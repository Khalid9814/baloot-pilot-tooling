"""Telemetry reconciliation does not invent owner incidents or proof."""
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from sup import nochange_metrics as m
NOW = datetime(2026, 11, 12, 12, tzinfo=timezone.utc)
START = '2026-11-12T11:00:00Z [prep1] fixing PR #7 (round 1, effort high) in /tmp/run\n'
OUT = '2026-11-12T11:01:00Z [prep1] NOCHANGE class=real pr=7 round=1\n'


class Telemetry(unittest.TestCase):
    def test_g170_mixed_full_and_orphan_mirrors_count_once_in_either_order(self):
        with tempfile.TemporaryDirectory() as td:
            a, b = Path(td)/'a', Path(td)/'b'; a.write_text(START+OUT); b.write_text(OUT)
            for paths in ([a,b],[b,a]):
                result = m.collect(paths, NOW)
                self.assertEqual(result['nochange'], 1)
                self.assertEqual(result['incomplete'], 0)
                self.assertNotIn('nochange-owner', m.alerts(result))

    def test_g171_malformed_candidate_outcomes_withhold_proof(self):
        valid = ''.join('2026-11-12T11:00:00Z [prep1] fixing PR #'+str(n)+' (round 1, effort high) in /tmp/run\n'
                        '2026-11-12T11:01:00Z [prep1] PR #'+str(n)+' fixed; pre-reviewing\n' for n in range(30))
        for bad in ('2026-11-12T11:02:00Z [prep1] NOCHANGE class=real pr=7 round=',
                    '2026-11-12T11:02:00Z [prep1] NOCHANGE class=real pr=7 round=1bad',
                    'not-a-date [prep1] NOCHANGE class=real pr=7 round=1',
                    '2026-11-12T11:02:00Z [prep1] NOCHANGE class=real pr=7 round=1 agent_minutes=',
                    '2026-11-12T11:02:00Z [prep1] NOCHANGE class=real pr=7 round=1 round=2'):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as td:
                path=Path(td)/'log';path.write_text(valid+bad+'\n'); result=m.collect([path],NOW)
                self.assertTrue(result['corrupt_records'])
                self.assertFalse(m.proven_fixed(result))
