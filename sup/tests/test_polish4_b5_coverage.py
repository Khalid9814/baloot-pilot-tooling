"""Real parser/runner/producer positives, refusals and recovery controls."""
from sup.tests.packet_receipt_fixture import write_receipt, install_helpers
import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile
import time
import unittest
from unittest.mock import mock_open, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'sup'))
import health_invariants as health
import isolate
from sup.tests import test_reap as reap_fixture
from sup.tests import test_audit8_b9_position as position_fixture


def load(path):
    spec = importlib.util.spec_from_file_location('b5_'+path.stem.replace('-', '_'), path)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


class Coverage(unittest.TestCase):
    def test_G098_real_owned_runner_success_nonzero_and_expired_budget(self):
        position = position_fixture.position
        with tempfile.TemporaryDirectory() as td:
            marker = Path(td)/'child-completed'
            command = [sys.executable, '-c', 'from pathlib import Path; import sys; Path(sys.argv[1]).write_text("done")', str(marker)]
            result = position.run_owned(command, time.monotonic()+5, 'positive')
            self.assertEqual(result.returncode, 0)
            self.assertEqual(marker.read_text(), 'done')
            with self.assertRaises(subprocess.CalledProcessError) as caught:
                position.run_owned([sys.executable, '-c', 'raise SystemExit(23)'], time.monotonic()+5, 'negative')
            self.assertEqual(caught.exception.returncode, 23)
            marker.unlink()
            with self.assertRaises(subprocess.TimeoutExpired):
                position.run_owned(command, time.monotonic()-1, 'expired')
            self.assertFalse(marker.exists())

    def test_G098_acquisition_keeps_real_owned_runner_and_one_overall_budget(self):
        fixture = position_fixture.Position(); fixture.setUp(); self.addCleanup(fixture.doCleanups)
        position = position_fixture.position
        def external(command, **kwargs):
            command = list(map(str, command))
            code = 'pass'
            if any('isolate.py' in a for a in command):
                answer = command[command.index('-o')+1]
                meta = fixture.metadata
                code = ('from pathlib import Path; import hashlib; p=Path('+repr(answer)+'); '
                        'p.write_text('+repr('```json\n'+json.dumps(meta)+'\n```\nPosition\n')+'); '
                        'Path('+repr(str(fixture.evidence/'answer.sha256'))+').write_text(hashlib.sha256(p.read_bytes()).hexdigest())')
            elif any('safe-edit.py' in a for a in command):
                code = 'from pathlib import Path; Path('+repr(command[-2])+').write_bytes(Path('+repr(command[-1])+').read_bytes())'
            return isolate.guarded_popen([sys.executable, '-c', code], **kwargs)
        args = argparse.Namespace(directory=fixture.directory, agent='Codex', repo=fixture.repo, model='fixture')
        with patch.object(position, 'guarded_popen', side_effect=external), patch.object(position, 'verify', return_value={'run_id':'run1'}), patch.dict(os.environ, PILOT_ISOLATION_STATE=str(fixture.root/'baloot-state')):
            self.assertEqual(position.acquire(args, time.monotonic()+10), 0)
        self.assertTrue((fixture.directory/'codex-position.md').is_file())
        # A completed setup phase cannot reset the shared acquisition deadline.
        (fixture.directory/'codex-position.md').unlink()
        def slow_setup(command, **kwargs):
            return isolate.guarded_popen([sys.executable, '-c', 'import time; time.sleep(5)'], **kwargs)
        with patch.object(position, 'guarded_popen', side_effect=slow_setup), self.assertRaises(subprocess.TimeoutExpired):
            position.acquire(args, time.monotonic()+.25)
        self.assertFalse((fixture.directory/'codex-position.md').exists())

    def test_G118_real_pressure_parser_positive_malformed_missing_nonfinite_and_recovery(self):
        gov = load(ROOT/'governor.py')
        good = 'some avg10=1.25 avg60=2.50 avg300=3.75 total=100\n'
        for text, healthy in ((good, True), ('full avg10=0 avg60=0 avg300=0 total=0\n', False),
                              ('some avg10=0 avg300=0 total=0\n', False),
                              (good.replace('2.50', 'nan'), False), (good.replace('3.75', '101'), False),
                              (good.replace('1.25', 'garbled'), False), (good, True)):
            with patch('builtins.open', mock_open(read_data=text)):
                observed = gov.psi('cpu', 'some')
            self.assertEqual(observed['avg60'], 2.5 if healthy else None)
            metrics = dict(cpu10=observed['avg10'], cpu60=observed['avg60'], mem60=0, io60=0, load1=0)
            state, reasons, *_ = gov.decision(metrics, dict(level='green', calm=0, since=1), 8, 100)
            self.assertEqual(state['level'], 'green' if healthy else 'red')
            if not healthy:self.assertTrue(any('unknown pressure' in reason for reason in reasons))
        with patch('builtins.open', side_effect=FileNotFoundError):
            self.assertEqual(gov.psi('cpu', 'some'), dict.fromkeys(('avg10', 'avg60', 'avg300')))

    def test_G118_active_keyed_unit_protects_same_run_and_retires_prior_run(self):
        reap = reap_fixture.reap
        now = time.time(); uptime = 7*86400; boot = now-uptime; start = now-2*86400
        row = (999999, '/tmp/baloot-runs/private/repo', ['node', '--test', 'fixture'], reap_fixture.UNIT, start)
        def observe(active, since):
            return subprocess.CompletedProcess([], 0, 'ActiveState='+active+'\nInactiveExitTimestampMonotonic='+str(int(since*1e6))+'\n', '')
        with tempfile.TemporaryDirectory() as td, patch.object(reap, 'LOG', td+'/log'), patch.object(reap, 'CLOG', td+'/cleanup'), \
                patch.object(time, 'monotonic', return_value=uptime):
            for active, since, expected in (('active', max(0, start-boot-1), []), ('active', time.monotonic(), [999999]), ('inactive', 0, [999999])):
                with patch.object(reap.subprocess, 'run', return_value=observe(active, since)):
                    result = reap.orphans(True, now=now, ps=[row], unit_state=reap.unit_active_since)
                self.assertEqual(result, expected)
            with patch.object(reap.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, 'malformed', '')):
                self.assertEqual(reap.orphans(True, now=now, ps=[row], unit_state=reap.unit_active_since), [])

    def test_G118_dependency_parser_into_full_health_check_and_recovery(self):
        from sup.tests.host_deps_fixture import healthy as healthy_report
        healthy = healthy_report()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); state = root/'baloot-state'; state.mkdir(); (root/'rules').mkdir()
            (root/'rules/standing-lessons.md').write_text('1. A sufficiently detailed fixture lesson to remain valid.\n')
            (state/'host-deps-sknana.txt').write_text(healthy)
            (root/'baloot-log.txt').write_text(''); (state/'sknana-log.txt').write_text('')
            (state/'nochange-owner-since').touch()
            for report, valid in ((healthy, True), (healthy+'malformed line\n', False), (healthy+healthy.splitlines()[0]+'\n', False), (healthy, True)):
                if not valid:
                    with self.assertRaisesRegex(ValueError, 'invalid/duplicate'):health.parse_deps(report)
                def command(argv, **kwargs):
                    return subprocess.CompletedProcess(argv, 0, report if str(argv[-1]).endswith('host-deps.sh') else '', '')
                with patch.object(health, 'A', str(root)), patch.object(health, 'S', str(state)), patch.object(health, 'TASKS', td), patch.object(health.subprocess, 'run', side_effect=command):
                    alerts = health.check()
                self.assertEqual('host-deps' not in alerts, valid)
                if not valid:self.assertEqual(alerts['host-deps'][0], 'CRIT')

    def test_G120_real_acceptance_receipt_releases_only_the_exact_packet(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); (root/'sup').mkdir(); (root/'baloot-state').mkdir()
            packet = root/'packet.md'
            packet.write_text('# PRIORITY TASK\nTASK_CODE: SAFE\nEXPECTED_FILES: ["docs/guide.md"]\n')
            install_helpers(root/'sup')
            shutil.copytree(ROOT/'sup/repair_lifecycle',root/'sup/repair_lifecycle',dirs_exist_ok=True)
            for name in ('accept-packet.sh', 'queue-gate.sh', 'packet-hash.sh', 'verifier-slice-check.py', 'nochange_preflight.py','task_terminal.py','task_custody.py','pr_lifecycle.py','claim_identity.py'):
                text = (ROOT/'sup'/name).read_text().replace('/home/khalid/work/baloot-autopilot3', str(root))
                text = text.replace('/home/khalid/work/baloot-platform', str(root))
                text = text.replace('/home/khalid/work/codex-tasks/devtools/overlapcheck.py', str(root/'overlap.py'))
                (root/'sup'/name).write_text(text)
            (root/'overlap.py').write_text('print("RESULT: CLEAR")\n')
            def gate():return subprocess.run(['bash', str(root/'sup/queue-gate.sh'), str(packet)], capture_output=True, text=True, timeout=10)
            self.assertNotEqual(gate().returncode, 0)
            original = packet.read_bytes()
            accepted = subprocess.run(['bash', str(root/'sup/accept-packet.sh'), str(packet), 'Resolved scope gap in recorded #1527 decision'], capture_output=True, text=True, timeout=10)
            self.assertEqual(accepted.returncode, 0, accepted.stderr)
            self.assertEqual(packet.read_bytes(), original)
            self.assertEqual(len(list((root/'baloot-state/packet-ok').iterdir())), 1)
            self.assertEqual(gate().returncode, 0)
            packet.write_bytes(original+b'Additional required work.\n')
            self.assertNotEqual(gate().returncode, 0)


if __name__ == '__main__': unittest.main()
