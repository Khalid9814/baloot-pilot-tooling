"""L2 writer/metadata and real cmdlink packer regressions; no live sync."""
from sup.cmdlink.source import read_cmdlink
import copy
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import types
import unittest
from unittest.mock import patch

from sup import lesson_index as li
from sup.tests import test_audit8_b10_lessons as writer_fixture
from sup.tests import test_audit8_b4_sync as sync_fixture

TEXT = writer_fixture.TEXT
SOURCE = sync_fixture.SOURCE

PACKER = read_cmdlink(SOURCE).split("AP3_SYNC_PY=$(cat <<'PY'\n", 1)[1].split('\nPY\n)', 1)[0]


class Publication(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.script, self.source, self.queue = writer_fixture.LessonAppend().fixture(self.root)
        self.rules = self.source.parent
        self.index = self.rules/li.FILES[0]
        self.pending = self.rules/'.standing-lessons.pending'

    def invoke(self, *args, env=None):
        return subprocess.run(['bash', str(self.script), *(args or (TEXT,))], env=env,
                              capture_output=True, text=True, timeout=15)

    def stage(self, destination):
        """Kill the actual writer just before a selected durable rename."""
        hook = self.root/'hook'; hook.mkdir(exist_ok=True)
        (hook/'sitecustomize.py').write_text(
            'import os\noriginal=os.replace\n'
            'def replace(src,dst):\n'
            '    if str(dst)==os.environ["CRASH_DEST"]: os._exit(71)\n'
            '    return original(src,dst)\n'
            'os.replace=replace\n')
        env = dict(os.environ, PYTHONPATH=str(hook), CRASH_DEST=str(destination))
        result = self.invoke(env=env)
        self.assertEqual(result.returncode, 71, result.stderr)
        self.assertTrue(self.pending.exists())
        return json.loads(self.pending.read_text())

    def test_append_keeps_metadata_and_refreshes_separator_source_hash(self):
        old = li.load_json(self.index)
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        index = li.load_json(self.index)
        self.assertEqual(li.validate_files(self.rules), 2)
        self.assertNotEqual(old['lessons'][-1]['source_sha256'], index['lessons'][0]['source_sha256'])
        self.assertEqual(index['lessons'][-1]['review_status'], 'unreviewed')
        index['lessons'][1]['dependencies'] = [1]
        self.index.write_text(json.dumps(index))
        self.assertEqual(self.invoke(TEXT+' Next incident.').returncode, 0)
        self.assertEqual(li.validate_files(self.rules), 3)
        self.assertEqual(li.load_json(self.index)['lessons'][1]['dependencies'], [1])

    def test_kill_before_archive_index_and_outbox_recovers_without_duplicate(self):
        for phase in ('archive', 'index', 'outbox'):
            with self.subTest(phase=phase):
                # Each phase uses a fresh writer fixture.
                child = Publication(); child.setUp(); self.addCleanup(child.doCleanups)
                target = {'archive': child.source, 'index': child.index,
                          'outbox': child.queue/('lesson-'+hashlib.sha256(TEXT.encode()).hexdigest()+'-2.cmd')}[phase]
                child.stage(target)
                with self.assertRaisesRegex(ValueError, 'pending'):
                    li.validate_files(child.rules)
                result = child.invoke()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(li.validate_files(child.rules), 2)
                self.assertEqual(child.source.read_text().count(TEXT), 1)
                self.assertEqual(len(list(child.queue.glob('*.cmd'))), 1)
                self.assertFalse(child.pending.exists())

    def test_same_text_retry_still_finishes_existing_journal(self):
        self.stage(self.index)
        result=self.invoke()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(self.source.read_text().count(TEXT),1)
        self.assertEqual(len(list(self.queue.glob('*.cmd'))),1)

    def test_recovery_only_finishes_pending_and_no_journal_does_not_lock_reader(self):
        lock=self.rules/'standing-lessons.md.lock'
        lock.touch()
        inode=lock.stat().st_ino
        result=self.invoke('--recover')
        self.assertEqual(result.returncode,0,result.stderr)
        with lock.open('rb') as held:
            fcntl.flock(held,fcntl.LOCK_SH|fcntl.LOCK_NB)
            result=self.invoke('--recover')
            self.assertEqual(result.returncode,0,result.stderr)
        self.stage(self.index)
        result=self.invoke('--recover')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(lock.stat().st_ino,inode)
        self.assertFalse(self.pending.exists())
        self.assertEqual(self.source.read_text().count(TEXT),1)
        self.assertEqual(len(list(self.queue.glob('*.cmd'))),1)

    def test_recovery_keeps_malformed_or_symlinked_journal(self):
        for symlink in (False,True):
            with self.subTest(symlink=symlink):
                if symlink:
                    target=self.root/'target';target.write_text('{}')
                    self.pending.symlink_to(target)
                else:self.pending.write_text('{bad')
                result=self.invoke('--recover')
                self.assertNotEqual(result.returncode,0)
                self.assertTrue(self.pending.is_symlink() if symlink else self.pending.exists())
                self.pending.unlink()

    def test_pre_index_v2_journal_upgrade_recovers(self):
        old = li.load_json(self.index)
        record = self.stage(self.index)
        # This is precisely the pre-upgrade crash: archive new, index old.
        legacy = {key: record[key] for key in ('version', 'text', 'number', 'before', 'after', 'mode', 'date')}
        legacy['version'] = 2
        legacy['id'] = hashlib.sha256(json.dumps(legacy, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
        self.pending.write_text(json.dumps(legacy))
        self.assertEqual(li.load_json(self.index), old)
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(li.validate_files(self.rules), 2)
        self.assertEqual(self.source.read_text().count(TEXT), 1)

    def test_bad_metadata_rejected_before_archive_journal_or_outbox(self):
        original = li.load_json(self.index)
        before = self.source.read_bytes()
        for field, value in [('source_sha256', '0'*64), ('lessons', []), ('schema_version', 2)]:
            bad = copy.deepcopy(original); bad[field] = value
            self.index.write_text(json.dumps(bad))
            result = self.invoke()
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(self.source.read_bytes(), before)
            self.assertFalse(self.pending.exists())
            self.assertFalse(list(self.queue.iterdir()))
        self.index.write_text(json.dumps(original))
        self.assertEqual(self.invoke().returncode, 0)

    def test_update_validates_review_records_old_new_and_recovers(self):
        self.assertEqual(self.invoke().returncode, 0)
        old = li.load_json(self.index)
        new = copy.deepcopy(old); new['lessons'][1]['dependencies'] = [1]
        candidate = self.root/'candidate.json'
        candidate.write_text(json.dumps(new))
        args = ('--update-index', str(candidate), 'author', 'reviewer')
        before = self.source.read_bytes()
        # Outbox failure leaves a valid metadata update and durable retry intent.
        for p in self.queue.iterdir(): p.unlink()
        self.queue.rmdir()
        self.assertNotEqual(self.invoke(*args).returncode, 0)
        with self.assertRaisesRegex(ValueError, 'pending'): li.validate_files(self.rules)
        self.queue.mkdir()
        result = self.invoke(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.source.read_bytes(), before)
        self.assertEqual(li.validate_files(self.rules), 2)
        self.assertEqual(li.load_json(self.index), new)
        audits = list(self.rules.glob('.standing-lessons.update-*.json'))
        self.assertEqual(len(audits), 1)
        audit = li.load_json(audits[0])
        self.assertEqual((audit['index_before'], audit['index_after']), (old, new))
        self.assertEqual((audit['author'], audit['reviewer']), ('author', 'reviewer'))
        self.assertEqual(len(list(self.queue.iterdir())), 1)
        self.assertFalse(self.pending.exists())
        for invalid in ([2], [99], [1, 1]):
            bad = copy.deepcopy(new); bad['lessons'][1]['dependencies'] = invalid
            candidate.write_text(json.dumps(bad))
            self.assertNotEqual(self.invoke(*args).returncode, 0)
            self.assertEqual(li.load_json(self.index), new)
            self.assertFalse(self.pending.exists())
        candidate.write_text(json.dumps(new))
        self.assertNotEqual(self.invoke('--update-index', str(candidate), 'same', 'same').returncode, 0)
        self.assertNotEqual(self.invoke('--update-index', str(candidate), '', 'reviewer').returncode, 0)


class SyncGeneration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        sync_fixture.SyncTests().fixture(self.root)
        self.remote = self.root/'remote'
        self.rules = self.remote/'baloot-autopilot3/rules'

    def pack(self):
        output = io.BytesIO()
        with patch.object(sys, 'argv', ['packer', 'pack', str(self.remote)]), \
             patch.object(sys, 'stdout', types.SimpleNamespace(buffer=output)), \
             patch.object(subprocess, 'run', return_value=types.SimpleNamespace(returncode=0, stdout='a'*40)):
            exec(compile(PACKER, str(SOURCE)+':AP3_SYNC_PY', 'exec'), {})
        return output.getvalue()

    def test_mixed_generation_interleaving_is_prevented_by_real_lesson_lock(self):
        index = self.rules/li.FILES[0]
        source = self.rules/'standing-lessons.md'
        before = source.read_text()
        after = before+'\n2. Publish archive and metadata while holding their one existing writer lock.\n'
        read_bytes = Path.read_bytes
        blocked = []
        def read_then_write(path):
            data = read_bytes(path)
            if path == index:
                with (self.rules/'standing-lessons.md.lock').open('rb') as lock:
                    try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError: blocked.append(True)
                    else:
                        source.write_text(after)
                        index.write_text(json.dumps(li.bootstrap(after)))
            return data
        with patch.object(Path, 'read_bytes', read_then_write):
            raw = self.pack()
        self.assertEqual(blocked, [True])
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            text = archive.extractfile('baloot-autopilot3/rules/standing-lessons.md').read().decode()
            metadata = json.load(archive.extractfile('baloot-autopilot3/rules/'+li.FILES[0]))
        self.assertEqual(text, before)
        li.validate_index(text, metadata)
        with (self.rules/'standing-lessons.md.lock').open('rb') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_busy_pending_stale_or_missing_generation_never_emits_archive(self):
        source = self.rules/'standing-lessons.md'
        before = source.read_text()
        with (self.rules/'standing-lessons.md.lock').open('rb') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError): self.pack()
        pending = self.rules/'.standing-lessons.pending'; pending.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'pending'): self.pack()
        pending.unlink()
        source.write_text(before+'\n2. This stale unsupported append must not be transferred to the other host.\n')
        with self.assertRaises(ValueError): self.pack()
        source.write_text(before)
        (self.rules/li.FILES[0]).unlink()
        with self.assertRaisesRegex(ValueError, 'missing regular lesson'): self.pack()
        (self.rules/li.FILES[0]).write_text(json.dumps(li.bootstrap(before)))
        self.assertTrue(self.pack())

    def install(self, raw, env=None):
        archive = self.root/'code.tar'; archive.write_bytes(raw)
        return subprocess.run([sys.executable, '-B', '-c', PACKER, 'install',
                               str(self.root/'local'), str(archive)], env=env,
                              capture_output=True, text=True, timeout=15)

    def test_receiver_lock_and_killed_install_keep_readers_closed_until_retry(self):
        local = self.root/'local/baloot-autopilot3/rules'
        lock_path = local/'standing-lessons.md.lock'
        inode = lock_path.stat().st_ino
        after = (self.rules/'standing-lessons.md').read_text()+'\n2. Recover interrupted installation before exposing the new lesson generation.\n'
        (self.rules/'standing-lessons.md').write_text(after)
        (self.rules/li.FILES[0]).write_text(json.dumps(li.bootstrap(after)))
        raw = self.pack()
        with lock_path.open('rb') as lock:
            fcntl.flock(lock, fcntl.LOCK_SH)
            result = self.install(raw)
            self.assertNotEqual(result.returncode, 0, result.stderr)
            self.assertFalse((local/'.standing-lessons.pending').exists())
        hook = self.root/'hook'; hook.mkdir()
        # Sorted install replaces index before archive: kill in that exact gap.
        (hook/'sitecustomize.py').write_text(
            'import os\noriginal=os.replace\n'
            'def replace(src,dst):\n'
            '    if str(dst)==os.environ["CRASH_DEST"]: os._exit(71)\n'
            '    return original(src,dst)\n'
            'os.replace=replace\n')
        env = dict(os.environ, PYTHONPATH=str(hook), CRASH_DEST=str(local/'standing-lessons.md'))
        self.assertEqual(self.install(raw, env=env).returncode, 71)
        with self.assertRaisesRegex(ValueError, 'pending'): li.validate_files(local)
        self.assertNotEqual(li.render_archive(li.load_json(local/li.FILES[0])), (local/'standing-lessons.md').read_text())
        result = self.install(raw)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(li.validate_files(local), 2)
        self.assertFalse((local/'.standing-lessons.pending').exists())
        self.assertEqual(lock_path.stat().st_ino, inode)

    def test_receiver_rejects_hash_valid_mixed_generation_before_install(self):
        raw = self.pack()
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            data = {m.name: archive.extractfile(m).read() for m in archive}
        manifest = json.loads(data['manifest.json'])
        name = 'baloot-autopilot3/rules/standing-lessons.md'
        data[name] += b'\n2. This unsupported source change must never install alongside an old index.\n'
        manifest[name]['sha256'] = hashlib.sha256(data[name]).hexdigest()
        data['manifest.json'] = json.dumps(manifest).encode()
        output = io.BytesIO()
        with tarfile.open(fileobj=output, mode='w') as archive:
            for name, content in data.items():
                member = tarfile.TarInfo(name); member.size = len(content)
                archive.addfile(member, io.BytesIO(content))
        local = self.root/'local/baloot-autopilot3/rules'
        before = {p.name: p.read_bytes() for p in local.iterdir()}
        result = self.install(output.getvalue())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('lesson generation mismatch', result.stderr)
        self.assertEqual({p.name: p.read_bytes() for p in local.iterdir()}, before)

    def test_receiver_preserves_local_writer_or_malformed_recovery_intent(self):
        local = self.root/'local/baloot-autopilot3/rules'
        pending = local/'.standing-lessons.pending'
        raw = self.pack()
        for intent in ({'version': 3, 'operation': 'append'},
                       {'operation': 'ap3-sync', 'manifest_sha256': None}):
            pending.write_text(json.dumps(intent))
            before = {p.name: p.read_bytes() for p in local.iterdir()}
            result = self.install(raw)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('local lesson publication pending recovery', result.stderr)
            self.assertEqual({p.name: p.read_bytes() for p in local.iterdir()}, before)
        pending.unlink()
        self.assertEqual(self.install(raw).returncode, 0)


if __name__ == '__main__': unittest.main()
