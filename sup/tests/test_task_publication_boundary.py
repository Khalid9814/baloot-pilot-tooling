"""Hosted qualification proposals for actual Task GO and UUID custody boundaries.

No test in this file creates provider/merge/Completion authority. The declared
external command writes private markers after checking actual saved child IDs.
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import signal
import unittest

import psutil
from sup.tests.task_publication_fixture import PublicationFixture
from repair_lifecycle.records import digest


class TaskPublicationBoundary(unittest.TestCase):
    def fixture(self, *, bound=False):
        fixture = PublicationFixture(self)
        if bound:
            fixture.bind()
        return fixture

    def test_actual_initial_child_is_registered_before_go_with_code_owned_identity(self):
        f = self.fixture()
        result = f.run(pid=os.getpid() + 1000000)
        self.assertEqual(result.returncode, 0, result.stderr)
        effect = json.loads(f.marker.read_bytes())
        row = f.rows()[0]
        self.assertNotEqual(row['identity']['pid'], os.getpid())
        self.assertNotEqual(row['identity']['pid'], os.getpid() + 1000000)
        self.assertEqual(row['identity']['pid'], effect['pid'])
        self.assertEqual(row['identity']['boot'], effect['boot'])
        self.assertEqual(row['identity']['created'], effect['created'])
        self.assertEqual(row['group'], effect['group'])
        self.assertEqual(effect['record']['phase'], 'registered')
        self.assertEqual(row['phase'], 'completed')
        self.assertEqual(row['packet_sha256'], hashlib.sha256(f.packet.encode()).hexdigest())
        binding=f.task['producer_binding']
        self.assertEqual(f.task['producer_binding_sha256'],digest(binding))
        self.assertEqual(binding['actor']['pid'],os.getpid())
        self.assertEqual(binding['source_fd'],f.source_fd)
        self.assertEqual(binding['source_profile_digest'],f.task['source_profile_ref']['digest'])

    def test_all_typed_effect_kinds_use_the_actual_same_before_go_boundary(self):
        f = self.fixture()
        for kind in ('publish', 'create', 'admission', 'bind-locks', 'writer'):
            with self.subTest(kind=kind):
                result = f.run(kind=kind)
                self.assertEqual(result.returncode, 0, result.stderr)
                effect = json.loads(f.marker.read_bytes())
                self.assertEqual(effect['record']['kind'], kind)
                self.assertEqual(effect['record']['phase'], 'registered')
                self.assertEqual(effect['record']['identity']['pid'], effect['pid'])
                f.marker.unlink()
        self.assertEqual({row['kind'] for row in f.rows()},
                         {'publish', 'create', 'admission', 'bind-locks', 'writer'})

    def test_actual_bound_child_requires_both_task_and_exact_pr_claim(self):
        f = self.fixture(bound=True)
        result = f.run(bound=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        row = f.rows()[0]
        self.assertEqual(row['claim']['generation'], f.claim_generation)
        self.assertEqual(row['pr'], 7)
        self.assertEqual(row['phase'], 'completed')
        self.assertEqual(json.loads(f.marker.read_bytes())['record']['phase'], 'registered')
        f.marker.unlink()
        f.claim_generation = 'f' * 32
        refused = f.run(bound=True)
        self.assertNotEqual(refused.returncode, 0)
        self.assertFalse(f.marker.exists())
        self.assertEqual(len(f.rows()), 1)

    def test_initial_and_bound_closing_refuse_new_go_without_creating_effect(self):
        for bound in (False, True):
            with self.subTest(bound=bound):
                f = self.fixture(bound=bound)
                with f.mutex():
                    f.closing_negative_fixture()
                result = f.run(bound=bound)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(f.marker.exists())
                self.assertEqual(f.rows(), [])

    def test_closing_wins_while_actual_child_waits_for_go_behind_claim_mutex(self):
        for bound in (False, True):
            with self.subTest(bound=bound):
                f = self.fixture(bound=bound)
                with f.mutex():
                    coordinator = f.launch(bound=bound)
                    children = f.wait(lambda: psutil.Process(coordinator.pid).children(), 'actual blocked child')
                    self.assertEqual(len(children), 1)
                    self.assertFalse(f.marker.exists())
                    self.assertEqual(f.rows(), [])
                    f.closing_negative_fixture()
                stdout, stderr = coordinator.communicate(timeout=10)
                self.assertNotEqual(coordinator.returncode, 0, stdout + stderr)
                self.assertFalse(f.marker.exists())
                self.assertEqual(f.rows(), [])

    def test_shadow_default_cannot_execute_or_poison_future_activation(self):
        f = self.fixture()
        f.env.pop('BALOOT2_SHADOW')
        refused = f.run()
        self.assertNotEqual(refused.returncode, 0)
        self.assertFalse(f.marker.exists())
        self.assertEqual(f.rows(), [])
        f.env['BALOOT2_SHADOW'] = '0'
        active = f.run()
        self.assertEqual(active.returncode, 0, active.stderr)
        self.assertEqual(len(f.rows()), 1)
        self.assertTrue(f.marker.exists())

    def test_dead_coordinator_with_actual_live_child_retains_execution_custody(self):
        f = self.fixture(bound=True)
        coordinator = f.launch(bound=True, mode='wait')
        effect = f.effect()
        self.assertNotEqual(effect['pid'], coordinator.pid)
        coordinator.send_signal(signal.SIGKILL)
        coordinator.wait(timeout=5)
        self.assertEqual(coordinator.returncode, -signal.SIGKILL)
        self.assertTrue(psutil.pid_exists(effect['pid']))
        self.assertEqual(f.rows()[0]['phase'], 'registered')
        held = f.drain()
        self.assertNotEqual(held.returncode, 0)
        self.assertIn('live or unknown', held.stderr)
        self.assertTrue(f.marker.exists())
        f.release.touch()
        f.wait(lambda: not psutil.pid_exists(effect['pid']) or
               psutil.Process(effect['pid']).status() == psutil.STATUS_ZOMBIE, 'actual child stop')
        resumed = f.drain()
        self.assertEqual(resumed.returncode, 0, resumed.stderr)
        self.assertEqual(f.rows()[0]['phase'], 'registered')  # no invented completion receipt

    def test_exited_leader_with_actual_same_group_child_remains_uncertain(self):
        f = self.fixture(bound=True)
        result = f.run(bound=True, mode='fork')
        self.assertNotEqual(result.returncode, 0)
        effect = json.loads(f.marker.read_bytes())
        descendant_path = Path(str(f.marker) + '.descendant')
        descendant = f.wait(lambda: json.loads(descendant_path.read_bytes()) if descendant_path.exists() else None,
                            'actual same-group descendant')
        self.assertEqual(descendant['group'], effect['group'])
        self.assertNotEqual(descendant['pid'], effect['pid'])
        self.assertEqual(f.rows()[0]['phase'], 'uncertain')
        held = f.drain()
        self.assertNotEqual(held.returncode, 0)
        self.assertIn('live or unknown', held.stderr)
        f.release.touch()
        f.wait(lambda: not psutil.pid_exists(descendant['pid']) or
               psutil.Process(descendant['pid']).status() == psutil.STATUS_ZOMBIE, 'actual group stop')
        resumed = f.drain()
        self.assertEqual(resumed.returncode, 0, resumed.stderr)
        self.assertEqual(f.rows()[0]['phase'], 'uncertain')

    def test_stale_initial_holder_context_cannot_start_an_actual_effect(self):
        f = self.fixture()
        stale = copy.deepcopy(f.context)
        stale['generation'] = 'f' * 32
        result = f.run(context=stale)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(f.marker.exists())
        self.assertEqual(f.rows(), [])

    def test_actual_custody_cli_rejects_protocol_lock_snapshot_and_identity_mutation(self):
        f = self.fixture()
        original = f.task_path().read_bytes()
        for fields in (dict(effect_protocol='task-publication-v1'), dict(lock_rows=[]),
                       dict(generation='f' * 32), dict(packet=f.packet + 'changed\n'),
                       dict(identity={}), dict(task_code='FOREIGN')):
            with self.subTest(fields=fields):
                result = f.update(fields)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('immutable task custody fields', result.stderr)
                self.assertEqual(f.task_path().read_bytes(), original)

    def test_old_task_cannot_gain_go_protocol_through_generic_update(self):
        f = self.fixture()
        old = json.loads(f.task_path().read_bytes())
        old.pop('effect_protocol')
        f.task_path().write_text(json.dumps(old))  # negative legacy storage fixture
        original = f.task_path().read_bytes()
        result = f.update(dict(effect_protocol='task-publication-v1'))
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(f.task_path().read_bytes(), original)

    def test_new_generation_rejects_old_update_and_original_effect_context(self):
        f = self.fixture()
        old = copy.deepcopy(f.task)
        old_env = dict(f.env)
        released = f.update(dict(phase='released'))
        self.assertEqual(released.returncode, 0, released.stderr)
        reserved = f.custody('reserve', 'khalidWorks', str(os.getpid()), text=f.packet)
        self.assertEqual(reserved.returncode, 0, reserved.stderr)
        newer = json.loads(reserved.stdout)
        self.assertNotEqual(newer['generation'], old['generation'])
        original = f.task_path().read_bytes()
        stale_update = f.update(dict(phase='branching'), generation=old['generation'], env=old_env)
        self.assertNotEqual(stale_update.returncode, 0)
        self.assertEqual(f.task_path().read_bytes(), original)
        stale_effect = f.run(context=f.holder(old))
        self.assertNotEqual(stale_effect.returncode, 0)
        self.assertFalse(f.marker.exists())
        self.assertEqual(f.rows(), [])

    def test_closing_custody_cli_cannot_resurrect_or_replace_owner_projections(self):
        f = self.fixture()
        with f.mutex():
            f.closing_negative_fixture()
        original = f.task_path().read_bytes()
        for fields in (dict(phase='branching'), dict(phase='released'), dict(pr=7), dict(run='foreign')):
            with self.subTest(fields=fields):
                result = f.update(fields)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(f.task_path().read_bytes(), original)

    def test_actual_chooser_capture_and_release_preserve_same_name_time_new_uuid(self):
        f = self.fixture()
        # Existing declared offline plan/scope transport fixture supplies only
        # chooser inputs; actual evaluate, Locks, capture and release execute.
        result = f.run_code('''import json,sys
from sup.tests.test_plan_enforcement import Base,sl,PN
from plan_locks import Locks
from task_close.admission import captured
fixture=Base();fixture.setUp()
try:
 s=sl('CHOICE',1,lock_files=['docs/x.md']);packet=fixture.packet(s)
 env=fixture.env();env.reserve=True
 env.locks=Locks(fixture.root/'locks',100000,[],lambda _:None,lambda _:True,state=fixture.state)
 out=PN.evaluate(dict(slices=[s]),[],env)
 assert out['result']=='ADMIT',out
 admitted=out['slice'];original=captured(env,admitted,packet.read_bytes())
 assert len(original['rows'])==1
 row=original['rows'][0];path=env.locks.path(row['path'])
 assert env.acquired_rows[str(path)]==row
 with env.locks.transaction():path.unlink()
 env.locks.acquire('CHOICE',['docs/x.md'])
 replacement=env.locks.records()[0][1]
 assert replacement['slice_id']==row['slice_id'] and replacement['acquired']==row['acquired']
 assert replacement['lock_generation']!=row['lock_generation']
 try:captured(env,admitted,packet.read_bytes())
 except ValueError:pass
 else:raise AssertionError('replacement UUID was admitted from the old capture')
 PN.release_attempt(env)
 assert env.locks.records()[0][1]==replacement
 print(json.dumps(dict(original=row,replacement=replacement)))
finally:fixture.tearDown()
''')
        self.assertEqual(result.returncode, 0, result.stderr)
        value = json.loads(result.stdout)
        self.assertEqual(value['original']['slice_id'], value['replacement']['slice_id'])
        self.assertEqual(value['original']['acquired'], value['replacement']['acquired'])
        self.assertNotEqual(value['original']['lock_generation'], value['replacement']['lock_generation'])

    def test_closing_generation_cannot_be_overwritten_by_another_reserve(self):
        f = self.fixture()
        with f.mutex():
            f.closing_negative_fixture()
        original = f.task_path().read_bytes()
        refused = f.custody('reserve', 'khalidWorks', str(os.getpid()), text=f.packet)
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual(f.task_path().read_bytes(), original)

    def test_old_generation_messages_cannot_mutate_new_initial_job_or_projections(self):
        f = self.fixture()
        old_env = dict(f.env)
        released = f.update(dict(phase='released'))
        self.assertEqual(released.returncode, 0, released.stderr)
        reserved = f.custody('reserve', 'khalidWorks', str(os.getpid()), text=f.packet)
        self.assertEqual(reserved.returncode, 0, reserved.stderr)
        newer = json.loads(reserved.stdout)
        self.assertNotEqual(newer['generation'], f.task['generation'])
        # Negative pending-job storage fixture with the actual NEW generation.
        # It grants no provider, terminal, completion or publisher authority.
        job_code = """import json,sys
from pathlib import Path
from task_custody import INITIAL_FIELDS
from task_close import records
state=Path(sys.argv[1]);row=records.task(state,'PUB')
values={key:'' for key in INITIAL_FIELDS}
values.update(PLAN_NEXT='PUB',SLOT='1',W=str(state.parent/'baloot-runs/private'))
job=dict(task_code='PUB',generation=row['generation'],status='pending',attempt=0,values=values)
records.save(state/'initial-publications/PUB.json',job)
"""
        prepared = f.run_code(job_code)
        self.assertEqual(prepared.returncode, 0, prepared.stderr)
        job = f.state / 'initial-publications/PUB.json'
        original_job = job.read_bytes()
        original_task = f.task_path().read_bytes()
        calls = [('initial-start', ('PUB',)), ('initial-result', ('PUB', '1', 'private-stage')),
                 ('initial-hold', ('PUB', 'private-reason')), ('initial-done', ('PUB',)),
                 ('projection-register', ('PUB', newer['generation'], 'working-7')),
                 ('projection-cleanup', ('PUB', newer['generation'], 'working-7'))]
        for operation, args in calls:
            with self.subTest(operation=operation):
                result = f.custody(operation, *args, env=old_env)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(job.read_bytes(), original_job)
                self.assertEqual(f.task_path().read_bytes(), original_task)


if __name__ == '__main__':
    unittest.main()
