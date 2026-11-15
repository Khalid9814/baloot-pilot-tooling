"""Hosted parity tests use actual governor snapshots and the shared load policy."""
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from sup.tests import test_plan_remedy as fixtures
from sup.tests import test_issue02_scheduling as scheduling_fixture
import governor_snapshot
import plan_remedy
from agreement_producer_parts import remedy_pressure


def observation(state, level, now):
    slots, workers = governor_snapshot.LEVELS[level]
    (state/'load-level').write_text(f'LEVEL={level}\nSLOTS={slots}\nVITEST_WORKERS={workers}\n'
                                  f'UPDATED={now}\nSINCE=1\nGENERATION={"a"*32}\nREASON=fixture {level}\n')


class PressurePolicy(unittest.TestCase):
    def fixture(self, remedy='AGREEMENT'):
        f = fixtures.RemedyTests(); f.setUp(); self.addCleanup(f.doCleanups)
        f.a.count = 3; f.a.plan_next_command_json = None
        f.request(remedy); f.evidence()
        f.load.side_effect = fixtures.ORIGINAL_LOAD_ALLOWED
        f.capacity.side_effect = fixtures.ORIGINAL_RECOVERY_CAPACITY
        f.stack.enter_context(patch('agreement_inputs.generate', return_value={}))
        return f

    def enter(self, f, entrance):
        return f.run_tick() if entrance == 'prep' else scheduling_fixture.SchedulerPolicy.schedule(self, f)

    def test_actual_observed_red_yellow_green_policy_matches_both_entrances(self):
        for entrance in ('prep', 'advisory'):
            for level in ('red', 'yellow', 'green'):
                with self.subTest(entrance=entrance, level=level):
                    f = self.fixture(); observation(f.a.state, level, 10000)
                    with patch.object(plan_remedy.time, 'time', return_value=10000): self.enter(f, entrance)
                    self.assertEqual(f.child.call_count, int(level == 'green'))
                    if level == 'green': continue
                    observation(f.a.state, level, 14000)
                    with patch.object(plan_remedy.time, 'time', return_value=14000): self.enter(f, entrance)
                    self.assertEqual(f.child.call_count, int(level == 'yellow'))

    def test_aged_missing_stale_future_observations_need_fresh_governor_before_work(self):
        for entrance in ('prep', 'advisory'):
            for unavailable in ('missing', 'stale', 'future'):
                with self.subTest(entrance=entrance, unavailable=unavailable):
                    f = self.fixture()
                    if unavailable != 'missing': observation(f.a.state, 'green', 9000 if unavailable == 'stale' else 99999)
                    with patch.object(plan_remedy.time, 'time', return_value=10000): self.enter(f, entrance)
                    f.child.assert_not_called()
                    def refreshed(root, state):
                        self.assertEqual((root, state), (f.a.root, f.a.state))
                        observation(f.a.state, 'yellow', 14000)
                        # Recovery is still protected by the same reservation.
                        with plan_remedy.reservation(f.a.state, 'OTHER') as held: self.assertIsNone(held)
                        return True
                    with patch.object(plan_remedy.time, 'time', return_value=14000), patch.object(remedy_pressure, 'refresh_observation', side_effect=refreshed) as refresh:
                        self.enter(f, entrance)
                    refresh.assert_called_once(); self.assertEqual(f.child.call_count, 1)

    def test_aged_dry_run_uses_same_fresh_capacity_requirement(self):
        f = self.fixture('DRY_RUN')
        with patch.object(plan_remedy.time, 'time', return_value=10000): f.run_tick()
        f.child.assert_not_called()
        def refresh(root, state): observation(f.a.state, 'yellow', 14000); return True
        with patch.object(plan_remedy.time, 'time', return_value=14000), patch.object(remedy_pressure, 'refresh_observation', side_effect=refresh):
            f.run_tick()
        self.assertEqual(f.child.call_count, 1)
        self.assertIn('packet-dryrun.sh', ' '.join(f.child.call_args.args[0]))

    def test_failed_or_red_refresh_never_spends_worker_attempt_and_cooldown_is_shared(self):
        f = self.fixture(); f.request('AGREEMENT', 2); f.evidence(2)
        with patch.object(plan_remedy.time, 'time', return_value=10000): f.run_tick()
        for returns_red in (False, True):
            with self.subTest(returns_red=returns_red):
                (f.a.state/'load-level').unlink(missing_ok=True)
                (f.a.state/'plan-remedy-recovery.json').unlink(missing_ok=True)
                def refresh(root, state):
                    if returns_red: observation(f.a.state, 'red', 14000)
                    return returns_red
                with patch.object(plan_remedy.time, 'time', return_value=14000), patch.object(remedy_pressure, 'refresh_observation', side_effect=refresh) as attempt:
                    f.run_tick()
                self.assertEqual(attempt.call_count, 1)
                f.child.assert_not_called()
                self.assertEqual(list((f.a.state/'plan-remedy-attempts').glob('*.json')), [])

    def test_stale_health_identity_is_stable_while_exact_state_age_advances(self):
        f = self.fixture(); observation(f.a.state, 'green', 9000)
        messages = []
        for now in (10000, 10060):
            with patch.object(plan_remedy.time, 'time', return_value=now):
                self.assertFalse(plan_remedy.load_allowed(f.a.state, 'AGREEMENT', 'X1'))
            detail = json.loads((f.a.state/'plan-remedy-pressure.json').read_text())['X1:AGREEMENT']
            self.assertEqual(detail['observation']['age_seconds'], now-9000)
            messages.append(governor_snapshot.alerts(f.a.state/'load-level', now))
        self.assertEqual(messages[0], messages[1])
        self.assertIn('stale>300s', messages[0]['governor-observation'][1])

    def test_refresh_passes_exact_alternate_state_to_governor(self):
        f = self.fixture()
        with patch.object(remedy_pressure.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run:
            self.assertTrue(remedy_pressure.refresh_observation(f.a.root, f.a.state))
        argv = run.call_args.args[0]
        self.assertEqual(argv[argv.index('--root')+1], str(f.a.root))
        self.assertEqual(argv[argv.index('--state')+1], str(f.a.state))
        self.assertFalse((f.a.root/'baloot-state').exists())

    def test_landed_runtime_bind_alias_uses_only_identical_contained_state(self):
        f = self.fixture()
        deployment = f.a.root/'deployment'
        root = deployment/'current/baloot-autopilot3'; root.mkdir(parents=True)
        state = deployment/'runtime/baloot-state'; state.mkdir(parents=True)
        contained = root/'baloot-state'; contained.mkdir()
        # Model only stat identity of run-landed's two declared bind targets;
        # this hosted unit test does not perform a mount or qualify isolation.
        original = Path.samefile
        def samefile(path, other):
            if path == contained and Path(other) == state: return True
            return original(path, other)
        with patch.object(Path, 'samefile', samefile), patch.object(remedy_pressure.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run:
            self.assertTrue(remedy_pressure.refresh_observation(root, state))
        argv = run.call_args.args[0]
        self.assertEqual(argv[argv.index('--state')+1], str(contained))
        self.assertEqual(argv[argv.index('--root')+1], str(root))
        # A similarly named but different outside directory grants no write.
        with patch.object(remedy_pressure.subprocess, 'run') as run:
            self.assertFalse(remedy_pressure.refresh_observation(root, state))
            run.assert_not_called()
        contained.rmdir(); contained.symlink_to(state, target_is_directory=True)
        with patch.object(remedy_pressure.subprocess, 'run') as run:
            self.assertFalse(remedy_pressure.refresh_observation(root, state))
            run.assert_not_called()

    def test_governor_writer_honors_alternate_state_and_refuses_unapproved_paths(self):
        f = self.fixture()
        script = Path(__file__).resolve().parents[2]/'governor.py'
        env = dict(os.environ, BALOOT_GOV_TEST='cpu10=0,cpu60=0,mem60=0,io60=0,load1=0')
        result = subprocess.run([sys.executable, str(script), '--root', str(f.a.root), '--state', str(f.a.state)],
                                env=env, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((f.a.state/'load-level').is_file())
        self.assertTrue((f.a.state/'watchdog/gov.json').is_file())
        self.assertFalse((f.a.root/'baloot-state').exists())
        original = (f.a.state/'load-level').read_bytes()
        link = f.a.root/'state-link'; link.symlink_to(f.a.state, target_is_directory=True)
        outside = f.a.root.parent/(f.a.root.name+'-outside-state')
        for selected in (link, outside):
            with self.subTest(selected=selected):
                result = subprocess.run([sys.executable, str(script), '--root', str(f.a.root), '--state', str(selected)],
                                        env=env, capture_output=True, text=True, timeout=15)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual((f.a.state/'load-level').read_bytes(), original)
                self.assertFalse((f.a.root/'baloot-state').exists())
                self.assertFalse(outside.exists())

    def test_observation_age_reason_and_oldest_wait_survive_oscillation(self):
        f = self.fixture(); observation(f.a.state, 'green', 9000)
        with patch.object(plan_remedy.time, 'time', return_value=10000):
            self.assertFalse(plan_remedy.load_allowed(f.a.state, 'AGREEMENT', 'X1'))
        row = governor_snapshot.decision(f.a.state/'load-level', 10000)
        self.assertEqual(row['status'], 'stale'); self.assertEqual(row['age_seconds'], 1000)
        self.assertEqual(row['last_reason'], 'fixture green')
        observation(f.a.state, 'red', 14000)
        with patch.object(plan_remedy.time, 'time', return_value=14000):
            self.assertFalse(plan_remedy.load_allowed(f.a.state, 'AGREEMENT', 'X1'))
            self.assertFalse(plan_remedy.load_allowed(f.a.state, 'DRY_RUN', 'X2'))
        alerts = governor_snapshot.alerts(f.a.state/'load-level', 14000)
        self.assertIn('remedy-starvation', alerts)
        self.assertIn('X1:AGREEMENT', alerts['remedy-starvation'][1])
        exact = json.loads((f.a.state/'plan-remedy-pressure.json').read_text())['X1:AGREEMENT']
        self.assertEqual(exact['deferred_age'], 4000)
        with patch.object(plan_remedy.time, 'time', return_value=14060):
            self.assertFalse(plan_remedy.load_allowed(f.a.state, 'AGREEMENT', 'X1'))
        exact = json.loads((f.a.state/'plan-remedy-pressure.json').read_text())['X1:AGREEMENT']
        self.assertEqual(exact['deferred_age'], 4060)
        self.assertEqual(exact['observation']['age_seconds'], 60)
        self.assertEqual(alerts, governor_snapshot.alerts(f.a.state/'load-level', 14060))
        observation(f.a.state, 'yellow', 14061)
        with patch.object(plan_remedy.time, 'time', return_value=14061):
            self.assertTrue(plan_remedy.load_allowed(f.a.state, 'AGREEMENT', 'X1'))
        self.assertNotIn('remedy-starvation', governor_snapshot.alerts(f.a.state/'load-level', 14061))


    def test_capacity_rechecks_snapshot_changed_between_gates_in_both_entrances(self):
        for entrance in ('prep','advisory'):
            for changed in ('red','missing','stale'):
                with self.subTest(entrance=entrance,changed=changed):
                    f=self.fixture();observation(f.a.state,'green',10000)
                    def first_gate(state,remedy,sid):
                        ready=fixtures.ORIGINAL_LOAD_ALLOWED(state,remedy,sid)
                        if changed=='missing':(state/'load-level').unlink()
                        else:observation(state,'red' if changed=='red' else 'green',10000 if changed=='red' else 9000)
                        return ready
                    f.load.side_effect=first_gate
                    with patch.object(plan_remedy.time,'time',return_value=10000),patch.object(remedy_pressure,'refresh_observation') as refresh:
                        self.enter(f,entrance)
                    f.child.assert_not_called();refresh.assert_not_called()
                    self.assertEqual(list((f.a.state/'plan-remedy-attempts').glob('*.json')),[])
                    row=json.loads((f.a.state/'plan-remedy-pressure.json').read_text())['X1:AGREEMENT']
                    self.assertFalse(row['allowed']);self.assertEqual(row['first_deferred'],10000)

    def test_green_to_yellow_recheck_preserves_dryrun_and_agreement_cost(self):
        for operation in ('DRY_RUN','AGREEMENT'):
            with self.subTest(operation=operation):
                f=self.fixture(operation);observation(f.a.state,'green',10000)
                def first_gate(state,remedy,sid):
                    ready=fixtures.ORIGINAL_LOAD_ALLOWED(state,remedy,sid)
                    observation(state,'yellow',10000)
                    return ready
                f.load.side_effect=first_gate
                with patch.object(plan_remedy.time,'time',return_value=10000):f.run_tick()
                self.assertEqual(f.child.call_count,int(operation=='DRY_RUN'))
                row=json.loads((f.a.state/'plan-remedy-pressure.json').read_text())['X1:'+operation]
                self.assertEqual(row['allowed'],operation=='DRY_RUN')

    def test_aged_yellow_admission_cannot_cross_new_red_and_keeps_first_wait(self):
        f=self.fixture();observation(f.a.state,'yellow',10000)
        with patch.object(plan_remedy.time,'time',return_value=10000):f.run_tick()
        observation(f.a.state,'yellow',14000)
        def first_gate(state,remedy,sid):
            ready=fixtures.ORIGINAL_LOAD_ALLOWED(state,remedy,sid);self.assertTrue(ready)
            observation(state,'red',14000);return ready
        f.load.side_effect=first_gate
        with patch.object(plan_remedy.time,'time',return_value=14000):f.run_tick()
        f.child.assert_not_called()
        row=json.loads((f.a.state/'plan-remedy-pressure.json').read_text())['X1:AGREEMENT']
        self.assertEqual((row['first_deferred'],row['deferred_age']),(10000,4000))
        self.assertFalse(row['allowed'])

    def test_missing_pressure_row_never_grants_capacity_even_with_green_snapshot(self):
        f=self.fixture();observation(f.a.state,'green',10000)
        with patch.object(plan_remedy.time,'time',return_value=10000):
            self.assertTrue(plan_remedy.load_allowed(f.a.state,'AGREEMENT','X1'))
            (f.a.state/'plan-remedy-pressure.json').unlink()
            with patch.object(remedy_pressure,'refresh_observation') as refresh:
                self.assertFalse(remedy_pressure.recovery_capacity(f.a.root,f.a.state,'X1','AGREEMENT',plan_remedy.atomic_json))
            refresh.assert_not_called()
        f.child.assert_not_called()

    def test_health_rechecks_new_level_without_dispatch_and_ignores_cached_allowance(self):
        f=self.fixture();observation(f.a.state,'red',10000)
        with patch.object(plan_remedy.time,'time',return_value=10000):
            self.assertFalse(plan_remedy.load_allowed(f.a.state,'AGREEMENT','X1'))
        observation(f.a.state,'red',14000)
        blocked=governor_snapshot.alerts(f.a.state/'load-level',14000)
        self.assertIn('remedy-starvation',blocked)
        observation(f.a.state,'green',14001)
        self.assertNotIn('remedy-starvation',governor_snapshot.alerts(f.a.state/'load-level',14001))
        with patch.object(plan_remedy.time,'time',return_value=14001):
            self.assertTrue(plan_remedy.load_allowed(f.a.state,'AGREEMENT','X1'))
        saved=(f.a.state/'plan-remedy-pressure.json').read_bytes()
        observation(f.a.state,'red',14002)
        current=governor_snapshot.alerts(f.a.state/'load-level',14002)
        self.assertEqual(current,blocked)
        self.assertEqual((f.a.state/'plan-remedy-pressure.json').read_bytes(),saved)
        observation(f.a.state,'yellow',14003)
        self.assertNotIn('remedy-starvation',governor_snapshot.alerts(f.a.state/'load-level',14003))
        self.assertEqual(json.loads((f.a.state/'plan-remedy-deferred.json').read_text())['X1:AGREEMENT'],10000)

    def test_recovery_cooldown_expires_without_spending_worker_attempts(self):
        f=self.fixture()
        with patch.object(plan_remedy.time,'time',return_value=10000):f.run_tick()
        with patch.object(remedy_pressure,'refresh_observation',return_value=False) as refresh:
            for now,expected in ((14000,1),(14059,1),(14060,2)):
                with patch.object(plan_remedy.time,'time',return_value=now):f.run_tick()
                self.assertEqual(refresh.call_count,expected)
        f.child.assert_not_called()
        self.assertEqual(list((f.a.state/'plan-remedy-attempts').glob('*.json')),[])

    def test_malformed_pressure_rows_block_both_entrances_and_remain_visible(self):
        for entrance in ('prep','advisory'):
            for invalid in ([],['row'],'invalid',True,None,{'observation':[]},
                            {'allowed':'yes'},{'remedy':[]},{'starvation_seconds':float('nan')},
                            {'deferred_age':float('inf')},{'observation':{'age_seconds':10**400}}):
                with self.subTest(entrance=entrance,invalid=invalid):
                    f=self.fixture();observation(f.a.state,'green',10000)
                    path=f.a.state/'plan-remedy-pressure.json'
                    raw=json.dumps({'X1:AGREEMENT':invalid});path.write_text(raw)
                    with patch.object(plan_remedy.time,'time',return_value=10000),patch.object(remedy_pressure,'refresh_observation') as refresh:
                        with self.assertRaises(ValueError):self.enter(f,entrance)
                    f.child.assert_not_called();refresh.assert_not_called()
                    self.assertEqual(path.read_text(),raw)
                    self.assertFalse((f.a.state/'plan-remedy-deferred.json').exists())
                    self.assertEqual(list((f.a.state/'plan-remedy-attempts').glob('*.json')),[])
                    alerts=governor_snapshot.alerts(f.a.state/'load-level',10000)
                    self.assertEqual(alerts['remedy-pressure-observation'][0],'WARN')
                    self.assertIn('unavailable: ValueError',alerts['remedy-pressure-observation'][1])
                    self.assertNotIn('remedy-starvation',alerts)
                    self.assertEqual(path.read_text(),raw)

    def test_pressure_corruption_between_gates_is_refused_before_any_effect(self):
        for entrance in ('prep','advisory'):
            for invalid in ([],['row'],'invalid',None):
                with self.subTest(entrance=entrance,invalid=invalid):
                    f=self.fixture();observation(f.a.state,'green',10000)
                    path=f.a.state/'plan-remedy-pressure.json';raw=json.dumps({'X1:AGREEMENT':invalid})
                    def first_gate(state,remedy,sid):
                        ready=fixtures.ORIGINAL_LOAD_ALLOWED(state,remedy,sid)
                        self.assertTrue(ready);path.write_text(raw);return ready
                    f.load.side_effect=first_gate
                    with patch.object(plan_remedy.time,'time',return_value=10000),patch.object(remedy_pressure,'refresh_observation') as refresh:
                        with self.assertRaises(ValueError):self.enter(f,entrance)
                    f.child.assert_not_called();refresh.assert_not_called()
                    self.assertEqual(path.read_text(),raw)
                    self.assertEqual(list((f.a.state/'plan-remedy-attempts').glob('*.json')),[])
                    self.assertEqual(governor_snapshot.alerts(f.a.state/'load-level',10000)['remedy-pressure-observation'][0],'WARN')

    def test_invalid_defer_times_are_not_repaired_into_silent_new_waits(self):
        for entrance in ('prep','advisory'):
            for invalid in (float('nan'),float('inf'),float('-inf'),10**400,True,None,[],{},'old',0,-1,10001):
                with self.subTest(entrance=entrance,invalid=invalid):
                    f=self.fixture();observation(f.a.state,'red',10000)
                    path=f.a.state/'plan-remedy-deferred.json';raw=json.dumps({'X1:AGREEMENT':invalid})
                    path.write_text(raw)
                    with patch.object(plan_remedy.time,'time',return_value=10000),patch.object(remedy_pressure,'refresh_observation') as refresh:
                        with self.assertRaises(ValueError):self.enter(f,entrance)
                    f.child.assert_not_called();refresh.assert_not_called()
                    self.assertEqual(path.read_text(),raw)
                    self.assertFalse((f.a.state/'plan-remedy-pressure.json').exists())
                    self.assertEqual(list((f.a.state/'plan-remedy-attempts').glob('*.json')),[])
                    alerts=governor_snapshot.alerts(f.a.state/'load-level',10000)
                    self.assertEqual(alerts['remedy-pressure-observation'][0],'WARN')
                    self.assertNotIn('remedy-starvation',alerts)
                    self.assertEqual(path.read_text(),raw)

    def test_invalid_recovery_time_cannot_bypass_refresh_cooldown(self):
        f=self.fixture()
        with patch.object(plan_remedy.time,'time',return_value=10000):f.run_tick()
        for invalid in (float('nan'),float('inf'),float('-inf'),[],True,10**400):
            with self.subTest(invalid=invalid):
                path=f.a.state/'plan-remedy-recovery.json';raw=json.dumps({'attempted':invalid});path.write_text(raw)
                with patch.object(plan_remedy.time,'time',return_value=14000),patch.object(remedy_pressure,'refresh_observation') as refresh:
                    with self.assertRaises(ValueError):f.run_tick()
                f.child.assert_not_called();refresh.assert_not_called()
                self.assertEqual(path.read_text(),raw)
                self.assertEqual(list((f.a.state/'plan-remedy-attempts').glob('*.json')),[])


if __name__ == '__main__': unittest.main()
