import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from types import MappingProxyType
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'sup'))

import sync_result
from code_generation import SourcePayload
from release_bundle import pack_release


class PackReleaseReviewTests(unittest.TestCase):
    def payload(self, contents=None, types=None):
        contents = dict(contents or {})
        for name in pack_release.REQUIRED:
            contents.setdefault(name, b'payload')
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
        contents = {name: b'{}' for name in pack_release.REQUIRED}
        contents['baloot-autopilot3/rules/standing-lessons.md'] = b'lessons'
        payload = self.payload(contents)
        with patch.object(pack_release, '_capture', return_value=payload):
            with patch.object(sync_result, 'export_exact', return_value={}) as export:
                pack_release.build('/tmp', '1', 'b' * 64, payload.identity())
        self.assertIs(export.call_args.kwargs['captured_payload'], payload)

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

    def test_inner_archive_requires_each_runtime_member(self):
        payload = self.payload()
        contents = dict(payload.contents)
        del contents[pack_release.REQUIRED[-1]]
        incomplete = SourcePayload(
            MappingProxyType(contents), payload.commit, payload.modes,
            MappingProxyType({name: 'file' for name in contents}),
        )
        with self.assertRaises(ValueError) as error:
            pack_release._inner_archive(incomplete)
        self.assertEqual(str(error.exception),
                         'incomplete manifest: missing required runtime member')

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
                    with patch('lessons.recovery.recover_pending'):
                        with patch('lesson_index.archive_snapshot') as lock:
                            lock.return_value.__enter__.return_value = None
                            with patch('code_generation.capture_source_payload', return_value=invalid):
                                with self.assertRaises(ValueError) as error:
                                    pack_release._capture(root)
                self.assertEqual(str(error.exception),
                                 'incomplete manifest: missing regular lesson member')

    def test_landed_capture_maps_both_refusal_types(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.root(directory)
            for failure in (FileNotFoundError('missing'), ValueError('invalid')):
                with self.subTest(error=type(failure).__name__):
                    with patch.dict(os.environ, {'AP3_LANDED_GENERATION': 'landed'}):
                        with patch('code_generation.capture_source_payload', side_effect=failure):
                            with self.assertRaises(ValueError) as error:
                                pack_release._capture(root)
                    self.assertEqual(str(error.exception), 'captured code payload unavailable')

    def test_in_lock_capture_maps_both_refusal_types(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.root(directory)
            for failure in (FileNotFoundError('missing'), ValueError('invalid')):
                with self.subTest(error=type(failure).__name__):
                    observed = []

                    class Snapshot:
                        def __enter__(self):
                            return None

                        def __exit__(self, kind, error, traceback):
                            observed.append((kind, str(error)))

                    with patch.dict(os.environ, {'AP3_LANDED_GENERATION': ''}):
                        with patch('lessons.recovery.recover_pending'):
                            with patch('lesson_index.archive_snapshot', return_value=Snapshot()):
                                with patch('code_generation.capture_source_payload', side_effect=failure):
                                    with self.assertRaises(ValueError) as error:
                                        pack_release._capture(root)
                    self.assertEqual(str(error.exception), 'captured code payload unavailable')
                    self.assertEqual(observed, [(ValueError, 'captured code payload unavailable')])

    def test_authority_member_limit_is_enforced(self):
        payload = self.payload()
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(pack_release, '_capture', return_value=payload):
                with patch.object(pack_release, '_inner_archive', return_value=b'code'):
                    with patch.object(sync_result, 'export_exact', return_value={'oversized': '12345'}):
                        with patch.object(pack_release, 'MAX_RELEASE_MEMBER_BYTES', 4):
                            with self.assertRaises(ValueError) as error:
                                pack_release.build(directory, '1', 'b' * 64, payload.identity())
        self.assertEqual(str(error.exception), 'release archive exceeds size limit')

    def test_total_limit_refusal_keeps_stdout_empty(self):
        payload = self.payload()
        output = io.BytesIO()
        errors = io.StringIO()
        with patch.object(pack_release, '_capture', return_value=payload):
            with patch.object(pack_release, '_inner_archive', return_value=b'code'):
                with patch.object(sync_result, 'export_exact', return_value={}):
                    with patch.object(pack_release, 'MAX_RELEASE_BYTES', 1):
                        with patch.object(pack_release.sys, 'stdout',
                                          type('Stdout', (), {'buffer': output})()):
                            with patch.object(pack_release.sys, 'stderr', errors):
                                result = pack_release.main([
                                    'pack-release', '/tmp', '1', 'b' * 64,
                                    payload.identity(),
                                ])
        self.assertEqual(result, 1)
        self.assertEqual(errors.getvalue(), 'release archive exceeds size limit\n')
        self.assertEqual(output.getvalue(), b'')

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
