"""Exact extraction, closure refusal and snapshot retention regressions."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from sup.checks.verify_prep_extraction import verify, reconstruct
from sup.tests.support.prep_source import read_prep

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('prep_snapshot', ROOT/'sup/prep/snapshot.py')
SNAP = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SNAP)


def writable_remove(root):
    if not root.exists():
        return  # A snapshot inside a private TemporaryDirectory is already gone.
    for path in root.rglob('*'):
        if path.is_dir():
            path.chmod(0o700)
    root.chmod(0o700)
    shutil.rmtree(root)


class Proof(unittest.TestCase):
    def setUp(self):
        # Pinning fixtures must never sweep the invoking host's snapshot root.
        self.retirement = patch.object(SNAP, 'retire_snapshots')
        self.retirement.start()
        self.addCleanup(self.retirement.stop)

    def test_certificate_and_all_86_function_definitions(self):
        result = verify()
        self.assertEqual(result['functions'], 86)
        self.assertEqual(result['reconstruction'], 'PASS')

    def test_changed_module_cannot_reconstruct_or_expand(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shutil.copytree(ROOT/'sup/prep', root/'sup/prep')
            shutil.copy2(ROOT/'prep.sh', root/'prep.sh')
            closure = json.loads((root/'sup/prep/closure.json').read_bytes())
            for name in closure['files']:
                source = ROOT/name
                target = root/name
                if not target.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)
            path = root/'sup/prep/publication.sh'
            path.write_bytes(path.read_bytes()+b'echo UNACCOUNTED\n')
            with self.assertRaises(ValueError):
                reconstruct(root)
            with self.assertRaises(ValueError):
                read_prep(root/'prep.sh')

    def test_missing_or_unreadable_module_before_snapshot_or_effects(self):
        manifest = (ROOT/'sup/prep/closure.json').read_bytes()
        for kind in ('missing', 'unreadable', 'changed', 'syntax'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                shutil.copytree(ROOT/'sup/prep', root/'sup/prep')
                shutil.copy2(ROOT/'prep.sh', root/'prep.sh')
                # Helpers are read only; fixture supplies the exact recorded bytes.
                for name in json.loads(manifest)['files']:
                    dest = root/name
                    if not dest.exists():
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(ROOT/name, dest)
                path = root/'sup/prep/repair-existing.sh'
                data = json.loads(manifest)
                if kind == 'missing':
                    path.unlink()
                elif kind == 'unreadable':
                    path.chmod(0)
                else:
                    path.write_text('if broken\n' if kind == 'syntax' else 'echo CHANGED\n')
                    if kind == 'syntax':
                        data['files'][str(path.relative_to(root))] = hashlib.sha256(path.read_bytes()).hexdigest()
                with patch.object(SNAP.tempfile, 'mkdtemp', side_effect=AssertionError('snapshot created')):
                    with self.assertRaises((OSError, ValueError)):
                        SNAP.pin(root/'prep.sh', json.dumps(data).encode())
                # Actual entry must refuse too; the manifest is still sealed.
                result = subprocess.run(['bash', root/'prep.sh', '2'],
                                        env=dict(os.environ, BALOOT2_SHADOW='0', TMPDIR=str(root)),
                                        capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('prep snapshot refused', result.stderr)
                self.assertFalse((root/'baloot-state').exists())

    def test_snapshot_keeps_complete_old_closure_after_live_pointer_switch(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            old = root/'old'; new = root/'new'
            for dest in (old, new):
                shutil.copytree(ROOT/'sup/prep', dest/'sup/prep')
                shutil.copy2(ROOT/'prep.sh', dest/'prep.sh')
                for name in json.loads((dest/'sup/prep/closure.json').read_bytes())['files']:
                    path = dest/name
                    if not path.exists():
                        path.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(ROOT/name, path)
            current = root/'current'; current.symlink_to(old)
            manifest = (old/'sup/prep/closure.json').read_bytes()
            snap = Path(SNAP.pin(current/'prep.sh', manifest))
            self.addCleanup(writable_remove, snap)
            current.unlink(); current.symlink_to(new)
            (new/'sup/prep/publication.sh').write_text('echo NEW\n')
            self.assertEqual((snap/'sup/prep/publication.sh').read_bytes(),
                             (ROOT/'sup/prep/publication.sh').read_bytes())
            with patch.dict(os.environ, BALOOT_SNAPSHOT=str(snap/'prep.sh')):
                self.assertEqual(SNAP.pin(snap/'prep.sh', manifest), str(snap))
            # Exercise a child shell through the pinned source path after switching.
            result = subprocess.run(['bash', '-c',
                '. "$PREP_SOURCE_ROOT/sup/prep/publication.sh"; declare -F gpush'],
                env=dict(os.environ, PREP_SOURCE_ROOT=str(snap)), capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('gpush', result.stdout)

    def test_generation_payload_and_materialization_keep_every_closure_member(self):
        sys.path.insert(0, str(ROOT/'sup'))
        self.addCleanup(sys.path.remove, str(ROOT/'sup'))
        from code_generation import source_payload, materialize
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            stage = root/'stage'
            pilot = stage/'baloot-autopilot3'
            manifest = (ROOT/'sup/prep/closure.json').read_bytes()
            names = ['prep.sh', 'sup/prep/closure.json', *json.loads(manifest)['files']]
            for name in names:
                dest = pilot/name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT/name, dest)
            contents, commit, modes, types = source_payload(stage, commit='a'*40, qualified=True)
            expected = {'baloot-autopilot3/'+name for name in names}
            self.assertEqual(set(contents), expected)
            installed = materialize(root/'worker', contents, commit, modes, types)
            for name in names:
                path = installed/'baloot-autopilot3'/name
                self.assertTrue(path.is_file(), name)
                if not name.endswith(('.py', '.sh')):
                    self.assertEqual(path.read_bytes(), (ROOT/name).read_bytes())
            origin = installed/'baloot-autopilot3'
            snapshot = Path(SNAP.pin(origin/'prep.sh', manifest, origin))
            self.addCleanup(writable_remove, snapshot)
            self.assertEqual((snapshot/'prep.sh').read_bytes(), (origin/'prep.sh').read_bytes())
            with patch.dict(os.environ, BALOOT_SNAPSHOT=str(snapshot/'prep.sh')):
                self.assertEqual(SNAP.pin(snapshot/'prep.sh', manifest, origin), str(snapshot))
            self.assertIn(str(origin).encode(), (snapshot/'sup/prep/runtime.sh').read_bytes())
            # Execute the real entry bootstrap through its snapshot re-exec,
            # ending the probe before the first legacy helper can run.
            prefix = (origin/'prep.sh').read_text().split(
                'source "$PREP_SOURCE_ROOT/sup/patch-id.sh"', 1)[0]
            probe = origin/'probe.sh'
            origin.chmod(0o755)  # Test-only probe; production generation stays read-only.
            probe.write_text(prefix + 'printf "%s\\n" "$_prep_root"\n')
            origin.chmod(0o555)
            result = subprocess.run(['bash', probe, '2'],
                env=dict(os.environ, BALOOT2_SHADOW='0', TMPDIR=str(root)), capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            executed = Path(result.stdout.strip())
            self.addCleanup(writable_remove, executed)
            self.assertEqual((executed/'sup/prep/runtime.sh').read_bytes(),
                             (origin/'sup/prep/runtime.sh').read_bytes())
            changed = origin/'sup/prep/runtime.sh'
            changed.chmod(0o600)
            changed.write_bytes(changed.read_bytes().replace(str(origin).encode(),
                ('/home/khalid/work/'+'baloot-autopilot3').encode()))
            with self.assertRaises(ValueError):
                SNAP.pin(origin/'prep.sh', manifest, origin)
            # A retained snapshot remains independent of the damaged source.
            with patch.dict(os.environ, BALOOT_SNAPSHOT=str(snapshot/'prep.sh')):
                self.assertEqual(SNAP.pin(snapshot/'prep.sh', manifest, origin), str(snapshot))

    def test_marker_cannot_reuse_a_writable_snapshot_shaped_directory(self):
        manifest = (ROOT/'sup/prep/closure.json').read_bytes()
        with tempfile.TemporaryDirectory(prefix='baloot-snap-') as temporary:
            root = Path(temporary)
            for name in ['prep.sh', 'sup/prep/closure.json', *json.loads(manifest)['files']]:
                dest = root/name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT/name, dest)
            with patch.dict(os.environ, BALOOT_SNAPSHOT=str(root/'prep.sh')):
                snapshot = Path(SNAP.pin(root/'prep.sh', manifest))
            self.addCleanup(writable_remove, snapshot)
            self.assertNotEqual(snapshot, root)
            self.assertFalse(snapshot.stat().st_mode & 0o222)
            self.assertEqual((snapshot/'prep.sh').read_bytes(), (ROOT/'prep.sh').read_bytes())

    def test_preview_exits_before_closure_access(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'prep.sh'
            shutil.copy2(ROOT/'prep.sh', path)
            result = subprocess.run(['bash', path, '2'],
                                    env=dict(os.environ, BALOOT2_SHADOW='1'),
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('prep preview', result.stdout)

    def test_entry_fences_precede_preview_with_original_bytes(self):
        source = (ROOT/'prep.sh').read_text()
        parent = reconstruct().decode()
        preview = '# Shadow is a nonexecuting preview'
        # Both original fence blocks remain byte-identical and in original order.
        self.assertEqual(source[:source.index(preview)], parent[:parent.index(preview)])
        for fence, code in [('landed_entry.py', 41), ('code_generation.py', 42)]:
            with self.subTest(fence=fence), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                path = (root/'generations/g/baloot-autopilot3/prep.sh' if code == 41
                        else root/'baloot-autopilot3/prep.sh')
                path.parent.mkdir(parents=True)
                shutil.copy2(ROOT/'prep.sh', path)
                (path.parent/'sup').mkdir()
                (path.parent/'sup'/fence).write_text(
                    'import sys\nprint("FENCE", *sys.argv[1:])\nsys.exit('+str(code)+')\n')
                if code == 42:
                    (root/'codex-tasks').mkdir()
                    (root/'codex-tasks/.ap3-current.json').write_text('{}')
                env = dict(os.environ, BALOOT2_SHADOW='1')
                env.pop('AP3_LANDED_GENERATION', None)
                result = subprocess.run(['bash', path, '2', 'argument'], env=env,
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertIn('FENCE', result.stdout)
                self.assertIn('2 argument', result.stdout)
                self.assertNotIn('prep preview', result.stdout)
