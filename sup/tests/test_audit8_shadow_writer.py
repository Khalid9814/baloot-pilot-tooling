"""Shadow writer uses the real read-only publication overlay; transport refuses writes."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(SUP))
import merge_record
from sup.tests import test_enforce_fix4 as fixtures


class ShadowWriter(unittest.TestCase):
    def test_a1_1_transport_requires_explicit_live_opt_in_for_every_mutation(self):
        for mode in (None, '1', 'bad'):
            with self.subTest(mode=mode), patch.dict(os.environ, {}, clear=False):
                if mode is None: os.environ.pop('BALOOT2_SHADOW', None)
                else: os.environ['BALOOT2_SHADOW'] = mode
                with patch.object(merge_record.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '{}', '')) as call:
                    for method in ('POST', 'PATCH', 'PUT', 'DELETE'):
                        with self.assertRaisesRegex(ValueError, 'shadow'):
                            merge_record.api('pulls/7', method, dict(body='fixture'))
                    call.assert_not_called()
        with patch.dict(os.environ, BALOOT2_SHADOW='0'), \
             patch.object(merge_record.subprocess, 'run',
                          return_value=subprocess.CompletedProcess([], 0, 'HTTP/2.0 200 OK\r\nContent-Type: application/json\r\n\r\n{}', '')) as call:
            self.assertEqual(merge_record.api('pulls/7', 'PATCH', dict(body='fixture')), {})
            call.assert_called_once()

    def test_a1_1_default_and_explicit_shadow_run_full_overlay_without_publication(self):
        f = fixtures.ProducerFlow(); f.setUp(); self.addCleanup(f.doCleanups)
        for mode in (None, '1'):
            env = dict(f.env)
            if mode is None: env.pop('BALOOT2_SHADOW', None)
            else: env['BALOOT2_SHADOW'] = mode
            before = (f.root / 'data.json').read_bytes()
            result = subprocess.run([sys.executable, str(SUP / 'merge_record.py'), '--produce',
                                     '--state', str(f.state), '--repo', str(f.repo), '--pr', '7'],
                                    env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('GitHub writes: 0', result.stdout)
            self.assertEqual((f.root / 'data.json').read_bytes(), before)
            self.assertFalse((f.state / 'merge-assessments').exists())
