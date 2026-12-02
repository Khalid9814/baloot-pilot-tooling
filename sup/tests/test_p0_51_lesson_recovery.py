"""P0-51 lesson recovery, health and generated-reader acceptance."""

import copy
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import types
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
ROOT = SUP.parent
sys.path.insert(0, str(SUP))

from sup import lesson_index as li
from sup.cmdlink.source import read_cmdlink
from sup.tests import test_audit8_b4_sync as sync_fixture
from sup.tests import test_audit8_b10_lessons as writer_fixture

import code_generation
import health_invariants
from lessons import recovery
from lesson_inventory import encoded_lesson, inventory

PACKER = read_cmdlink(SUP / 'cmdlink-worker.sh').split(
    "AP3_SYNC_PY=$(cat <<'PY'\n", 1
)[1].split('\nPY\n)', 1)[0]


class P051(unittest.TestCase):
    def add_recovery_package(self, root):
        package = Path(root) / 'pilot/sup/lessons'
        package.mkdir(parents=True, exist_ok=True)
        (package / '__init__.py').write_bytes((SUP / 'lessons/__init__.py').read_bytes())
        (package / 'recovery.py').write_bytes((SUP / 'lessons/recovery.py').read_bytes())

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.script, self.source, self.queue = writer_fixture.LessonAppend().fixture(self.root)
        self.add_recovery_package(self.root)
        self.rules = self.source.parent
        self.pending = self.rules / '.standing-lessons.pending'
        self.index_path = self.rules / li.FILES[0]

    def pack_fixture(self):
        sync_fixture.SyncTests().fixture(self.root)
        self.remote = self.root / 'remote'
        self.rules = self.remote / 'baloot-autopilot3/rules'
        self.queue = self.remote / 'codex-tasks/sknana-cmd'
        self.queue.mkdir(parents=True, exist_ok=True)

    def run_pack(self):
        output = io.BytesIO()
        with patch.object(sys, 'argv', ['packer', 'pack', str(self.remote)]), \
                patch.object(sys, 'stdout', types.SimpleNamespace(buffer=output)), \
                patch.object(subprocess, 'run', return_value=types.SimpleNamespace(
                    returncode=0, stdout='a' * 40)):
            exec(compile(PACKER, 'cmdlink-worker.sh:AP3_SYNC_PY', 'exec'), {})
        return output.getvalue()

    def append_record(self, rules=None, *, version=3):
        rules = self.rules if rules is None else Path(rules)
        source = rules / 'standing-lessons.md'
        before = source.read_text()
        text = 'Recover a committed lesson publication while preserving قواعد and source bytes.'
        number = inventory(before)[-1][0] + 1
        stamp = '2026-11-24'
        after = before + '\n' + str(number) + '. ' + encoded_lesson(text) + ' (' + stamp + ')\n'
        old_index = li.load_json(rules / li.FILES[0])
        new_index = li.appended_index(before, old_index, after)
        record = dict(version=3, text=text, number=number, before=before, after=after,
                      mode=source.stat().st_mode & 0o777, date=stamp, operation='append',
                      index_before=old_index, index_after=new_index,
                      index_mode=(rules / li.FILES[0]).stat().st_mode & 0o777,
                      author='', reviewer='')
        if version == 2:
            record = {key: record[key] for key in (
                'text', 'number', 'before', 'after', 'mode', 'date')}
            record['version'] = 2
        payload = json.dumps(record, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
        record['id'] = hashlib.sha256(payload.encode()).hexdigest()
        return record

    def update_record(self, rules=None, *, version=3):
        rules = self.rules if rules is None else Path(rules)
        source = rules / 'standing-lessons.md'
        index_path = rules / li.FILES[0]
        index = li.load_json(index_path)
        record = dict(
            version=version,
            text='',
            number=inventory(source.read_text())[-1][0],
            before=source.read_text(),
            after=source.read_text(),
            mode=source.stat().st_mode & 0o777,
            date='2026-11-24',
            operation='update',
            index_before=index,
            index_after=index,
            index_mode=index_path.stat().st_mode & 0o777,
            author='writer-a',
            reviewer='writer-b',
        )
        if version == 4:
            auxiliary = [li.load_json(rules / name) for name in li.FILES[1:]]
            record.update(aux_before=auxiliary, aux_after=copy.deepcopy(auxiliary),
                          aux_modes=[(rules / name).stat().st_mode & 0o777 for name in li.FILES[1:]])
        record['id'] = hashlib.sha256(json.dumps(
            record, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        return record

    def reviewed_update_record(self, rules):
        rules = Path(rules)
        source = rules / 'standing-lessons.md'
        index_path = rules / li.FILES[0]
        old_index = li.load_json(index_path)
        new_index = li.migrate_index(source.read_text(), old_index)
        old_aux = [li.load_json(rules / name) for name in li.FILES[1:]]
        core = li.empty_core(2)
        core_item = dict(id='core-1', source_ids=[1],
                         text='Preserve every necessary lesson exception.',
                         rationale='Keep the complete source obligations.')
        core_item['review'] = dict(author='supervisor', reviewer='Sol', batch_id='core-01',
                                   source_sha256=li.metadata_review_hash(
                                       core_item, {1: new_index['lessons'][0]}))
        core['rules'] = [core_item]
        routing = li.empty_routing(2)
        route = dict(id='route-1', tags=['testing'],
                     applicability=dict(roles=list(li.ROLES), flows=['*']))
        route['review'] = dict(author='supervisor', reviewer='Sol', batch_id='route-01',
                               source_sha256=li.metadata_review_hash(route))
        routing['routes'] = [route]
        new_aux = [core, routing]
        li.validate_generation(source.read_text(), new_index, *new_aux)
        record = dict(version=4, text='', number=inventory(source.read_text())[-1][0],
                      before=source.read_text(), after=source.read_text(),
                      mode=source.stat().st_mode & 0o777, date='2026-11-24',
                      operation='update', index_before=old_index, index_after=new_index,
                      index_mode=index_path.stat().st_mode & 0o777,
                      author='supervisor', reviewer='Sol', aux_before=old_aux,
                      aux_after=new_aux,
                      aux_modes=[(rules / name).stat().st_mode & 0o777 for name in li.FILES[1:]])
        record['id'] = recovery._identity(record)
        return record

    def test_MUTATION_RECOVERY_TICK(self):
        self.pack_fixture()
        source = self.rules / 'standing-lessons.md'
        index_path = self.rules / li.FILES[0]
        for version in (2, 3):
            for phase in ('journal', 'archive', 'index', 'outbox'):
                with self.subTest(version=version, phase=phase):
                    record = self.append_record(self.rules, version=version)
                    before_index = li.load_json(index_path)
                    after_index = li.appended_index(record['before'], before_index,
                                                    record['after'])
                    self.pending = self.rules / '.standing-lessons.pending'
                    self.pending.write_text(json.dumps(record, sort_keys=True))
                    if phase in ('archive', 'index', 'outbox'):
                        source.write_text(record['after'])
                    if phase in ('index', 'outbox'):
                        index_path.write_text(json.dumps(after_index))
                    if phase == 'outbox':
                        text_hash = hashlib.sha256(record['text'].encode()).hexdigest()
                        (self.queue / ('lesson-' + text_hash + '-' +
                                       str(record['number']) + '.cmd')).write_text('ap3-sync\n')
                    archive_bytes = self.run_pack()
                    self.assertFalse(self.pending.exists())
                    self.assertEqual(li.validate_files(self.rules), record['number'])
                    commands = list(self.queue.glob('lesson-*.cmd'))
                    self.assertEqual(len(commands), 1)
                    with tarfile.open(fileobj=io.BytesIO(archive_bytes)) as archive:
                        self.assertIsNotNone(archive.extractfile(
                            'baloot-autopilot3/rules/standing-lessons.md'))
                    for command in commands:
                        command.unlink()
                    index_path.write_text(json.dumps(li.bootstrap(source.read_text())))

    def test_recovery_finishes_metadata_v3_and_v4_without_appending(self):
        for version in (3, 4):
            with self.subTest(version=version):
                record = self.update_record(version=version)
                self.pending.write_text(json.dumps(record, sort_keys=True))
                before = self.source.read_bytes()
                self.assertTrue(recovery.recover_pending_locked(self.rules, self.queue))
                self.assertEqual(self.source.read_bytes(), before)
                self.assertFalse(self.pending.exists())
                self.assertEqual(len(list(self.queue.glob('*.cmd'))), 1)
                self.assertTrue((self.rules / ('.standing-lessons.update-' + record['id'] + '.json')).is_file())
                for command in self.queue.glob('*.cmd'):
                    command.unlink()

    def test_v4_retry_recovers_each_metadata_audit_and_outbox_boundary(self):
        destinations = (*li.FILES, '.standing-lessons.update-', 'outbox', 'journal')
        for phase in destinations:
            with self.subTest(phase=phase):
                root = self.root / ('phase-' + str(len(list(self.root.iterdir()))))
                root.mkdir()
                _script, source, queue = writer_fixture.LessonAppend().fixture(root)
                self.add_recovery_package(root)
                rules = source.parent
                record = self.reviewed_update_record(rules)
                pending = rules / '.standing-lessons.pending'
                pending.write_text(json.dumps(record, sort_keys=True))
                audit = '.standing-lessons.update-' + record['id'] + '.json'
                command = 'lesson-' + record['id'] + '-' + str(record['number']) + '.cmd'
                if phase == 'outbox':
                    target = queue / command
                elif phase == '.standing-lessons.update-':
                    target = rules / audit
                elif phase == 'journal':
                    target = pending
                else:
                    target = rules / phase
                original_replace = recovery.os.replace

                def crash_at(source_path, destination_path):
                    if Path(destination_path) == target:
                        raise RuntimeError('simulated recovery crash')
                    return original_replace(source_path, destination_path)

                if phase == 'journal':
                    original_unlink = Path.unlink

                    def crash_unlink(path, *args, **kwargs):
                        if path == target:
                            raise RuntimeError('simulated recovery crash')
                        return original_unlink(path, *args, **kwargs)

                    with patch.object(Path, 'unlink', crash_unlink):
                        with self.assertRaisesRegex(RuntimeError, 'simulated recovery crash'):
                            recovery.recover_pending_locked(rules, queue)
                else:
                    with patch.object(recovery.os, 'replace', crash_at):
                        with self.assertRaisesRegex(RuntimeError, 'simulated recovery crash'):
                            recovery.recover_pending_locked(rules, queue)
                self.assertTrue(pending.is_file())
                recovery.recover_pending_locked(rules, queue)
                self.assertFalse(pending.exists())
                self.assertTrue((rules / audit).is_file())
                self.assertEqual((queue / command).read_text(), 'ap3-sync\n')
                self.assertEqual(len(list(queue.glob('*.cmd'))), 1)

    def test_busy_pack_lock_leaves_journal_for_archive_refusal(self):
        self.pack_fixture()
        self.pending = self.rules / '.standing-lessons.pending'
        self.pending.write_text('{}')
        lock_path = self.rules / 'standing-lessons.md.lock'
        with lock_path.open('rb') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            before = self.pending.read_bytes()
            with self.assertRaises(BlockingIOError):
                self.run_pack()
            self.assertEqual(self.pending.read_bytes(), before)

    def test_MUTATION_INVALID_JOURNAL_ALERT(self):
        self.pack_fixture()
        cases = (
            b'{',
            b'{"version":3,"version":3}',
            json.dumps({'version': 3, 'id': '0' * 64}).encode(),
            b'[' + b'[' * 1100 + b'0' + b']' * 1100 + b']',
        )
        target = self.rules / '.standing-lessons.pending'
        lock = self.rules / 'standing-lessons.md.lock'
        original_source = (self.rules / 'standing-lessons.md').read_bytes()
        bad_identity = self.append_record(self.rules)
        bad_identity['id'] = '0' * 64
        cases += (json.dumps(bad_identity).encode(),)
        conflict = self.append_record(self.rules)
        cases += (json.dumps(conflict).encode(),)
        for value in cases:
            with self.subTest(value=value[:30]):
                target.write_bytes(value)
                if value == json.dumps(conflict).encode():
                    (self.rules / 'standing-lessons.md').write_bytes(original_source + b'outside change\n')
                original = (target.read_bytes(), target.stat().st_ino)
                alerts = health_invariants.lessons_alerts(self.rules / 'standing-lessons.md')
                self.assertEqual(alerts['lessons-journal-recovery'], (
                    'CRIT', 'lesson journal recovery refused; intent retained'))
                self.assertEqual((target.read_bytes(), target.stat().st_ino), original)
                with self.assertRaisesRegex(ValueError, 'pending'):
                    self.run_pack()
                self.assertEqual(target.read_bytes(), value)
                self.assertFalse(list(self.queue.glob('*.cmd')))
                if value == json.dumps(conflict).encode():
                    (self.rules / 'standing-lessons.md').write_bytes(original_source)
        installer = json.dumps({'operation': 'ap3-sync', 'manifest_sha256': 'a' * 64}).encode()
        target.write_bytes(installer)
        alerts = health_invariants.lessons_alerts(self.rules / 'standing-lessons.md')
        self.assertNotIn('lessons-journal-recovery', alerts)
        self.assertEqual(target.read_bytes(), installer)
        target.unlink()
        target.symlink_to(self.rules / 'missing-journal')
        alerts = health_invariants.lessons_alerts(self.rules / 'standing-lessons.md')
        self.assertEqual(alerts['lessons-journal-recovery'][0], 'CRIT')
        with self.assertRaises(recovery.JournalRefusal):
            self.run_pack()
        self.assertTrue(target.is_symlink())

    def test_valid_pending_writer_journal_is_critical_and_read_only(self):
        self.pack_fixture()
        source = self.rules / 'standing-lessons.md'
        pending = self.rules / '.standing-lessons.pending'
        record = self.append_record(self.rules)
        pending.write_text(json.dumps(record, sort_keys=True))

        def snapshot():
            return (
                pending.read_bytes(),
                pending.stat().st_ino,
                source.read_bytes(),
                tuple((self.rules / name).read_bytes() for name in li.FILES),
                tuple(sorted((path.name, path.read_bytes()) for path in self.queue.iterdir())),
            )

        before = snapshot()
        alerts = health_invariants.lessons_alerts(source)

        self.assertEqual(alerts['lessons-journal-recovery'], (
            'CRIT', 'valid lesson publication pending recovery; intent retained'))
        self.assertEqual(snapshot(), before)

    def test_pending_journal_without_lock_is_critical(self):
        self.pack_fixture()
        pending = self.rules / '.standing-lessons.pending'
        pending.write_text('{}')
        lock = self.rules / 'standing-lessons.md.lock'
        lock.unlink()

        alerts = health_invariants.lessons_alerts(self.rules / 'standing-lessons.md')

        self.assertEqual(alerts['lessons-journal-recovery'], (
            'CRIT', 'lesson journal recovery refused; intent retained'))
        self.assertNotEqual(alerts.get('lessons-index-shadow', ('',))[0], 'CRIT')

    def test_missing_jsonschema_without_pending_keeps_text_findings(self):
        self.pack_fixture()
        source = self.rules / 'standing-lessons.md'
        source.write_text(source.read_text() + '999. short (2026-11-24)\n')
        original_import = __import__

        def import_without_jsonschema(name, *args, **kwargs):
            if name == 'jsonschema':
                raise ModuleNotFoundError("No module named 'jsonschema'")
            return original_import(name, *args, **kwargs)

        with patch.dict(sys.modules):
            sys.modules.pop('lesson_index', None)
            sys.modules.pop('lesson_select', None)
            with patch('builtins.__import__', side_effect=import_without_jsonschema):
                alerts = health_invariants.lessons_alerts(source)
                pending = self.rules / '.standing-lessons.pending'
                pending.write_text('{}')
                retained = pending.read_bytes()
                pending_alerts = health_invariants.lessons_alerts(source)

        self.assertEqual(alerts['lessons-index-shadow'][0], 'WARN')
        self.assertEqual(alerts['lessons-text'][0], 'CRIT')
        self.assertNotIn('lessons-journal-recovery', alerts)
        self.assertEqual(pending_alerts['lessons-journal-recovery'], (
            'CRIT', 'lesson journal recovery refused; intent retained'))
        self.assertEqual(pending.read_bytes(), retained)

    def test_MUTATION_INSTALLER_PENDING_PRESERVED(self):
        self.pack_fixture()
        target = self.rules / '.standing-lessons.pending'
        marker = json.dumps({'operation': 'ap3-sync', 'manifest_sha256': 'a' * 64}).encode()
        target.write_bytes(marker)
        inode = target.stat().st_ino
        alerts = health_invariants.lessons_alerts(self.rules / 'standing-lessons.md')
        self.assertNotIn('lessons-journal-recovery', alerts)
        with self.assertRaisesRegex(ValueError, 'lesson publication pending recovery'):
            self.run_pack()
        self.assertEqual(target.read_bytes(), marker)
        self.assertEqual(target.stat().st_ino, inode)
        self.assertEqual(list(self.queue.iterdir()), [])

    def test_MUTATION_RECOVERY_SHARED_VALIDATOR(self):
        record = self.append_record()
        record['id'] = '0' * 64
        self.pending.write_text(json.dumps(record))
        before = self.source.read_bytes()
        with self.assertRaisesRegex(ValueError, recovery.INVALID_TRANSACTION):
            recovery.validate_pending_locked(self.rules)
        with self.assertRaisesRegex(ValueError, recovery.INVALID_TRANSACTION):
            recovery.recover_pending_locked(self.rules, self.queue)
        self.assertEqual(self.source.read_bytes(), before)
        self.assertTrue(self.pending.exists())
        unrelated_cwd = self.root / 'unrelated-cwd'
        unrelated_cwd.mkdir()
        result = subprocess.run(['bash', str(self.script), '--recover-pending'],
                                capture_output=True, text=True, timeout=15,
                                cwd=unrelated_cwd)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(recovery.INVALID_TRANSACTION, result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        result = subprocess.run(['bash', str(self.script), writer_fixture.TEXT],
                                capture_output=True, text=True, timeout=15)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(recovery.INVALID_TRANSACTION, result.stderr)
        self.assertNotIn('Traceback', result.stderr)

    def test_all_writer_entries_refuse_installer_owned_pending_marker(self):
        marker = json.dumps({'operation': 'ap3-sync', 'manifest_sha256': 'b' * 64})
        self.pending.write_text(marker)
        calls = (
            (writer_fixture.TEXT,),
            ('--update-index', str(self.root / 'unused.json'), 'author', 'reviewer'),
            ('--recover-pending',),
        )
        for args in calls:
            with self.subTest(args=args):
                result = subprocess.run(['bash', str(self.script), *args],
                                        capture_output=True, text=True, timeout=15)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(recovery.INVALID_TRANSACTION, result.stderr)
                self.assertNotIn('Traceback', result.stderr)
                self.assertEqual(self.pending.read_text(), marker)

    def test_MUTATION_READ_ONLY_VALIDATOR(self):
        record = self.append_record(version=2)
        self.pending.write_text(json.dumps(record, sort_keys=True))
        before = (self.pending.read_bytes(), self.pending.stat().st_ino,
                  self.pending.stat().st_mtime_ns, self.source.read_bytes(),
                  self.index_path.read_bytes(), sorted(p.name for p in self.queue.iterdir()))
        self.assertTrue(recovery.validate_pending_locked(self.rules))
        after = (self.pending.read_bytes(), self.pending.stat().st_ino,
                 self.pending.stat().st_mtime_ns, self.source.read_bytes(),
                 self.index_path.read_bytes(), sorted(p.name for p in self.queue.iterdir()))
        self.assertEqual(after, before)

    def test_MUTATION_GENERATED_LOCK(self):
        root = self.root / 'generated'
        root.mkdir()
        rules = self.rules
        contents = {
            'baloot-autopilot3/rules/standing-lessons.md': (rules / 'standing-lessons.md').read_bytes(),
        }
        for name in li.FILES:
            contents['baloot-autopilot3/rules/' + name] = (rules / name).read_bytes()
        for name in ('lesson_index.py', 'lesson_select.py'):
            contents['baloot-autopilot3/sup/' + name] = (SUP / name).read_bytes()
        contents['baloot-autopilot3/sup/lesson_inventory.py'] = (
            SUP / 'lesson_inventory.py').read_bytes()
        generation = code_generation.materialize(root, contents, 'd' * 40)
        lock = root / 'baloot-autopilot3/rules/standing-lessons.md.lock'
        alias = generation / 'baloot-autopilot3/rules/standing-lessons.md.lock'
        self.assertTrue(lock.is_file())
        self.assertTrue(alias.is_symlink())
        self.assertEqual(alias.resolve(), lock)
        result = subprocess.run(
            [sys.executable, '-B', str(generation / 'baloot-autopilot3/sup/lesson_select.py'),
             'select', str(generation / 'baloot-autopilot3/rules'),
             '--role', 'prep', '--flow', 'prep'],
            capture_output=True, text=True, timeout=15,
            env=dict(os.environ, PYTHONPATH=str(generation / 'baloot-autopilot3/sup')))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, (rules / 'standing-lessons.md').read_text())
        held = []
        original_flock = fcntl.flock

        def observe_lock(descriptor, operation):
            number = descriptor.fileno() if hasattr(descriptor, 'fileno') else descriptor
            target = os.path.realpath('/proc/self/fd/' + str(number))
            if operation & fcntl.LOCK_SH:
                held.append(target)
            return original_flock(descriptor, operation)

        with patch.object(li.fcntl, 'flock', observe_lock):
            li.load_generation(generation / 'baloot-autopilot3/rules')
        self.assertTrue(any(path.endswith('standing-lessons.md.lock') for path in held), repr(held))

    def test_runtime_lock_creation_is_race_safe_and_reuses_existing_generation(self):
        root = self.root / 'generated'
        root.mkdir()
        contents = {'baloot-autopilot3/prep.sh': b'#!/bin/sh\n'}
        real_open = os.open
        target = root / 'baloot-autopilot3/rules/standing-lessons.md.lock'

        def create_during_open(path, flags, mode=0o777, *, dir_fd=None):
            if Path(path) == target and flags & os.O_EXCL:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b'created concurrently')
                raise FileExistsError
            if dir_fd is None:
                return real_open(path, flags, mode)
            return real_open(path, flags, mode, dir_fd=dir_fd)

        with patch.object(os, 'open', create_during_open):
            generation = code_generation.materialize(root, contents, 'e' * 40)
        self.assertEqual(target.read_bytes(), b'created concurrently')
        target.unlink()
        reused = code_generation.materialize(root, contents, 'e' * 40)
        self.assertEqual(reused, generation)
        self.assertTrue(target.is_file())
        self.assertTrue(target.is_file())
        self.assertEqual(target.read_bytes(), b'')

    def test_runtime_lock_creation_retry_and_existing_target_preservation(self):
        root = self.root / 'retry'
        root.mkdir()
        contents = {'baloot-autopilot3/prep.sh': b'#!/bin/sh\n'}
        target = root / 'baloot-autopilot3/rules/standing-lessons.md.lock'
        real_close = os.close
        failed = []

        def crash_after_create(descriptor):
            real_close(descriptor)
            if not failed:
                failed.append(True)
                raise OSError('simulated crash after lock creation')

        with patch.object(os, 'close', crash_after_create):
            with self.assertRaisesRegex(OSError, 'simulated crash'):
                code_generation.materialize(root, contents, '1' * 40)
        self.assertTrue(target.is_file())
        generation = code_generation.materialize(root, contents, '1' * 40)
        inode = target.stat().st_ino
        target.write_bytes(b'pre-existing lock bytes')
        code_generation.materialize(root, contents, '2' * 40)
        self.assertEqual(target.stat().st_ino, inode)
        self.assertEqual(target.read_bytes(), b'pre-existing lock bytes')
        self.assertTrue((generation / 'baloot-autopilot3/rules/standing-lessons.md.lock').is_symlink())

    def test_nonregular_and_symlink_runtime_lock_have_distinct_refusals(self):
        for kind, expected in (('directory', 'non-regular lesson runtime lock target'),
                               ('symlink', 'symlink lesson runtime lock target')):
            with self.subTest(kind=kind):
                root = self.root / kind
                target = root / 'baloot-autopilot3/rules/standing-lessons.md.lock'
                target.parent.mkdir(parents=True)
                if kind == 'directory':
                    target.mkdir()
                else:
                    target.symlink_to(root / 'outside')
                with self.assertRaisesRegex(ValueError, expected):
                    code_generation.materialize(
                        root, {'baloot-autopilot3/prep.sh': b'run\n'}, 'f' * 40)

    def test_landed_refusal_and_non_landed_scope_are_preserved(self):
        result = subprocess.run(['bash', str(self.script), '--recover-pending'],
                                env=dict(os.environ, AP3_LANDED_GENERATION='/landed'),
                                capture_output=True, text=True, timeout=15)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('update a candidate and land', result.stderr)
        self.pack_fixture()
        target = self.rules / '.standing-lessons.pending'
        target.write_text('{}')
        pilot = self.remote / 'baloot-autopilot3'
        parked = self.remote / 'pilot-source'
        pilot.rename(parked)
        pilot.symlink_to(parked, target_is_directory=True)
        with patch.dict(os.environ, {'AP3_LANDED_GENERATION': 'generation'}):
            self.run_pack()
        self.assertEqual(target.read_text(), '{}')


if __name__ == '__main__':
    unittest.main()
