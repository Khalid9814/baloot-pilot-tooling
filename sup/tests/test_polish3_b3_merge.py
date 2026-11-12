"""Real regate runner/lock and mixed-result regressions (G059/G061)."""
import fcntl
import os
import subprocess
from unittest.mock import patch
from sup.tests import test_audit8_b5_merge as existing
m = existing.m

class Regate(existing.Regate):
    def setUp(self):
        super().setUp()
        self.pilot = self.root/'pilot'; self.pilot.mkdir()
        isolated = patch.dict(os.environ, PILOT_TEST_ROOT=str(self.pilot))
        isolated.start(); self.addCleanup(isolated.stop)
        location = patch.object(m, 'PILOT', self.pilot)
        location.start(); self.addCleanup(location.stop)

    def test_G059_prep_and_baseline_lock_defers_then_recovers(self):
        for holder in ('prep', 'baseline'):
            with self.subTest(holder=holder), (self.pilot/'.gate.lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assertEqual(self.run_gate('print("MUST NOT EXECUTE")'), 75)
                self.assertNotIn('MUST NOT EXECUTE', self.log.read_text())
                self.assertIn('capacity', self.log.read_text())
        self.assertEqual(self.run_gate('print("gate passed")'), 0)

    def test_G059_second_heavy_lock_requires_explicit_capacity(self):
        with (self.pilot/'.gate.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with patch.dict(os.environ, BALOOT_HEAVY_LOCKS='2'):
                self.assertEqual(self.run_gate('print("gate passed")'), 0)
        with (self.pilot/'.gate.lock.2').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # runner released its second lock

    def test_G061_timeout_preserves_completed_failure_and_routes_to_repair(self):
        for failure in ('AssertionError: real defect', 'not ok 1 guarded property',
                        'EXIT CODE: 1 | DURATION: 0.01s | COMMAND: npm test'):
            with self.subTest(failure=failure):
                rc = self.run_gate('print('+repr(failure)+', flush=True); raise SystemExit(124)')
                self.assertEqual(rc, 1)
                self.assertIn(failure, self.log.read_text())
                self.assertNotIn('### TIMEOUT/INFRA:', self.log.read_text())
        # The public mergegate consumer must choose checks (repair), preserving output.
        from pathlib import Path
        source=(Path(__file__).resolve().parents[2]/'mergegate.sh').read_text()
        start=source.index('    local _grc _ev='); end=source.index('    [ -n "$_main_sha" ] && touch', start)
        script='W="$CASE"; S="$CASE"; D="$ROOT"; pr=7; GATE_SHA=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa; _main_sha=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb\npython3() { return 1; }; log() { :; }; send_back() { echo "$*" > "$CASE/sent-back"; }\nprobe() {\n'+source[start:end]+'\n}; probe'
        (self.root/'enforce-regate.log').write_text(self.log.read_text())
        result=subprocess.run(['bash','-c',script],env={**os.environ,'CASE':str(self.root),'ROOT':str(m.SUP.parent)},capture_output=True,text=True)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertTrue((self.root/'sent-back').read_text().startswith('local-gate '))
        self.assertIn('EXIT CODE: 1', (self.root/'gate-failure.log').read_text())

    def test_G061_timeout_without_defect_remains_noncounting_infrastructure(self):
        self.assertEqual(self.run_gate('raise SystemExit(124)'), 75)

    def test_G061_completed_startup_failure_is_infrastructure(self):
        self.assertEqual(self.run_gate('print("ModuleNotFoundError: unavailable dependency\\nEXIT CODE: 1 | DURATION: 0.1s | COMMAND: python test", flush=True); raise SystemExit(124)'),75)

    def test_G061_real_lane_before_later_startup_timeout_stays_repair(self):
        self.assertEqual(self.run_gate('print("EXIT CODE: 1 | DURATION: 0.1s | COMMAND: npm test\\nModuleNotFoundError: later unavailable dependency", flush=True); raise SystemExit(124)'),1)
