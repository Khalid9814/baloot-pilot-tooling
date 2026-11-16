"""Actual claim capability admission; no terminal or Completion authority forged."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from task_custody import reserve_task as reserve
from task_close import capability, records
from sup.tests import task_source_controller
from repair_lifecycle.records import lease_identity, read


class TaskClaimCapability(unittest.TestCase):
    def setUp(self):
        self.source_fd=task_source_controller.hold(self)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        self.packet = 'TASK_CODE: CAP\n'
        # New reserve must stamp this code-owned protocol itself. No fixture
        # upgrade of an old/untyped Task and no fabricated boot/start values.
        self.task = reserve(self.state, self.packet, 'khalidWorks', os.getpid())
        self.assertEqual(self.task.get('effect_protocol'), capability.PROTOCOL)
        with records.locked(self.state):
            self.task.update(pr=7, phase='bound')
            records.save(self.state / 'task-leases/CAP.json', self.task)

    def claim(self, endpoint=capability.ENDPOINT, pr=7):
        return subprocess.run(['bash', str(SUP / 'claim.sh'), endpoint, str(pr),
                               'khalidWorks', str(os.getpid())],
                              env=dict(os.environ, BALOOT_STATE=str(self.state)),
                              capture_output=True, text=True, timeout=10)

    def worker_claim(self):
        import psutil
        identity=psutil.Process(os.getpid())
        return subprocess.run(['bash',str(SUP/'claim.sh'),capability.ENDPOINT,'7','sknana',
                               str(os.getpid()),Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                               str(identity.create_time())],
                              env=dict(os.environ,BALOOT_STATE=str(self.state),
                                       SSH_CONNECTION='192.0.2.10 22222 192.0.2.1 22'),
                              capture_output=True,text=True,timeout=10)

    def marker(self):
        return self.state / 'claimlock-7' / capability.MARKER

    def actual_claim(self):
        generation = (self.state / 'claimlock-7/generation').read_text().strip()
        return lease_identity(self.state, 7, dict(host='khalidWorks', pid=os.getpid(), generation=generation))

    def inspected(self):
        with records.locked(self.state):
            return capability.enforce_no_legacy(self.state, self.task, 7)

    def test_old_endpoints_refuse_task_owned_admission_without_creating_claim(self):
        for endpoint in ('claim', 'claim-repair-v1'):
            response = self.claim(endpoint)
            self.assertNotEqual(response.returncode, 0, response.stdout)
            self.assertIn('task-capability-upgrade-required', response.stderr)
            self.assertFalse((self.state / 'claimlock-7').exists())
            self.assertFalse((self.state / 'lastclaim-7').exists())

    def test_new_endpoint_persists_exact_claim_and_current_task_capability(self):
        response = self.claim()
        self.assertEqual(response.returncode, 0, response.stderr)
        value = json.loads(self.marker().read_bytes())
        self.assertEqual(value, dict(schema='task-claim-capability/v1', protocol=capability.PROTOCOL,
                                    task=dict(task_code='CAP', generation=self.task['generation'],
                                              packet_sha256=hashlib.sha256(self.packet.encode()).hexdigest(),
                                              source_profile_ref=self.task['source_profile_ref']),
                                    claim=self.actual_claim()))
        self.assertEqual(response.stdout.strip(), value['claim']['generation'])
        self.assertTrue((self.state / 'claimlock-7/repair-protocol.json').is_file())
        receipt = self.inspected()
        self.assertEqual(receipt['receipts'][0]['kind'], 'exact-task-go-capable-claim')
        self.assertEqual(receipt['receipts'][0]['claim']['identity']['pid'], os.getpid())

    def test_worker_claim_uses_authenticated_session_and_defers_source_observation_to_go(self):
        response=self.worker_claim()
        self.assertEqual(response.returncode,0,response.stderr)
        marker=json.loads(self.marker().read_bytes())
        self.assertEqual(marker['claim']['host'],'sknana')
        self.assertEqual(marker['claim']['pid'],os.getpid())

    def test_unbound_worker_holder_carries_authenticated_canonical_packet(self):
        from task_close.publishers import worker_projection_holder
        worker=dict(self.task,host='sknana')
        holder=worker_projection_holder(self.state,worker,None,None,1)
        self.assertEqual(holder['packet'],self.packet)
        self.assertEqual(hashlib.sha256(holder['packet'].encode()).hexdigest(),holder['packet_sha256'])

    def test_bootstrap_claim_uses_only_exact_enclosing_creation_go_proof(self):
        from task_close import publishers
        import uuid
        directory=self.state/'claimlock-7';directory.mkdir()
        generation=uuid.uuid4().hex
        boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        import psutil
        created=psutil.Process(os.getpid()).create_time()
        (directory/'holder').write_text(f'khalidWorks {os.getpid()}\n')
        (directory/'generation').write_text(generation+'\n')
        (directory/'identity.json').write_text(json.dumps(dict(pid=os.getpid(),boot=boot,created=created)))
        lease=dict(host='khalidWorks',pid=os.getpid(),generation=generation)
        bound=lease_identity(self.state,7,lease)
        proof=dict(publication_id='a'*32,claim=bound)
        with patch.object(publishers,'enclosing_creation_claim',return_value=proof), \
             patch('task_close.source_profiles.require_actor',side_effect=AssertionError('source descriptor must not be needed')):
            with records.locked(self.state):
                result=capability.issue_locked(self.state,7,lease)
        self.assertEqual(result['claim'],bound)
        self.assertEqual(json.loads(self.marker().read_bytes())['claim'],bound)

    def test_bootstrap_creation_uses_normalized_publisher_and_claim_identities(self):
        from task_close import publishers
        from repair_lifecycle.records import digest
        import psutil
        row=self.task;generation=row['generation'];packet_sha=records.packet(row)
        directory=self.state/'task-publications'/generation;directory.mkdir(parents=True)
        boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        created=psutil.Process(os.getpid()).create_time();group=os.getpid()
        publisher=dict(pid=os.getpid(),boot=boot,created=created,observed=123.0)
        actor={key:row['identity'][key] for key in ('pid','boot','created')}
        binding=dict(actor=actor,source_profile_digest=row['source_profile_ref']['digest'])
        custody=dict(id='c'*64)
        publication='a'*32
        effect=dict(id=publication,task_code=row['task_code'],generation=generation,
            packet_sha256=packet_sha,kind='create',pr=None,host='khalidWorks',identity=publisher,
            group=group,phase='registered',producer_binding=binding,
            producer_binding_sha256=digest(binding),source_profile_sha256=row['source_profile_ref']['digest'],
            run_custody=custody)
        records.save(directory/(publication+'.json'),effect)
        claim=dict(host='khalidWorks',generation='d'*32,
                   identity=dict(pid=os.getpid(),boot=boot,created=created))
        request=dict(task_code=row['task_code'],task_generation=generation,packet_sha256=packet_sha,
                     host='khalidWorks',**actor)
        intent=dict(phase='completed',creation_receipt='e'*64,request={})
        records.save(self.state/'pr-creations'/(row['task_code']+'-'+generation+'.json'),intent)
        go=dict(schema='task-effect-go/v1',scope='local-only',publication_id=publication,
            run_custody_id=custody['id'],kind='create',task_code=row['task_code'],generation=generation,
            packet_sha256=packet_sha,publisheridentity={key:publisher[key] for key in ('pid','boot','created')},
            actoridentity=actor,source_profile_sha256=row['source_profile_ref']['digest'])
        records.save(self.state/'.task-close/task-effect-go'/(publication+'.json'),go)

        class FakeProcess:
            def __init__(self,pid): self.pid=pid
            def create_time(self): return created
            def parents(self):
                return [type('Parent',(),{'pid':os.getpid(),'create_time':lambda _self:created})()]

        with patch.object(publishers.psutil,'Process',side_effect=lambda pid=None:FakeProcess(pid)), \
             patch.object(publishers.os,'getpgid',return_value=group), \
             patch('task_close.run_custody.registered',return_value=dict(
                 task_code=row['task_code'],generation=generation,packet_sha256=packet_sha,
                 publisheridentity={key:publisher[key] for key in ('pid','boot','created')},group=group)), \
             patch('task_close.capability._claim',return_value=claim), \
             patch('repair_lifecycle.records.lease_identity',side_effect=AssertionError('normalized claim revalidated as raw lease')), \
             patch('repair_lifecycle.creation_records.request',return_value=request), \
             patch('repair_lifecycle.creation_ready.receipt',return_value=intent['creation_receipt']), \
             patch('repair_lifecycle.creation_transport.verify',return_value=7):
            proof=publishers.enclosing_creation_claim(self.state,row,7)
        self.assertEqual(proof,dict(publication_id=publication,claim=claim,
                                    creation_receipt=intent['creation_receipt']))

    def test_seed_slot_snapshot_is_created_once_from_canonical_task(self):
        from task_custody import seed_slot_projection
        slot=self.state/'task-lease-slot1.json'
        holder=records.context(self.task)
        with records.locked(self.state):
            seeded=seed_slot_projection(self.state,'CAP',self.task['generation'],1,holder)
        before=slot.read_bytes()
        with records.locked(self.state):
            repeated=seed_slot_projection(self.state,'CAP',self.task['generation'],1,holder)
        self.assertEqual(repeated,seeded)
        self.assertEqual(slot.read_bytes(),before)
        self.assertEqual(json.loads(before)['packet'],self.packet)

    def test_new_endpoint_keeps_legacy_pr_repair_protocol_without_task_marker(self):
        for endpoint, pr in (('claim', 8), ('claim-repair-v1', 9), (capability.ENDPOINT, 10)):
            response = self.claim(endpoint, pr)
            self.assertEqual(response.returncode, 0, response.stderr)
            directory = self.state / f'claimlock-{pr}'
            self.assertTrue((directory / 'identity.json').exists())
            self.assertFalse((directory / capability.MARKER).exists())
            self.assertEqual((directory / 'repair-protocol.json').exists(), endpoint != 'claim')

    def test_untyped_legacy_task_is_not_upgraded_by_new_endpoint_or_empty_registry(self):
        self.task.pop('effect_protocol')
        records.save(self.state / 'task-leases/CAP.json', self.task)
        response = self.claim()
        self.assertNotEqual(response.returncode, 0)
        self.assertIn('legacy-task-reconciliation-required', response.stderr)
        with self.assertRaisesRegex(ValueError, 'legacy-task-reconciliation-required'):
            self.inspected()
        self.assertFalse(self.marker().exists())

    def test_new_endpoint_refuses_terminal_phase_without_creating_capability(self):
        self.task['phase'] = 'closing'
        records.save(self.state / 'task-leases/CAP.json', self.task)
        response = self.claim()
        self.assertNotEqual(response.returncode, 0)
        self.assertFalse((self.state / 'claimlock-7').exists())

    def test_protocol83_repair_marker_does_not_establish_task_go_support(self):
        response = self.claim()
        self.assertEqual(response.returncode, 0, response.stderr)
        self.marker().unlink()
        self.assertTrue((self.state / 'claimlock-7/repair-protocol.json').exists())
        with self.assertRaisesRegex(ValueError, 'task-legacy-claim-live-or-unknown'):
            self.inspected()
        self.assertTrue((self.state / 'claimlock-7/holder').exists())

    def test_exact_capability_cannot_survive_claim_generation_replacement(self):
        response = self.claim()
        self.assertEqual(response.returncode, 0, response.stderr)
        (self.state / 'claimlock-7/generation').write_text('f' * 32 + '\n')
        with self.assertRaisesRegex(ValueError, 'task-claim-capability-conflict'):
            self.inspected()
        self.assertTrue(self.marker().exists())

    def test_task_packet_and_holder_marker_tampering_is_retained_as_conflict(self):
        response = self.claim()
        self.assertEqual(response.returncode, 0, response.stderr)
        original = json.loads(self.marker().read_bytes())
        for field in ('task_generation', 'packet', 'host', 'boot', 'created', 'pid'):
            value = copy.deepcopy(original)
            if field == 'task_generation':
                value['task']['generation'] = 'f' * 32
            elif field == 'packet':
                value['task']['packet_sha256'] = 'f' * 64
            elif field == 'host':
                value['claim']['host'] = 'sknana'
            elif field == 'boot':
                value['claim']['identity']['boot'] = 'foreign-boot'
            elif field == 'created':
                value['claim']['identity']['created'] += 1
            else:
                value['claim']['identity']['pid'] += 1
            self.marker().write_text(json.dumps(value))
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'task-claim-capability-conflict'):
                self.inspected()
            self.assertEqual(json.loads(self.marker().read_bytes()), value)
        self.marker().write_text(json.dumps(original))

    def test_legacy_missing_or_foreign_source_stamp_never_borrows_current_claim_capability(self):
        response=self.claim()
        self.assertEqual(response.returncode,0,response.stderr)
        original=json.loads(self.marker().read_bytes())
        for mode in ('missing','digest','schema'):
            value=copy.deepcopy(original)
            if mode=='missing':value['task'].pop('source_profile_ref')
            elif mode=='digest':value['task']['source_profile_ref']['digest']='f'*64
            else:value['task']['source_profile_ref']['schema']='caller-source-flag/v1'
            self.marker().write_text(json.dumps(value))
            with self.subTest(mode=mode),self.assertRaisesRegex(ValueError,'task-claim-capability-conflict'):
                self.inspected()
            self.assertEqual(json.loads(self.marker().read_bytes()),value)
            self.assertTrue((self.state/'claimlock-7/holder').exists())
        self.marker().write_text(json.dumps(original))
        self.assertEqual(self.inspected()['task']['source_profile_ref'],self.task['source_profile_ref'])

    def test_source_reference_without_retained_complete_profile_never_establishes_capability(self):
        response=self.claim()
        self.assertEqual(response.returncode,0,response.stderr)
        marker=self.marker().read_bytes()
        from task_close import source_profiles
        profile=source_profiles.path(self.state,self.task['source_profile_ref']['digest'])
        raw=profile.read_bytes();profile.unlink()
        with self.assertRaisesRegex(ValueError,'retained complete Task source profile unavailable'):
            self.inspected()
        self.assertEqual(self.marker().read_bytes(),marker)
        self.assertTrue((self.state/'claimlock-7/holder').exists())
        profile.write_bytes(raw)
        self.assertEqual(self.inspected()['task']['source_profile_ref'],self.task['source_profile_ref'])

    def test_registered_working_projection_allows_idle_typed_creator_without_claim(self):
        path = self.state / 'working-7'
        path.write_text(str(os.getpid()) + '\n')
        self.task['projections'] = [dict(path='working-7', sha256=hashlib.sha256(path.read_bytes()).hexdigest())]
        records.save(self.state / 'task-leases/CAP.json', self.task)
        receipt = self.inspected()
        self.assertEqual(receipt['receipts'][0]['kind'], 'exact-task-go-capable-working')
        self.assertEqual(receipt['receipts'][0]['identity']['pid'], os.getpid())
        self.assertTrue(path.exists())

    def test_unregistered_or_changed_working_projection_stays_held(self):
        path = self.state / 'working-7'
        path.write_text(str(os.getpid()) + '\n')
        with self.assertRaisesRegex(ValueError, 'task-legacy-working-live-or-unknown'):
            self.inspected()
        self.task['projections'] = [dict(path='working-7', sha256=hashlib.sha256(path.read_bytes()).hexdigest())]
        records.save(self.state / 'task-leases/CAP.json', self.task)
        path.write_text(str(os.getpid()) + '  \n')
        with self.assertRaisesRegex(ValueError, 'task-legacy-working-live-or-unknown'):
            self.inspected()
        self.assertTrue(path.exists())

    def test_capable_claim_rejects_a_foreign_working_owner(self):
        response = self.claim()
        self.assertEqual(response.returncode, 0, response.stderr)
        path = self.state / 'working-7'
        path.write_text(str(os.getpid() + 1) + '\n')
        with self.assertRaisesRegex(ValueError, 'task-legacy-working-live-or-unknown'):
            self.inspected()
        self.assertTrue(path.exists())

    def test_legacy_coordinator_death_without_run_proof_remains_held(self):
        response = self.claim()
        self.assertEqual(response.returncode, 0, response.stderr)
        self.marker().unlink()
        # This negative case proves even a positive coordinator-death answer
        # cannot waive the independent retained run/group custody requirement.
        with patch('claim_identity.dead', return_value=True):
            with self.assertRaisesRegex(ValueError, 'task-legacy-claim-live-or-unknown'):
                self.inspected()
        self.assertTrue((self.state / 'claimlock-7/holder').exists())

    def test_stale_replacement_guard_never_retires_old_live_claim(self):
        response = self.claim()
        self.assertEqual(response.returncode, 0, response.stderr)
        self.marker().unlink()
        original = read(self.state / 'claimlock-7/generation')
        retry = self.claim()
        self.assertNotEqual(retry.returncode, 0)
        self.assertIn('task-legacy-claim-live-or-unknown', retry.stderr)
        self.assertEqual(read(self.state / 'claimlock-7/generation'), original)

    def test_symlink_task_capability_marker_cannot_grant_idle_permission(self):
        response = self.claim()
        self.assertEqual(response.returncode, 0, response.stderr)
        target = self.root / 'foreign-marker.json'
        target.write_bytes(self.marker().read_bytes())
        self.marker().unlink()
        self.marker().symlink_to(target)
        with self.assertRaises(ValueError):
            self.inspected()
        self.assertTrue(self.marker().is_symlink())


if __name__ == '__main__':
    unittest.main()
