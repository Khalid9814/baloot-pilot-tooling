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
from types import MappingProxyType, SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'sup'))

import sync_dispatch
import sync_result
from code_generation import SourcePayload
from release_bundle import pack_release

AUTHORITY_MEMBERS = (
    'baloot-autopilot3/sup/state_generation.py',
    'baloot-autopilot3/sup/state_generation_parts/__init__.py',
    'baloot-autopilot3/sup/state_generation_parts/custody.py',
    'baloot-autopilot3/sup/state_generation_parts/policy.py',
)


class PackReleaseTests(unittest.TestCase):
    def payload(self, contents=None, commit='a' * 40):
        contents = dict(contents or {})
        contents.update({name: contents.get(name, b'payload') for name in pack_release.REQUIRED})
        contents.update({name: contents.get(name, b'authority code') for name in AUTHORITY_MEMBERS})
        return SourcePayload(
            MappingProxyType(dict(contents)), commit,
            MappingProxyType({name: 0o644 for name in contents}),
            MappingProxyType({name: 'file' for name in contents}),
        )

    def test_pack_release_uses_one_capture(self):
        from lesson_index import FILES
        from lessons import recovery

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'baloot-autopilot3/rules').mkdir(parents=True)
            (root / 'codex-tasks').mkdir()
            contents = dict(self.payload().contents)
            for name in FILES:
                contents['baloot-autopilot3/rules/' + name] = b'{}'
            payload = self.payload(contents)
            with patch('lesson_index.archive_snapshot') as lesson_lock:
                lesson_lock.return_value.__enter__.return_value = 'lesson text'
                with patch('lesson_index.validate_generation'):
                    with patch.object(recovery, 'recover_pending'):
                        with patch('code_generation.capture_source_payload',
                                   return_value=payload) as capture:
                            with patch('code_generation.source_payload',
                                       side_effect=AssertionError('source payload')):
                                with patch('code_generation.source_generation',
                                           side_effect=AssertionError('source generation')):
                                    with patch.dict(os.environ,
                                                    {'AP3_LANDED_GENERATION': ''}):
                                        pack_release._capture(root)
                                    self.assertEqual(capture.call_count, 1)
                                    with patch.dict(os.environ,
                                                    {'AP3_LANDED_GENERATION': 'selected'}):
                                        pack_release._capture(root)
                                    self.assertEqual(capture.call_count, 2)
            self.assertEqual(lesson_lock.call_count, 1)

    def test_pack_release_refuses_stale_request(self):
        payload = self.payload()
        with patch.object(pack_release, '_capture', return_value=payload):
            with self.assertRaises(ValueError) as error:
                pack_release.build('/tmp', '1', 'b' * 64, 'c' * 64)
        self.assertEqual(str(error.exception),
                         'captured code generation mismatch: requested=' + 'c' * 64 +
                         ' captured=' + payload.identity())

    def test_pack_release_refuses_missing_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'baloot-autopilot3/rules').mkdir(parents=True)
            (root / 'codex-tasks').mkdir()
            from lessons import recovery
            for landed in (True, False):
                for failure in (FileNotFoundError('missing'), ValueError('bad capture')):
                    with self.subTest(landed=landed, failure=type(failure).__name__):
                        with patch.dict(os.environ, {
                            'AP3_LANDED_GENERATION': 'landed' if landed else '',
                        }):
                            with patch('code_generation.capture_source_payload', side_effect=failure):
                                with patch.object(recovery, 'recover_pending'):
                                    with patch('lesson_index.archive_snapshot') as lock:
                                        with self.assertRaises(ValueError) as error:
                                            pack_release._capture(root)
                        self.assertEqual(str(error.exception),
                                         'captured code payload unavailable')
                        if not landed:
                            kind, refusal, _ = lock.return_value.__exit__.call_args.args
                            self.assertEqual(
                                [(kind, str(refusal))],
                                [(ValueError, 'captured code payload unavailable')],
                            )

    def test_export_exact_uses_captured_payload_without_recapture(self):
        payload = self.payload()
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, '.claimlock.mutex').touch()
            with patch('code_generation.source_generation',
                       side_effect=AssertionError('source_generation')):
                with patch('code_generation.source_payload',
                           side_effect=AssertionError('source_payload')):
                    with patch('code_generation.capture_source_payload',
                               side_effect=AssertionError('capture_source_payload')):
                        with patch('state_generation.snapshot',
                                   return_value={'files': {}, 'authority': {}}):
                            with patch('state_generation.pr_revision', return_value='b' * 64):
                                with patch('state_generation.revision', return_value='d' * 64):
                                    result = sync_result.export_exact(
                                        directory, 1, 'b' * 64, payload.identity(),
                                        captured_payload=payload,
                                    )
        self.assertEqual(result['code_generation'], payload.identity())
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, '.claimlock.mutex').touch()
            with patch('code_generation.source_generation', return_value={'generation': payload.identity()}) as capture:
                with patch('state_generation.snapshot', return_value={'files': {}, 'authority': {}}):
                    with patch('state_generation.pr_revision', return_value='b' * 64):
                        with patch('state_generation.revision', return_value='d' * 64):
                            sync_result.export_exact(directory, 1, 'b' * 64, payload.identity())
        self.assertEqual(capture.call_count, 1)

    def test_export_exact_captured_identity_mismatch(self):
        payload = self.payload()
        with self.assertRaises(ValueError) as error:
            sync_result.export_exact('/tmp/state', 1, 'b' * 64, 'c' * 64, captured_payload=payload)
        self.assertEqual(str(error.exception),
                         'central code generation mismatch: requested=' + 'c' * 64 +
                         ' central=' + payload.identity())

    def test_release_capture_remains_stable_after_alias_moves(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / 'first'
            second = root / 'second'
            first.mkdir()
            second.mkdir()
            (first / 'marker').write_bytes(b'one')
            (second / 'marker').write_bytes(b'two')
            alias = root / 'baloot-autopilot3'
            alias.symlink_to(first)
            def capture(_):
                return self.payload({'baloot-autopilot3/a': (alias / 'marker').read_bytes()})

            with patch.dict(os.environ, {'AP3_LANDED_GENERATION': ''}):
                with patch('code_generation.capture_source_payload', side_effect=capture) as source:
                    retained = pack_release._capture(root)
                    alias.unlink()
                    alias.symlink_to(second)
                    archive = pack_release._inner_archive(retained)
            self.assertEqual(source.call_count, 1)
        with tarfile.open(fileobj=io.BytesIO(archive)) as bundle:
            self.assertEqual(bundle.extractfile('baloot-autopilot3/a').read(), b'one')

    def test_exact_release_refuses_change_during_capture(self):
        captured = self.payload({'baloot-autopilot3/a': b'first'})
        generation = self.payload({'baloot-autopilot3/a': b'second'}).identity()
        with patch.object(pack_release, '_capture', return_value=captured):
            with self.assertRaises(ValueError) as error:
                pack_release.build('/tmp', '1', 'b' * 64, generation)
        self.assertEqual(str(error.exception),
                         'captured code generation mismatch: requested=' + generation +
                         ' captured=' + captured.identity())

    def test_export_uses_captured_bytes_after_source_change(self):
        payload = self.payload({'baloot-autopilot3/a': b'captured'})
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, '.claimlock.mutex').touch()
            with patch('code_generation.source_generation', side_effect=AssertionError('latest source')):
                with patch('state_generation.snapshot', return_value={'files': {}, 'authority': {}}):
                    with patch('state_generation.pr_revision', return_value='b' * 64):
                        with patch('state_generation.revision', return_value='d' * 64):
                            result = sync_result.export_exact(
                                directory, 1, 'b' * 64, payload.identity(), captured_payload=payload
                            )
        self.assertEqual(result['code_generation'], payload.identity())
        self.assertEqual(payload.contents['baloot-autopilot3/a'], b'captured')

    def test_nonlanded_capture_uses_shared_lesson_lock(self):
        events = []
        payload = self.payload()

        class Lock:
            def __enter__(self):
                events.append('lesson-enter')

            def __exit__(self, *args):
                events.append('lesson-exit')

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'baloot-autopilot3/rules').mkdir(parents=True)
            (root / 'codex-tasks').mkdir()
            from lesson_index import FILES
            payload_contents = dict(payload.contents)
            payload_contents['baloot-autopilot3/rules/standing-lessons.md'] = b'lessons'
            for name in FILES:
                payload_contents['baloot-autopilot3/rules/' + name] = b'{}'
            payload_contents.update({name: b'x' for name in pack_release.REQUIRED})
            for name in FILES:
                payload_contents['baloot-autopilot3/rules/' + name] = b'{}'
            payload = self.payload(payload_contents)
            from lessons import recovery
            with patch('lesson_index.archive_snapshot', side_effect=lambda path: Lock()) as lock:
                with patch('lesson_index.validate_generation'):
                    with patch('code_generation.capture_source_payload', return_value=payload):
                        with patch.object(recovery, 'recover_pending', return_value=None) as recover:
                            with patch.object(sync_result, 'export_exact',
                                              side_effect=lambda *args, **kwargs:
                                              events.append('export') or {}):
                                pack_release.build(root, '1', 'b' * 64, payload.identity())
            self.assertEqual(lock.call_count, 1)
            self.assertEqual(recover.call_count, 1)
            self.assertEqual(events, ['lesson-enter', 'lesson-exit', 'export'])

    def test_pack_release_exact_argv(self):
        root = Path('/home/khalid/work')
        command = f'python3 {root}/baloot-autopilot3/sup/sync_dispatch.py pack-release {root} 4 {"a" * 64} {"b" * 64}'
        result = SimpleNamespace(returncode=0, stdout=b'archive', stderr=b'')
        with patch.object(sync_dispatch.subprocess, 'run', return_value=result) as run:
            output = io.BytesIO()
            with patch.object(sync_dispatch.sys, 'stdout', SimpleNamespace(buffer=output)):
                self.assertEqual(sync_dispatch.dispatch(command), 0)
                self.assertEqual(output.getvalue(), b'archive')
        argv = run.call_args.args[0]
        self.assertEqual(argv, [
            sys.executable,
            '-B',
            str(ROOT / 'sup/release_bundle/pack_release.py'),
            'pack-release',
            str(root),
            '4',
            'a' * 64,
            'b' * 64,
        ])
        self.assertIs(run.call_args.kwargs['shell'], False)
        self.assertIs(run.call_args.kwargs['check'], False)

    def test_dispatch_refuses_unadmitted_pack_release(self):
        with self.assertRaises(ValueError) as error:
            sync_dispatch.dispatch('python3 /tmp/sync_dispatch.py pack-release')
        self.assertEqual(str(error.exception),
                         "unreviewed sync operation: ['python3', '/tmp/sync_dispatch.py']")

    def test_pack_release_relays_stdout_only_on_success(self):
        owner = '/home/khalid/work/baloot-autopilot3/sup/sync_dispatch.py'
        command = f'python3 {owner} pack-release /home/khalid/work 4 {"a" * 64} {"b" * 64}'
        output = io.BytesIO()
        failure = SimpleNamespace(returncode=2, stdout=b'partial', stderr=b'bad request\n')
        with patch.object(sync_dispatch.subprocess, 'run', return_value=failure):
            with patch.object(sync_dispatch.sys, 'stdout', SimpleNamespace(buffer=output)):
                with self.assertRaises(ValueError) as error:
                    sync_dispatch.dispatch(command)
        self.assertEqual(str(error.exception), 'bad request')
        self.assertEqual(output.getvalue(), b'')

    def test_dispatch_uses_fallback_refusal_message(self):
        owner = '/home/khalid/work/baloot-autopilot3/sup/sync_dispatch.py'
        command = f'python3 {owner} pack-release /home/khalid/work 4 {"a" * 64} {"b" * 64}'
        failure = SimpleNamespace(returncode=7, stdout=b'', stderr=b'')
        with patch.object(sync_dispatch.subprocess, 'run', return_value=failure):
            with self.assertRaises(ValueError) as error:
                sync_dispatch.dispatch(command)
        self.assertEqual(str(error.exception), 'pack-release failed with status 7')

    def test_pack_release_size_refusal_writes_no_stdout(self):
        payload = self.payload()
        for limit_name in ('MAX_RELEASE_MEMBER_BYTES', 'MAX_RELEASE_BYTES'):
            with self.subTest(limit=limit_name):
                output = io.BytesIO()
                errors = io.StringIO()
                with ExitStack() as stack:
                    stack.enter_context(patch.object(pack_release, '_capture', return_value=payload))
                    stack.enter_context(patch.object(pack_release, '_inner_archive', return_value=b'code'))
                    stack.enter_context(patch.object(sync_result, 'export_exact', return_value={}))
                    stack.enter_context(patch.object(pack_release, limit_name, 1))
                    stack.enter_context(patch.object(pack_release.sys, 'stdout',
                                                     SimpleNamespace(buffer=output)))
                    stack.enter_context(patch.object(pack_release.sys, 'stderr', errors))
                    result = pack_release.main([
                        'pack-release', '/tmp', '1', 'b' * 64, payload.identity(),
                    ])
                self.assertEqual(result, 1)
                self.assertEqual(errors.getvalue(), 'release archive exceeds size limit\n')
                self.assertEqual(output.getvalue(), b'')

    def test_dispatch_refuses_malformed_pack_release_argv(self):
        owner = '/home/khalid/work/baloot-autopilot3/sup/sync_dispatch.py'
        rows = [
            ['/tmp', '1', 'a' * 64, 'b' * 64],
            ['/home/khalid/work', '0', 'a' * 64, 'b' * 64],
            ['/home/khalid/work', '1', 'A' * 64, 'b' * 64],
            ['/home/khalid/work', '1', 'a' * 64, 'B' * 64],
            ['/home/khalid/work', '1', 'a' * 64],
            ['/home/khalid/work', '1', 'a' * 64, 'b' * 64, 'extra'],
        ]
        for row in rows:
            with self.subTest(row=row):
                command = ' '.join(['python3', owner, 'pack-release', *row])
                with self.assertRaises(ValueError) as error:
                    sync_dispatch.dispatch(command)
                self.assertEqual(str(error.exception), 'unreviewed remote sync payload operation')

    def test_pack_release_parser_refuses_malformed_argv(self):
        for argv in ([], ['-h'], ['pack-release'], ['pack-release', 'r', '0', 'x', 'y'],
                     ['pack-release', 'r', '1', 'a' * 64, 'b' * 64, 'extra']):
            with self.subTest(argv=argv):
                with self.assertRaises(ValueError) as error:
                    pack_release.parser().parse_args(argv)
                self.assertEqual(str(error.exception), 'invalid pack-release arguments')

    def test_release_archive_has_two_bounded_regular_members(self):
        contents = {'baloot-autopilot3/a': b'code'}
        payload = self.payload(contents)
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(pack_release, '_capture', return_value=payload):
                authority = {'code_generation': payload.identity()}
                with patch.object(sync_result, 'export_exact', return_value=authority):
                    outer = pack_release.build(
                        directory, '1', 'b' * 64, payload.identity()
                    )
        self.assertLessEqual(len(outer), pack_release.MAX_RELEASE_BYTES)
        with tarfile.open(fileobj=io.BytesIO(outer)) as archive:
            members = archive.getmembers()
            self.assertEqual([member.name for member in members],
                             ['code.tar', 'authority.json'])
            self.assertTrue(all(member.isfile() for member in members))
            self.assertTrue(all(member.size <= pack_release.MAX_RELEASE_MEMBER_BYTES
                                for member in members))
            authority_result = json.loads(archive.extractfile('authority.json').read())
            self.assertEqual(authority_result, authority)
            self.assertEqual(authority_result['code_generation'], payload.identity())
            code = archive.extractfile('code.tar').read()
        with tarfile.open(fileobj=io.BytesIO(code)) as archive:
            self.assertEqual(archive.getnames(), ['manifest.json', *sorted(payload.contents)])
            manifest = json.loads(archive.extractfile('manifest.json').read())
        self.assertEqual(manifest['baloot-autopilot3/a']['source_commit'], payload.commit)

    def test_release_archive_size_limits(self):
        payload = self.payload()
        code = b'xxxx'
        authority = ''
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(pack_release, '_capture', return_value=payload):
                with patch.object(pack_release, '_inner_archive', return_value=code):
                    with patch.object(sync_result, 'export_exact', return_value=authority):
                        with patch.object(pack_release, 'MAX_RELEASE_MEMBER_BYTES', 4):
                            with patch.object(pack_release, 'MAX_RELEASE_BYTES', 20000):
                                accepted = pack_release.build(
                                    directory, '1', 'b' * 64, payload.identity()
                                )
                                self.assertTrue(accepted)
                                with patch.object(pack_release, '_inner_archive',
                                                  return_value=b'xxxxx'):
                                    with self.assertRaises(ValueError) as error:
                                        pack_release.build(
                                            directory, '1', 'b' * 64, payload.identity()
                                        )
                                    self.assertEqual(str(error.exception),
                                                     'release archive exceeds size limit')
                                with patch.object(sync_result, 'export_exact',
                                                  return_value={'oversized': '12345'}):
                                    with self.assertRaises(ValueError) as error:
                                        pack_release.build(
                                            directory, '1', 'b' * 64, payload.identity()
                                        )
                                    self.assertEqual(str(error.exception),
                                                     'release archive exceeds size limit')
                        with patch.object(pack_release, 'MAX_RELEASE_MEMBER_BYTES', 1000):
                            with patch.object(pack_release, 'MAX_RELEASE_BYTES', len(accepted)):
                                self.assertEqual(len(pack_release.build(
                                    directory, '1', 'b' * 64, payload.identity()
                                )), len(accepted))
                            with patch.object(pack_release, 'MAX_RELEASE_BYTES', len(accepted) - 1):
                                with self.assertRaises(ValueError) as error:
                                    pack_release.build(directory, '1', 'b' * 64,
                                                       payload.identity())
                                self.assertEqual(str(error.exception),
                                                 'release archive exceeds size limit')
        self.assertEqual(pack_release.MAX_RELEASE_BYTES, 512 * 1024 * 1024)
        self.assertEqual(pack_release.MAX_RELEASE_MEMBER_BYTES, 256 * 1024 * 1024)

    def test_inventory_parity_and_capture_deltas(self):
        from code_generation import capture_source_payload

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pilot = root / 'baloot-autopilot3'
            tasks = root / 'codex-tasks'
            (pilot / 'rules').mkdir(parents=True)
            (tasks / 'devtools').mkdir(parents=True)
            (pilot / 'prep.sh').write_bytes(b'#!/bin/sh\n')
            (tasks / 'devtools/gate.py').write_bytes(b'gate')
            (tasks / 'devtools/gate_dart_refs.dart').write_bytes(b'dart')
            (tasks / 'heavy.sh').write_bytes(b'heavy')
            for filename in ('standing-lessons.md', 'standing-lessons.index.json',
                             'lessons-core.json', 'lessons-routing.json'):
                (pilot / 'rules' / filename).write_bytes(b'{}')
            (pilot / 'baloot-state').mkdir()
            (pilot / 'baloot-state/private').write_bytes(b'secret')
            (pilot / '.agents').mkdir()
            (pilot / '.agents/private').write_bytes(b'hidden')
            (pilot / 'target').write_bytes(b'symlink-target')
            (pilot / 'link').symlink_to('target')
            (pilot / 'mode').write_bytes(b'mode')
            (pilot / 'mode').chmod(0o640)
            commit = 'a' * 40
            payload = capture_source_payload(root, commit=commit)
            archive = pack_release._inner_archive(payload)
            (pilot / 'mode').unlink()
            updated = capture_source_payload(root, commit=commit)
        with tarfile.open(fileobj=io.BytesIO(archive)) as bundle:
            names = bundle.getnames()
            self.assertEqual(set(names), set(payload.contents) | {'manifest.json'})
            self.assertEqual(bundle.extractfile('baloot-autopilot3/link').read(), b'target')
            manifest = json.loads(bundle.extractfile('manifest.json').read())
        self.assertEqual(manifest['baloot-autopilot3/mode']['mode'], 0o640)
        self.assertEqual(manifest['baloot-autopilot3/link']['type'], 'symlink')
        self.assertNotIn('baloot-autopilot3/baloot-state/private', manifest)
        self.assertNotIn('baloot-autopilot3/.agents/private', manifest)
        self.assertIn('baloot-autopilot3/mode', payload.contents)
        self.assertNotIn('baloot-autopilot3/mode', updated.contents)
        self.assertFalse((tasks / 'conductor').exists())
        self.assertFalse((tasks / 'localci').exists())

    def test_release_capture_requires_lesson_validation_and_complete_members(self):
        payload = self.payload()
        incomplete = dict(payload.contents)
        del incomplete['codex-tasks/devtools/gate.py']
        for filename in ('standing-lessons.index.json', 'lessons-core.json',
                         'lessons-routing.json'):
            incomplete['baloot-autopilot3/rules/' + filename] = b'{}'
        incomplete['baloot-autopilot3/rules/standing-lessons.md'] = b'lesson text'
        payload = SourcePayload(
            MappingProxyType(incomplete), 'a' * 40,
            MappingProxyType({name: 0o644 for name in incomplete}),
            MappingProxyType({name: 'file' for name in incomplete}),
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'baloot-autopilot3/rules').mkdir(parents=True)
            (root / 'codex-tasks').mkdir()
            from lessons import recovery
            with patch.object(recovery, 'recover_pending'):
                with patch('lesson_index.archive_snapshot') as lock:
                    lock.return_value.__enter__.return_value = 'lesson text'
                    with patch('lesson_index.validate_generation') as validate:
                        with patch('code_generation.capture_source_payload', return_value=payload):
                            with self.assertRaises(ValueError) as error:
                                pack_release._capture(root)
        self.assertEqual(str(error.exception),
                         'incomplete manifest: missing required runtime member')
        self.assertEqual(validate.call_count, 1)

    def test_library_admission_comments_are_bounded_and_valid(self):
        release = 'sup/release_bundle/pack_release.py'
        dispatch = 'sup/sync_dispatch.py'
        date = 'checked 2026-11-28'
        expected = {
            need: (provider, api, receipt, files) for need, provider, api, receipt, files in (
                ('release archive framing', 'tarfile', 'tarfile.open, TarInfo',
                 'Python 3.12 tarfile documentation ' + date, release),
                ('archive member buffer', 'io', 'io.BytesIO',
                 'Python 3.12 io documentation ' + date, release),
                ('exact CLI grammar', 'argparse',
                 'ArgumentParser, overridden error(), add_subparsers(required=True), '
                 'add_argument, parse_args', 'Python 3.12 argparse documentation ' + date, release),
                ('authority JSON serialization', 'json', 'json.dumps',
                 'Python 3.12 json documentation ' + date, release),
                ('source capture', 'repo:sup/code_generation.py#capture_source_payload',
                 'capture_source_payload', 'main cde1e50d, sup/code_generation.py:267-335, ' + date,
                 release),
                ('captured identity and wire entries', 'repo:sup/code_generation.py#SourcePayload',
                 'identity, wire_entries', 'main cde1e50d, sup/code_generation.py:251-264, ' + date,
                 release + ', sup/sync_result.py'),
                ('lesson snapshot lock', 'repo:sup/lesson_index.py#archive_snapshot',
                 'archive_snapshot', 'main cde1e50d, sup/lesson_index.py:338-353, ' + date, release),
                ('exact token validation', 're', 're.fullmatch',
                 'Python 3.12 re documentation ' + date, release + ', ' + dispatch),
                ('release path handling', 'pathlib', 'pathlib.Path',
                 'Python 3.12 pathlib documentation ' + date, release),
                ('binary archive output and import path', 'sys', 'sys.stdout.buffer, sys.path',
                 'Python 3.12 sys documentation ' + date, release),
                ('remote command tokenization', 'shlex', 'shlex.split',
                 'Python 3.12 shlex documentation ' + date, dispatch),
                ('subprocess admission', 'subprocess', 'subprocess.run(argv, shell=False, check=False)',
                 'Python 3.12 subprocess documentation ' + date, dispatch),
                ('exact command dispatch precedent', 'repo:sup/sync_dispatch.py#dispatch',
                 'exact-list match and subprocess.run',
                 'main cde1e50d, sup/sync_dispatch.py:263-280, ' + date, dispatch),
                ('PR revision lock and authority export', 'repo:sup/sync_result.py#export_exact',
                 'export_exact(..., captured_payload=...)',
                 'main cde1e50d, sup/sync_result.py:417-435, ' + date, 'sup/sync_result.py'),
            )
        }
        paths = (Path(pack_release.__file__), Path(sync_dispatch.__file__),
                 Path(sync_result.__file__))
        rows = {}
        def record(active):
            fields = [field.strip() for field in ' '.join(active).split('|')]
            rows.setdefault(fields[0], []).append(tuple(fields[1:]))

        for path in paths:
            source_lines = path.read_text().splitlines()
            active = None
            for line in source_lines:
                stripped = line.strip()
                if stripped.startswith('# LIBRARY_ADMISSION: '):
                    self.assertLessEqual(len(line), 120)
                    if active:
                        record(active)
                    active = [stripped.split('LIBRARY_ADMISSION: ', 1)[1]]
                elif active and stripped.startswith('# '):
                    self.assertLessEqual(len(line), 120)
                    active.append(stripped[2:])
                elif active:
                    record(active)
                    active = None
            if active:
                record(active)
        legacy = {
            'ingress process', 'shape', 'duplicate keys', 'token grammar',
            'argv grammar',
        }
        self.assertEqual(set(rows) - legacy, set(expected))
        for need, values in expected.items():
            with self.subTest(need=need):
                self.assertIn(tuple(values), rows.get(need, []))

    def test_export_default_path_recaptures(self):
        payload = self.payload()
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, '.claimlock.mutex').touch()
            with patch('code_generation.source_generation', return_value={
                    'generation': payload.identity()}) as capture:
                with patch('state_generation.snapshot',
                           return_value={'files': {}, 'authority': {}}):
                    with patch('state_generation.pr_revision', return_value='b' * 64):
                        with patch('state_generation.revision', return_value='d' * 64):
                            sync_result.export_exact(directory, 1, 'b' * 64,
                                                     payload.identity())
        self.assertEqual(capture.call_count, 1)

    def test_landed_selector_uses_capture_helper(self):
        payload = self.payload()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / 'generation'
            target.mkdir()
            (root / 'baloot-autopilot3').symlink_to(target)
            with patch.dict(os.environ, {'AP3_LANDED_GENERATION': ''}):
                with patch('code_generation.capture_source_payload', return_value=payload) as capture:
                    self.assertIs(pack_release._capture(root), payload)
        self.assertEqual(capture.call_count, 1)


if __name__ == '__main__':
    unittest.main()
