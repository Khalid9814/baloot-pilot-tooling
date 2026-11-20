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
    @staticmethod
    def _has_exact_central_host_setting(text):
        host_lines=[]
        service_host_lines=[]
        active=False
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith('['):
                active=stripped=='[Service]'
            elif stripped.startswith(('Environment=', 'EnvironmentFile=')) and 'BALOOT_HOST' in stripped:
                host_lines.append(line)
                if active:
                    service_host_lines.append(line)
        return host_lines, service_host_lines

    def test_central_units_set_host_once_in_service_section(self):
        for name in UNITS:
            with self.subTest(unit=name):
                text=(ROOT/'units'/name).read_text()
                host_lines, service_lines = self._has_exact_central_host_setting(text)
                expected=['Environment=BALOOT_HOST=khalidWorks']
                self.assertEqual(host_lines, expected, name)
                self.assertEqual(service_lines, expected, name)

    def test_detector_rejects_conflicting_host_lines(self):
        invalid_units=(
            '[Service]\nEnvironment=BALOOT_HOST=khalidWorks\nEnvironment=BALOOT_HOST=sknana',
            '[Unit]\nEnvironment=BALOOT_HOST=khalidWorks',
            '[Service]\nEnvironment="BALOOT_HOST=khalidWorks"',
            '[Service]\nEnvironment=BALOOT_HOST=khalidWorks\n'
            'EnvironmentFile=/etc/baloot-host\nEnvironment=X=1 BALOOT_HOST=sknana',
            '[Service]\nEnvironment=BALOOT_HOST=khalidWorks\n'
            '  Environment=BALOOT_HOST=sknana',
        )
        for text in invalid_units:
            with self.subTest(unit=text):
                host_lines, service_lines = self._has_exact_central_host_setting(text)
                expected=['Environment=BALOOT_HOST=khalidWorks']
                self.assertFalse(host_lines == expected and service_lines == expected)

    def test_real_unit_rejects_indented_conflicting_host_line(self):
        name = UNITS[0]
        text = (ROOT/'units'/name).read_text()
        text += '\n  Environment=BALOOT_HOST=sknana\n'
        host_lines, service_lines = self._has_exact_central_host_setting(text)
        expected=['Environment=BALOOT_HOST=khalidWorks']
        with self.assertRaises(AssertionError) as raised:
            self.assertEqual(host_lines, expected, name)
        self.assertIn('  Environment=BALOOT_HOST=sknana', str(raised.exception))

    def test_snapshot_uses_unknown_host_when_unset(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {}, clear=True):
                record=state_generation.snapshot(Path(directory))
        self.assertEqual(record['host'],'unknown')


if __name__=='__main__':
    unittest.main()
