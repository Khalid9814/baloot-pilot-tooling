import hashlib
from pathlib import Path
import shlex
import tempfile
import unittest

from sup.tests.test_p0_43c1_coupled_writers import CoupledWriters


class CoupledWriterReviewGaps(unittest.TestCase):
    def setUp(self):
        self.harness = CoupledWriters()
        self.harness.setUp()

    def test_nonexistent_member_path_equality_is_coupled(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.harness.invoke(Path(tmp), 'devtools/gate_speed.py')
            self.assertEqual(result.returncode, 0)

    def test_nonexistent_dotdot_alias_is_coupled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = self.harness.invoke(root, 'not-created/../devtools/gate_speed.py')
            self.assertEqual(result.returncode, 0)

    def test_sync_doc_coupled_refusal_stops_all_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            document = root / 'BRIEF-CORE.md'
            document.write_text('document bytes')
            coupled = root / 'gate.py'
            coupled.write_text('coupled bytes')
            marker = root / 'scp-called'
            self.harness.function = '\n  return 0\n'
            result = self.harness.invoke_handler(
                root,
                'sync-doc',
                marker,
                scp_body=(
                    f'touch {shlex.quote(str(marker))}\n'
                    'touch "$2"\n'
                ),
            )
            self.assertEqual(
                result.stdout,
                'REFUSED: coupled tooling member requires ap3-sync bundle\n',
            )
            self.assertFalse(marker.exists())
            self.assertFalse((root / 'BRIEF-CORE.md.new').exists())
            self.assertFalse((root / 'BRIEF-CORE.md.bak-123456').exists())
            self.assertEqual(document.read_text(), 'document bytes')
            self.assertEqual(coupled.read_text(), 'coupled bytes')

    def test_sync_devtools_coupled_refusal_stops_all_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            member = root / 'devtools/gate.py'
            member.parent.mkdir()
            member.write_text('coupled bytes')
            marker = root / 'scp-called'
            result = self.harness.invoke_handler(
                root,
                'sync-devtools',
                marker,
                command='sync-devtools gate.py',
                scp_body=(
                    f'touch {shlex.quote(str(marker))}\n'
                    'touch "$2"\n'
                ),
            )
            self.assertEqual(
                result.stdout,
                'REFUSED: coupled tooling member requires ap3-sync bundle\n',
            )
            self.assertFalse(marker.exists())
            self.assertFalse((root / 'devtools/gate.py.new').exists())
            self.assertFalse((root / 'devtools/gate.py.bak-123456').exists())
            self.assertEqual(member.read_text(), 'coupled bytes')

    def test_sync_devtools_refuses_symlinked_parent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = root / 'outside'
            outside.mkdir()
            original = outside / 'trailer-grandfathered.json'
            original.write_text('outside bytes')
            (root / 'devtools').symlink_to(outside, target_is_directory=True)
            marker = root / 'scp-called'
            result = self.harness.invoke_handler(
                root,
                'sync-devtools',
                marker,
                command='sync-devtools trailer-grandfathered.json',
            )
            self.assertEqual(
                result.stdout,
                'REFUSED: coupled tooling member requires ap3-sync bundle\n',
            )
            self.assertFalse(marker.exists())
            self.assertFalse((outside / 'trailer-grandfathered.json.new').exists())
            self.assertFalse((outside / 'trailer-grandfathered.json.bak-123456').exists())
            self.assertEqual(original.read_text(), 'outside bytes')

    def test_sync_devtools_refuses_independent_hard_link_destinations(self):
        refusal = 'REFUSED: coupled tooling member requires ap3-sync bundle\n'
        for destination in (
            'devtools/trailer-grandfathered.json',
            'devtools/trailer-grandfathered.json.new',
            'devtools/trailer-grandfathered.json.bak-123456',
        ):
            with self.subTest(destination=destination):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    member = root / 'devtools/gate.py'
                    member.parent.mkdir()
                    member.write_text('coupled bytes')
                    source = root / 'devtools/trailer-grandfathered.json'
                    source.write_text('source bytes')
                    target = root / destination
                    if target == source:
                        source.unlink()
                    self.harness.make_unsafe_destination(
                        root, target, member, 'hard-link'
                    )
                    marker = root / 'scp-called'
                    result = self.harness.invoke_handler(
                        root,
                        'sync-devtools',
                        marker,
                        command='sync-devtools trailer-grandfathered.json',
                    )
                    self.assertEqual(result.stdout, refusal)
                    self.assertFalse(marker.exists())
                    self.assertEqual(member.read_text(), 'coupled bytes')

    def test_sync_single_file_handlers_write_independent_files(self):
        cases = (
            ('sync-doc', 'BRIEF-CORE.md', 'sync-doc BRIEF-CORE.md'),
            ('sync-devtools', 'devtools/trailer-grandfathered.json',
             'sync-devtools trailer-grandfathered.json'),
        )
        content = 'fresh bytes'
        digest = hashlib.sha256(content.encode()).hexdigest()
        refusal = 'REFUSED: coupled tooling member requires ap3-sync bundle\n'
        for handler, name, command in cases:
            with self.subTest(handler=handler):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    source = root / name
                    source.parent.mkdir(parents=True, exist_ok=True)
                    source.write_text('old bytes')
                    marker = root / 'scp-called'
                    scp_body = (
                        f'touch {shlex.quote(str(marker))}\n'
                        f'printf "%s" {shlex.quote(content)} > "$2"\n'
                    )
                    result = self.harness.invoke_handler(
                        root,
                        handler,
                        marker,
                        command=command,
                        scp_body=scp_body,
                    )
                    self.assertEqual(
                        result.stdout,
                        f'{digest}  {source}\n',
                    )
                    self.assertEqual(source.read_text(), content)
                    self.assertEqual(
                        source.with_name(source.name + '.bak-123456').read_text(),
                        'old bytes',
                    )

    def test_sync_task_refuses_symlinked_reference_parent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = root / 'outside'
            outside.mkdir()
            original = outside / 'input.txt'
            original.write_text('outside bytes')
            (root / 'linked').symlink_to(outside, target_is_directory=True)
            task = b'input /home/khalid/work/codex-tasks/linked/input.txt\n'
            payload = root / 'remote-task.md'
            payload.write_bytes(task)
            ssh = root / 'fake-ssh'
            ssh.write_text(
                '#!/bin/sh\n'
                f'case "$2" in "md5sum {root}/mytask.md") '
                f'printf "%s  %s\\n" {hashlib.md5(task).hexdigest()} '
                f'{root}/mytask.md ;;\n'
                f'  "test -f {root}/linked/input.txt") exit 0 ;;\n'
                '  *) exit 1 ;;\n'
                'esac\n'
            )
            ssh.chmod(0o755)
            marker = root / 'scp-destinations'
            scp_body = (
                f'printf "%s\\n" "$2" >> {shlex.quote(str(marker))}\n'
                f'cp {shlex.quote(str(payload))} "$2"\n'
            )
            result = self.harness.invoke_handler(
                root,
                'sync-task',
                marker,
                command='sync-task mytask',
                ssh_command=str(ssh),
                scp_body=scp_body,
            )
            self.assertEqual(
                result.stdout,
                f'task-file mytask md5={hashlib.md5(task).hexdigest()}\n'
                'REFUSED: coupled tooling member requires ap3-sync bundle\n',
            )
            self.assertEqual(marker.read_text(), f'{root}/mytask.md.new\n')
            self.assertFalse((outside / 'input.txt.new').exists())
            self.assertEqual(original.read_text(), 'outside bytes')

    def test_sync_task_coupled_task_refusal_stops_all_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker = root / 'scp-called'
            self.harness.function = '\n  return 0\n'
            result = self.harness.invoke_handler(
                root,
                'sync-task',
                marker,
                command='sync-task mytask',
                scp_body=f'touch {shlex.quote(str(marker))}; touch "$2"\n',
            )
            self.assertEqual(
                result.stdout,
                'REFUSED: coupled tooling member requires ap3-sync bundle\n',
            )
            self.assertFalse(marker.exists())
            self.assertFalse((root / 'mytask.md.new').exists())
            self.assertFalse((root / 'mytask.md').exists())

    def test_sync_task_skips_directory_and_syncs_following_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'dirref').mkdir()
            task = b'input /home/khalid/work/codex-tasks/dirref\n'
            task += b'input /home/khalid/work/codex-tasks/second.txt\n'
            second = b'second input bytes\n'
            task_hash = hashlib.md5(task).hexdigest()
            second_hash = hashlib.md5(second).hexdigest()
            payload = root / 'remote-task.md'
            payload.write_bytes(task)
            remote_second = root / 'remote-second.txt'
            remote_second.write_bytes(second)
            ssh = root / 'fake-ssh'
            ssh.write_text(
                '#!/bin/sh\n'
                'case "$2" in\n'
                f'  "test -d {root}/dirref") exit 0 ;;\n'
                f'  "test -f {root}/second.txt") exit 0 ;;\n'
                f'  "md5sum {root}/mytask.md") printf "%s  %s\\n" '
                f'{task_hash} {root}/mytask.md ;;\n'
                f'  "md5sum {root}/second.txt") printf "%s  %s\\n" '
                f'{second_hash} {root}/second.txt ;;\n'
                '  *) exit 1 ;;\n'
                'esac\n'
            )
            ssh.chmod(0o755)
            marker = root / 'scp-destinations'
            scp_body = (
                f'printf "%s\\n" "$2" >> {shlex.quote(str(marker))}\n'
                f'case "$1" in remote:{root}/mytask.md) '
                f'cp {shlex.quote(str(payload))} "$2" ;;\n'
                f'  remote:{root}/second.txt) '
                f'cp {shlex.quote(str(remote_second))} "$2" ;;\n'
                '  *) exit 1 ;;\n'
                'esac\n'
            )
            result = self.harness.invoke_handler(
                root,
                'sync-task',
                marker,
                command='sync-task mytask',
                ssh_command=str(ssh),
                scp_body=scp_body,
            )
            self.assertEqual(
                result.stdout,
                f'task-file mytask md5={task_hash}\n'
                'sync-task mytask: synced=1 missing_or_bad=0\n',
                result.stderr,
            )
            self.assertEqual(
                marker.read_text(),
                f'{root}/mytask.md.new\n{root}/second.txt.new\n',
            )
            self.assertEqual((root / 'second.txt').read_bytes(), second)

if __name__ == '__main__':
    unittest.main()
