import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from contextlib import ExitStack
from types import MappingProxyType
from unittest.mock import patch
from sup.tests.test_p0_48b_cmdlink_payload import AUTHORITY_MEMBERS

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'sup'))

import sync_result
from code_generation import SourcePayload, capture_source_payload
from release_bundle import pack_release


class PackReleaseReviewTests(unittest.TestCase):
    def payload(self, contents=None, types=None):
        contents = dict(contents or {})
        contents.update({name: contents.get(name, b'payload') for name in pack_release.REQUIRED})
        contents.update({name: contents.get(name, b'authority code') for name in AUTHORITY_MEMBERS})
        kinds = dict(types or {})
        kinds.update({name: kinds.get(name, 'file') for name in contents})
        return SourcePayload(
            MappingProxyType(contents), 'a' * 40,
            MappingProxyType({name: 0o644 for name in contents}),
            MappingProxyType(kinds),
        )

    def root(self, directory):
        root = Path(directory)
        (root / 'baloot-autopilot3/rules').mkdir(parents=True)
        (root / 'codex-tasks').mkdir()
        (root / 'baloot-autopilot3/rules/standing-lessons.md.lock').touch()
        return root

    def test_build_exports_the_captured_payload(self):
        import hashlib
        names = tuple(member[len('baloot-autopilot3/sup/'):] for member in AUTHORITY_MEMBERS)
        with tempfile.TemporaryDirectory() as directory:
            root = self.root(directory)
            for name in pack_release.REQUIRED:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'{}')
            source_root = ROOT / 'sup'
            retained = {name: (source_root / name).read_bytes() for name in names}
            for name in names:
                path = root / 'baloot-autopilot3/sup' / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(retained[name])
            payload = capture_source_payload(root, commit='a' * 40)
            state = root / 'baloot-autopilot3/baloot-state'
            state.mkdir()
            (state / '.claimlock.mutex').touch()
            with patch.object(pack_release, '_capture', return_value=payload):
                with patch('state_generation.snapshot',
                           return_value={'files': {}, 'authority': {}}):
                    with patch('state_generation.pr_revision', return_value='b' * 64):
                        with patch('state_generation.revision', return_value='c' * 64):
                            outer = pack_release.build(
                                root, '1', 'b' * 64, payload.identity()
                            )
            with tarfile.open(fileobj=io.BytesIO(outer)) as archive:
                manifest = json.loads(archive.extractfile('authority.json').read())
                code = archive.extractfile('code.tar').read()
            with tarfile.open(fileobj=io.BytesIO(code)) as archive:
                for name, raw in retained.items():
                    self.assertEqual(
                        archive.extractfile('baloot-autopilot3/sup/' + name).read(), raw
                    )
            installed = root / 'installed'
            for name, raw in retained.items():
                path = installed / 'baloot-autopilot3/sup' / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(raw)
            (installed / 'codex-tasks').mkdir()
            pointer = installed / 'codex-tasks/.ap3-current.json'
            pointer.write_text(json.dumps({'generation': payload.identity()}))
            worker_state = installed / 'baloot-autopilot3/baloot-state'
            import state_generation
            with patch.object(state_generation, '__file__', str(
                    installed / 'baloot-autopilot3/sup/state_generation.py')):
                sync_result.check_exact_code(worker_state, manifest, payload.identity())
        expected = hashlib.sha256()
        for name, raw in retained.items():
            expected.update(name.encode('utf-8'))
            expected.update(b'\0')
            expected.update(raw)
        self.assertEqual(manifest['authority_code'], expected.hexdigest())
    def test_missing_captured_authority_file_refuses_without_output(self):
        contents = dict(self.payload().contents)
        del contents[AUTHORITY_MEMBERS[-1]]
        base = self.payload()
        payload = SourcePayload(
            MappingProxyType(contents), base.commit, base.modes, base.types,
        )
        output = io.BytesIO()
        errors = io.StringIO()
        with patch.object(pack_release, '_capture', return_value=payload):
            with patch.object(sync_result, 'export_exact', side_effect=lambda *args, **kwargs:
                              sync_result.authority_code(kwargs['captured_payload'])):
                with patch.object(pack_release.sys, 'stdout',
                                  type('Stdout', (), {'buffer': output})()):
                    with patch.object(pack_release.sys, 'stderr', errors):
                        result = pack_release.main([
                            'pack-release', '/tmp', '1', 'b' * 64, payload.identity(),
                        ])
        self.assertEqual(result, 1)
        self.assertEqual(errors.getvalue(),
                         'captured payload missing authority code file\n')
        self.assertEqual(output.getvalue(), b'')
    def test_journal_refusal_matches_existing_pack_rule(self):
        from lessons.recovery import JournalRefusal

        contents = {name: b'{}' for name in pack_release.REQUIRED}
        contents['baloot-autopilot3/rules/standing-lessons.md'] = b'lessons'
        payload = self.payload(contents)
        with tempfile.TemporaryDirectory() as directory:
            root = self.root(directory)
            pending = root / 'baloot-autopilot3/rules/.standing-lessons.pending'
            pending.write_text('pending')
            with patch('lessons.recovery.recover_pending', side_effect=JournalRefusal('refused')):
                with patch('lesson_index.archive_snapshot') as lock:
                    lock.return_value.__enter__.return_value = None
                    with patch('lesson_index.validate_generation'):
                        with patch('code_generation.capture_source_payload', return_value=payload):
                            self.assertIs(pack_release._capture(root), payload)
            pending.unlink()
            pending.symlink_to(root / 'missing')
            with patch('lessons.recovery.recover_pending', side_effect=JournalRefusal('refused')):
                with self.assertRaises(JournalRefusal) as error:
                    pack_release._capture(root)
        self.assertEqual(str(error.exception), 'refused')

    def test_lesson_members_must_exist_and_be_regular_files(self):
        from lesson_index import FILES

        names = ['baloot-autopilot3/rules/standing-lessons.md', *[
            'baloot-autopilot3/rules/' + name for name in FILES
        ]]
        for missing, wrong_type in ((names[0], None), (None, names[0])):
            with self.subTest(missing=missing, wrong_type=wrong_type):
                payload = self.payload()
                contents = dict(payload.contents)
                types = dict(payload.types)
                if missing:
                    del contents[missing]
                    del types[missing]
                if wrong_type:
                    types[wrong_type] = 'symlink'
                invalid = SourcePayload(
                    MappingProxyType(contents), payload.commit,
                    MappingProxyType(payload.modes), MappingProxyType(types),
                )
                with tempfile.TemporaryDirectory() as directory:
                    root = self.root(directory)
                    with ExitStack() as stack:
                        stack.enter_context(patch('lessons.recovery.recover_pending'))
                        lock = stack.enter_context(patch('lesson_index.archive_snapshot'))
                        lock.return_value.__enter__.return_value = None
                        stack.enter_context(patch('code_generation.capture_source_payload',
                                                 return_value=invalid))
                        with self.assertRaises(ValueError) as error:
                            pack_release._capture(root)
                self.assertEqual(str(error.exception),
                                 'incomplete manifest: missing regular lesson member')
        payload = self.payload()
        contents = dict(payload.contents)
        del contents[pack_release.REQUIRED[-1]]
        incomplete = SourcePayload(
            MappingProxyType(contents), payload.commit, payload.modes, payload.types,
        )
        with self.assertRaises(ValueError) as error:
            pack_release._inner_archive(incomplete)
        self.assertEqual(str(error.exception),
                         'incomplete manifest: missing required runtime member')

    def test_real_module_subprocess_refuses_with_one_line(self):
        result = subprocess.run(
            [sys.executable, '-B', str(ROOT / 'sup/release_bundle/pack_release.py'),
             'pack-release', '/tmp', '1', 'a' * 64, 'invalid'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, text=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr, 'invalid pack-release arguments\n')

    def test_real_module_subprocess_succeeds(self):
        payload = self.payload()
        with tempfile.TemporaryDirectory() as directory:
            bootstrap = Path(directory, 'sitecustomize.py')
            bootstrap.write_text(
                'import sys, types\nfrom types import MappingProxyType\n'
                'class Payload:\n'
                '    commit = ' + repr(payload.commit) + '\n'
                '    contents = MappingProxyType(' + repr(dict(payload.contents)) + ')\n'
                '    modes = MappingProxyType(' + repr(dict(payload.modes)) + ')\n'
                '    types = MappingProxyType(' + repr(dict(payload.types)) + ')\n'
                '    def identity(self): return ' + repr(payload.identity()) + '\n'
                '    def wire_entries(self): return {n: {"type": self.types[n], '
                '"mode": self.modes[n]} for n in self.contents}\n'
                'capture = types.ModuleType("code_generation")\n'
                'capture.capture_source_payload = lambda root: Payload()\n'
                'sys.modules["code_generation"] = capture\n'
                'export = types.ModuleType("sync_result")\n'
                'export.export_exact = lambda *args, **kwargs: {}\n'
                'sys.modules["sync_result"] = export\n'
            )
            env = dict(os.environ, PYTHONPATH=directory, AP3_LANDED_GENERATION='landed')
            result = subprocess.run(
                [sys.executable, '-B', str(ROOT / 'sup/release_bundle/pack_release.py'),
                 'pack-release', directory, '1', 'b' * 64, payload.identity()],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, env=env,
            )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, b'')
        with tarfile.open(fileobj=io.BytesIO(result.stdout)) as archive:
            self.assertEqual(archive.getnames(), ['code.tar', 'authority.json'])

if __name__ == '__main__':
    unittest.main()
