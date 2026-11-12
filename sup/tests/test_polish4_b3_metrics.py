"""Bounded telemetry snapshots and mirrored prevention event accounting."""
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from sup import nochange_metrics as m

NOW=datetime(2026,11,12,12,tzinfo=timezone.utc)


class Metrics(unittest.TestCase):
    def test_G124_mirrored_prevention_is_one_event_distinct_events_survive(self):
        with tempfile.TemporaryDirectory() as td:
            a,b=Path(td)/'a',Path(td)/'b'
            line='2026-11-12T11:00:00Z NOCHANGE-PREVENTED reason=same-evidence pr=7\n'
            a.write_text(line);b.write_text(line)
            self.assertEqual(m.collect([a,b],NOW)['prevented'],1)
            b.write_text(line+'2026-11-12T11:01:00Z NOCHANGE-PREVENTED reason=same-evidence pr=7\n')
            self.assertEqual(m.collect([a,b],NOW)['prevented'],2)

    def test_G123_windows_share_one_parse_and_append_invalidates_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'history'
            path.write_text('2026-11-12T11:00:00Z NOCHANGE class=real pr=7 round=1\n')
            reads=[];opener=Path.open
            def observe(p,*args,**kwargs):
                if p==path:reads.append(p)
                return opener(p,*args,**kwargs)
            with patch.object(Path,'open',observe):
                for hours in range(1,10):
                    self.assertEqual(m.collect([path],NOW,hours)['nochange'],1)
                self.assertEqual(len(reads),1)
                with opener(path,'a') as f:f.write('2026-11-12T11:10:00Z NOCHANGE class=real pr=8 round=1\n')
                self.assertEqual(m.collect([path],NOW)['nochange'],2)
                self.assertEqual(len(reads),2)

    def test_G123_truncated_history_is_explicit_and_cannot_prove_fix(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'large'
            path.write_text('unrelated historical bytes\n'*100+
                            '2026-11-12T11:00:00Z NOCHANGE-PREVENTED reason=same-evidence pr=7\n')
            with patch.object(m,'MAX_LOG_BYTES',512,create=True):
                result=m.collect([path],NOW)
            self.assertEqual(result['prevented'],1)
            self.assertTrue(result.get('history_truncated'))
            self.assertFalse(m.proven_fixed(result))
