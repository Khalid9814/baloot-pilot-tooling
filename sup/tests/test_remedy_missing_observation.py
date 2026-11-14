"""F08: missing load measurement must not indefinitely starve plan remedies."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import plan_remedy as remedy
import governor_snapshot


class MissingObservation(unittest.TestCase):
    def test_absent_observation_defers_then_allows_one_reserved_remedy(self):
        with tempfile.TemporaryDirectory() as td:
            state=Path(td)
            for operation in ('AGREEMENT','REWRITE','DRY_RUN'):
                with self.subTest(operation=operation):
                    with patch.object(remedy.time,'time',return_value=100):
                        self.assertFalse(remedy.load_allowed(state,operation,'A'))
                    with patch.object(remedy.time,'time',return_value=100+remedy.STARVATION_SECONDS):
                        self.assertTrue(remedy.load_allowed(state,operation,'A'))
                    remedy.clear_deferral(state,'A',operation)
                    with patch.object(remedy.time,'time',return_value=101+remedy.STARVATION_SECONDS):
                        self.assertFalse(remedy.load_allowed(state,operation,'A'))

    def test_measured_red_never_receives_missing_observation_allowance(self):
        with tempfile.TemporaryDirectory() as td:
            state=Path(td)
            with patch.object(remedy.time,'time',return_value=100):remedy.load_allowed(state,'AGREEMENT','A')
            with patch.object(remedy.time,'time',return_value=10000),patch.object(governor_snapshot,'decision',return_value=dict(level='red',fallback=False)):
                self.assertFalse(remedy.load_allowed(state,'AGREEMENT','A'))
                self.assertFalse(remedy.load_allowed(state,'DRY_RUN','A'))

    def test_fresh_observation_restores_normal_policy(self):
        with tempfile.TemporaryDirectory() as td:
            for level in ('green','yellow','red'):
                with patch.object(governor_snapshot,'decision',return_value=dict(level=level,fallback=False)):
                    self.assertEqual(remedy.load_allowed(Path(td),'DRY_RUN','A'),level!='red')

    def test_unknown_observation_remains_visible_to_health(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertIn('governor-observation',governor_snapshot.alerts(Path(td)/'load-level'))


if __name__=='__main__':unittest.main()
