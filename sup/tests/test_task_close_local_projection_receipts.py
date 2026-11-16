"""Hosted actual-file CAS/replay cases; no provider/GO qualification claim.

The actual reserve writer and snapshot/retirement implementations remain real.
Terminal event records below are explicitly trusted central-storage unit inputs
for isolated projection CAS, not fabricated provider/PASS/Task GO evidence.
"""
import errno
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from task_custody import reserve_task
from task_close import records, projections, custody, local_projections as working
from task_close import local_projection_receipts as local
from repair_lifecycle.records import digest
from sup.tests import task_source_controller


class LocalProjectionTests(unittest.TestCase):
    def setUp(self):
        self.source_fd=task_source_controller.hold(self)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name) / 'state'
        self.state.mkdir()
        self.packet = 'TASK_CODE: LOCAL\nEXPECTED_FILES: ["docs/x.md"]\n'
        self.row = reserve_task(self.state, self.packet, 'khalidWorks', os.getpid())
        with records.locked(self.state):
            # Actual new reserve write hook; parent will compose the same call.
            self.row = dict(self.row, packet_projection=local.capture_packet(self.state, self.row),
                            phase='bound', pr=7)
            self.save()

    def save(self):
        records.save(self.state / 'task-leases/LOCAL.json', self.row)

    def reload(self):
        self.row = records.task(self.state, 'LOCAL')
        return self.row

    def put(self, name, raw):
        path = self.state / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        return path

    def claim(self, slot=1, padding=b''):
        name = 'claims/slot' + str(slot)
        path = self.put(name, ('TASK_CODE: LOCAL\n' + self.row['generation'] + '\n').encode() + padding)
        with records.locked(self.state):
            projections.register(self.state, 'LOCAL', self.row['generation'], [name])
        self.reload()
        return path, next(v for v in self.row['projections'] if v['path'] == name)

    def replace(self, path):
        # Retain the old inode while creating an identical-byte replacement.
        old = path.open('rb')
        self.addCleanup(old.close)
        replacement = path.with_name(path.name + '.foreign')
        replacement.write_bytes(path.read_bytes())
        os.replace(replacement, path)

    def event(self, extra=None):
        identity = dict(repo=records.REPO, task_code='LOCAL', generation=self.row['generation'],
            packet_sha256=records.packet(self.row), pr=7, branch=self.row['branch'],
            head='a' * 40, base_repo=records.REPO, base_ref='main', terminal='closed', merge_sha=None)
        value = dict(schema='task-terminal-event/v1', id=digest(identity), identity=identity,
                     task_before=self.row, projections=projections.plan(self.row), drain={'receipts': []})
        if extra is not None:
            value['projections'] += extra
        records.save(records.event_path(self.state, value['id']), value)
        self.row = dict(self.row, phase='closing', terminal_event=value['id'])
        self.save()
        return value

    def remove(self, values):
        with records.locked(self.state):
            return local.retire(self.state, values)

    def test_packet_capture_is_actual_full_stamp(self):
        value = self.row['packet_projection']
        self.assertEqual(set(value), set(local.FIELDS) | {'path'})
        self.assertEqual(value, local.capture(self.state, 'task-leases/LOCAL.md'))
        self.assertEqual(value['sha256'], records.packet(self.row))

    def test_packet_missing_or_changed_cannot_be_captured(self):
        path = self.state / 'task-leases/LOCAL.md'
        path.unlink()
        with self.assertRaises(ValueError):local.capture_packet(self.state, self.row)
        path.write_text('TASK_CODE: FOREIGN\n')
        with self.assertRaises(ValueError):local.capture_packet(self.state, self.row)

    def test_plan_never_adopts_unregistered_canonical_packet_bytes(self):
        missing = dict(self.row)
        missing.pop('packet_projection')
        with self.assertRaises(ValueError):projections.plan(missing)
        self.assertTrue((self.state / 'task-leases/LOCAL.md').exists())

    def test_packet_capture_cannot_reanchor_same_bytes_foreign_inode(self):
        path = self.state / 'task-leases/LOCAL.md'
        self.replace(path)
        with self.assertRaises(ValueError):local.capture_packet(self.state, self.row)
        self.assertEqual(path.read_text(), self.packet)

    def test_register_stores_stable_local_identity_and_preserves_remote_same_name(self):
        remote = dict(host='sknana', path='claims/slot1', sha256='b' * 64,
                      task_code='LOCAL', generation=self.row['generation'])
        self.row['projections'] = [remote]
        self.save()
        _, value = self.claim()
        self.assertEqual(value, local.capture(self.state, 'claims/slot1'))
        self.assertIn(remote, self.row['projections'])

    def test_slot_json_and_large_claim_use_same_four_mib_bound(self):
        self.put('task-lease-slot1.json', json.dumps(self.row).encode())
        with records.locked(self.state):
            values = projections.register(self.state, 'LOCAL', self.row['generation'], ['task-lease-slot1.json'])
        path, value = self.claim(padding=b'x' * (2 * 1024 * 1024))
        self.assertGreater(value['size'], 1024 * 1024)
        self.assertIn('task-lease-slot1.json', [v['path'] for v in values])
        self.assertEqual(self.remove([value]), ['claims/slot1'])
        self.assertFalse(path.exists())

    def test_oversized_projection_fails_before_publication(self):
        self.put('claims/slot1', b'x' * (local.LIMIT + 1))
        before = (self.state / 'task-leases/LOCAL.json').read_bytes()
        with records.locked(self.state), self.assertRaises(ValueError):
            projections.register(self.state, 'LOCAL', self.row['generation'], ['claims/slot1'])
        self.assertEqual((self.state / 'task-leases/LOCAL.json').read_bytes(), before)

    def test_projection_admission_reserves_packet_slot_in_retirement_bound(self):
        names=[]
        for slot in range(1, local.MAX_TARGETS+1):
            name='claims/slot'+str(slot)
            self.put(name, ('TASK_CODE: LOCAL\n'+self.row['generation']).encode())
            names.append(name)
        before=(self.state/'task-leases/LOCAL.json').read_bytes()
        with records.locked(self.state), self.assertRaises(ValueError):
            projections.register(self.state,'LOCAL',self.row['generation'],names)
        self.assertEqual((self.state/'task-leases/LOCAL.json').read_bytes(),before)

    def test_same_bytes_foreign_replacement_is_never_deleted_or_reregistered(self):
        path, value = self.claim()
        self.replace(path)
        with self.assertRaises(ValueError):self.remove([value])
        with records.locked(self.state), self.assertRaises(ValueError):
            projections.register(self.state, 'LOCAL', self.row['generation'], ['claims/slot1'])
        self.assertTrue(path.exists())

    def test_inplace_same_bytes_metadata_change_is_held(self):
        path, value = self.claim()
        raw = path.read_bytes()
        path.write_bytes(raw)
        st = path.stat()
        os.utime(path, ns=(st.st_atime_ns, value['mtime_ns'] + 1))
        self.assertEqual(path.stat().st_ino, value['inode'])
        with self.assertRaises(ValueError):self.remove([value])
        self.assertEqual(path.read_bytes(), raw)

    def test_all_preimages_are_checked_before_first_unlink(self):
        first, a = self.claim(1)
        second, b = self.claim(2)
        self.replace(second)
        with self.assertRaises(ValueError):self.remove([a, b])
        self.assertTrue(first.exists())
        self.assertTrue(second.exists())

    def test_replacement_after_bulk_preflight_is_seen_by_final_cas(self):
        first, a = self.claim(1)
        second, b = self.claim(2)
        original = local.read_at
        calls = 0
        def read_at(*args):
            nonlocal calls
            calls += 1
            if calls == 3:self.replace(first)
            return original(*args)
        with patch.object(local, 'read_at', side_effect=read_at), self.assertRaises(ValueError):
            self.remove([a, b])
        self.assertTrue(first.exists())
        self.assertTrue(second.exists())

    def test_replacement_during_stable_read_is_not_registered(self):
        path = self.put('claims/slot1', b'owned\n')
        inode = path.stat().st_ino
        original = local.os.fstat
        count = 0
        def fstat(fd):
            nonlocal count
            info = original(fd)
            if info.st_ino == inode:
                count += 1
                if count == 2:self.replace(path)
            return info
        with patch.object(local.os, 'fstat', side_effect=fstat), self.assertRaises(ValueError):
            local.capture(self.state, 'claims/slot1')
        self.assertTrue(path.exists())

    def test_crash_partial_delete_replays_absence_but_preserves_later_foreign_aba(self):
        first, a = self.claim(1)
        second, b = self.claim(2)
        original = local.os.unlink
        def unlink(name, **kwargs):
            if name == 'slot2':raise OSError(errno.EIO, 'declared disk fault')
            return original(name, **kwargs)
        with patch.object(local.os, 'unlink', side_effect=unlink), self.assertRaises(OSError):
            self.remove([a, b])
        self.assertFalse(first.exists())
        self.assertTrue(second.exists())
        self.assertEqual(self.remove([a, b]), ['claims/slot2'])
        self.assertEqual(self.remove([a, b]), [])
        first.write_bytes(b'foreign same pathname\n')
        with self.assertRaises(ValueError):self.remove([a, b])
        self.assertTrue(first.exists())

    def test_exit_cleanup_preflights_all_and_checks_holder_generation(self):
        first, a = self.claim(1)
        second, b = self.claim(2)
        holder = records.context(self.row)
        self.replace(second)
        with self.assertRaises(ValueError):custody.cleanup(self.state, 'LOCAL', self.row['generation'], [a['path'], b['path']], holder)
        self.assertTrue(first.exists())
        self.assertTrue(second.exists())
        old = self.row['generation']
        self.row = dict(self.row, generation='e' * 32)
        self.save()
        with self.assertRaises(ValueError):custody.cleanup(self.state, 'LOCAL', old, [a['path']], holder)
        self.assertTrue(first.exists())

    def test_exit_cleanup_does_not_adopt_remote_target_as_local(self):
        remote = dict(host='sknana', path='claims/slot1', sha256='b' * 64,
                      task_code='LOCAL', generation=self.row['generation'])
        self.row['projections'] = [remote]
        self.save()
        self.assertTrue(custody.cleanup(self.state, 'LOCAL', self.row['generation'], ['claims/slot1'], records.context(self.row)))
        path = self.put('claims/slot1', b'foreign local file\n')
        with self.assertRaises(ValueError):custody.cleanup(self.state, 'LOCAL', self.row['generation'], ['claims/slot1'], records.context(self.row))
        self.assertTrue(path.exists())
        self.assertEqual(records.task(self.state, 'LOCAL')['projections'], [remote])

    def test_remote_targets_and_exact_ack_semantics_are_preserved(self):
        remote = dict(host='sknana', path='working-7', sha256='b' * 64,
                      task_code='LOCAL', generation=self.row['generation'])
        event = self.event([remote])
        with records.locked(self.state), self.assertRaises(ValueError):projections.retire(self.state, event)
        self.assertTrue((self.state / 'task-leases/LOCAL.md').exists())
        records.save(self.state / ('.task-close/worker-acks/' + event['id'] + '.json'),
                     dict(status='retired', event_id=event['id'], targets=[remote]))
        with records.locked(self.state):retired = projections.retire(self.state, event)
        self.assertEqual(retired, ['task-leases/LOCAL.md'])
        self.assertEqual(event['projections'][-1], remote)

    def test_forged_event_and_foreign_current_generation_cannot_delete(self):
        event = self.event()
        forged = dict(event, projections=[])
        with records.locked(self.state), self.assertRaises(ValueError):projections.retire(self.state, forged)
        self.row = dict(self.row, generation='e' * 32)
        self.save()
        with records.locked(self.state), self.assertRaises(ValueError):projections.retire(self.state, event)
        self.assertTrue((self.state / 'task-leases/LOCAL.md').exists())

    def test_legacy_sha_only_local_rows_and_unregistered_working_stay_held(self):
        path, value = self.claim()
        self.row['projections'] = [{k: value[k] for k in ('path', 'sha256')}]
        self.save()
        with self.assertRaises(ValueError):projections.plan(self.row)
        with self.assertRaises(ValueError):custody.cleanup(self.state, 'LOCAL', self.row['generation'], [value['path']], records.context(self.row))
        self.row['projections'] = []
        drain = dict(receipts=[dict(kind='exact-task-go-capable-working', path='working-7', sha256='a' * 64)])
        with self.assertRaises(ValueError):projections.plan(self.row, drain)
        self.assertTrue(path.exists())

    def test_packet_retire_is_replay_safe_and_never_upgrades_missing_stamp(self):
        with records.locked(self.state):
            self.assertEqual(local.retire_packet(self.state, self.row), ['task-leases/LOCAL.md'])
            self.assertEqual(local.retire_packet(self.state, self.row), [])
        self.put('task-leases/LOCAL.md', self.packet.encode())
        self.row.pop('packet_projection')
        self.save()
        with records.locked(self.state), self.assertRaises(ValueError):local.retire_packet(self.state, self.row)
        self.assertTrue((self.state / 'task-leases/LOCAL.md').exists())

    def test_symlink_parent_file_and_fifo_are_not_absence(self):
        external = Path(self.temp.name) / 'external'
        external.mkdir()
        (self.state / 'claims').symlink_to(external, target_is_directory=True)
        with self.assertRaises((OSError, ValueError)):local.capture(self.state, 'claims/slot1')
        (self.state / 'claims').unlink()
        path = self.put('claims/slot1', b'owned\n')
        path.unlink()
        path.symlink_to(external / 'missing')
        with self.assertRaises((OSError, ValueError)):local.capture(self.state, 'claims/slot1')
        path.unlink()
        os.mkfifo(path)
        with self.assertRaises((OSError, ValueError)):local.capture(self.state, 'claims/slot1')

    def working_call(self):
        with records.locked(self.state):
            result = working.working(self.state, 7, os.getpid(), holder=records.context(self.row))
        self.reload()
        return result

    def test_working_target_is_same_coherent_installed_full_stamp(self):
        result = self.working_call()
        self.assertEqual(result['target'], local.capture(self.state, 'working-7'))
        self.assertIn(result['target'], self.row['projections'])
        self.assertEqual(self.row['local_projection_holders'][-1]['after'], local.validate(result['target']))
        with records.locked(self.state):self.assertEqual(working.recover_working(self.state, self.row)['status'], 'clear')

    def crash_working(self, point):
        save, replace = working.records.save, working.os.replace
        def save_fault(path, value):
            if point == 'after-rename' and path.parent.name == 'local-working' and value.get('installed') is not None:
                raise OSError(errno.EIO, 'declared installed-receipt fault')
            return save(path, value)
        def replace_fault(source, target):
            if point == 'before-rename' and Path(source).name.startswith('.working-stage-'):
                raise OSError(errno.EIO, 'declared rename fault')
            return replace(source, target)
        with patch.object(working.records, 'save', side_effect=save_fault), patch.object(working.os, 'replace', side_effect=replace_fault), self.assertRaises(OSError):
            self.working_call()
        self.reload()

    def test_prepared_stage_before_rename_stays_held_until_actual_owner_finishes(self):
        self.crash_working('before-rename')
        with records.locked(self.state):result = working.recover_working(self.state, self.row)
        self.assertEqual(result['status'], 'held')
        self.assertIn('retained working stage', result['reason'])
        self.assertTrue(list(self.state.glob('.working-stage-*')))
        self.assertFalse((self.state / 'working-7').exists())
        self.assertEqual(self.working_call()['target'], local.capture(self.state, 'working-7'))

    def test_known_staged_inode_after_rename_recovers_metadata_only(self):
        self.crash_working('after-rename')
        before = local.capture(self.state, 'working-7')
        with records.locked(self.state):result = working.recover_working(self.state, self.row)
        self.assertEqual(result['status'], 'recovered')
        self.assertEqual(result['row']['projections'], [before])
        self.assertEqual(local.capture(self.state, 'working-7'), before)
        self.assertFalse(list(self.state.glob('.working-stage-*')))

    def test_unknown_foreign_or_newgeneration_working_recovery_is_held(self):
        self.crash_working('after-rename')
        path = self.state / 'working-7'
        self.replace(path)
        with records.locked(self.state):result = working.recover_working(self.state, self.row)
        self.assertEqual(result['status'], 'held')
        self.assertTrue(path.exists())
        old = self.row
        self.row = dict(self.row, generation='e' * 32)
        self.save()
        with records.locked(self.state):result = working.recover_working(self.state, old)
        self.assertEqual(result['status'], 'held')
        self.assertTrue(path.exists())


if __name__ == '__main__':
    unittest.main()
