"""Central host identity is explicit in service units and custody snapshots."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'sup'))
import state_generation


UNITS = (
    'baloot-autopilot-main.service',
    'baloot-autopilot-prep@.service',
    'baloot-autoreview.service',
    'baloot-ci-feedback.service',
    'baloot-governor.service',
    'baloot-main-baseline.service',
    'baloot-owner-telegram.service',
    'baloot-watchdog.service',
)


class CentralHostIdentity(unittest.TestCase):
    def test_central_units_set_host_once_in_service_section(self):
        for name in UNITS:
            with self.subTest(unit=name):
                lines=(ROOT/'units'/name).read_text().splitlines()
                service=[]
                active=False
                for line in lines:
                    if line.startswith('['):
                        active=line=='[Service]'
                    elif active:
                        service.append(line)
                self.assertEqual(service.count('Environment=BALOOT_HOST=khalidWorks'),1)

    def test_snapshot_uses_unknown_host_when_unset(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {}, clear=True):
                record=state_generation.snapshot(Path(directory))
        self.assertEqual(record['host'],'unknown')


if __name__=='__main__':
    unittest.main()
