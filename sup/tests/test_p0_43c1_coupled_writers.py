"""Resolved-identity checks for the cmdlink single-file writers."""
import hashlib
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest

from sup.cmdlink.source import read_cmdlink
from sup.landing_parts.assembly import TOOLING_CLOSURE

ROOT = Path(__file__).resolve().parents[2]
WORKER = ROOT / 'sup/cmdlink-worker.sh'


class CoupledWriters(unittest.TestCase):
    def setUp(self):
        self.worker = WORKER.read_text()
        self.assertIn('AP3_COUPLED_TOOLING=(', self.worker)
        self.array = self.worker.split('AP3_COUPLED_TOOLING=(', 1)[1].split(')', 1)[0].split()
        self.function = self.worker.split('ap3_coupled_tooling() {', 1)[1].split('\n}', 1)[0]

    def invoke(self, root, *names):
        members = ' '.join(self.array)
        script = 'd="$1"; shift; AP3_COUPLED_TOOLING=(' + members + ')\n'
        script += 'ap3_coupled_tooling() {' + self.function + '\n}\nap3_coupled_tooling "$@"'
        return subprocess.run(
            ['bash', '-c', script, 'worker', str(root), *names],
            capture_output=True, text=True, timeout=10,
        )

    def invoke_handler(
        self, root, handler, marker, command=None, ssh_command='true', scp_body=None,
        coupling_log=None,
    ):
        start = self.worker.index('run_handler() {')
        end = self.worker.index('\n}\n\nself_update()', start) + 2
        handler_source = self.worker[start:end]
        safety_start = self.worker.index('ap3_safe_sync_destinations() {')
        safety_end = self.worker.index('\n}\n', safety_start) + 2
        safety_source = self.worker[safety_start:safety_end]
        fake_scp = marker.parent / 'fake-scp'
        if scp_body is None:
            scp_body = f'touch {shlex.quote(str(marker))}\n'
        fake_scp.write_text('#!/bin/sh\n' + scp_body)
        fake_scp.chmod(0o755)
        bin_dir = marker.parent / 'bin'
        bin_dir.mkdir()
        date = bin_dir / 'date'
        date.write_text('#!/bin/sh\nprintf "123456\\n"\n')
        date.chmod(0o755)
        script = (
            f'd="$1"; shift; R=remote; SCP={shlex.quote(str(fake_scp))}; '
            f'SSH={shlex.quote(ssh_command)}\n'
        )
        script += 'AP3_COUPLED_TOOLING=(' + ' '.join(self.array) + ')\n'
        script += 'valid_task() { [[ "$1" =~ ^[a-z0-9][a-z0-9.-]{0,120}$ ]]; }\n'
        coupling_function = self.function
        if coupling_log is not None:
            coupling_function = (
                f'\nprintf "%s\\n" "$*" >> {shlex.quote(str(coupling_log))}\n'
                + coupling_function
            )
        script += 'ap3_coupled_tooling() {' + coupling_function + '\n}\n'
        script += safety_source + '\n'
        script += handler_source + '\nrun_handler "$1"'
        env = os.environ.copy()
        env['PATH'] = str(bin_dir) + ':' + env['PATH']
        if command is None:
            command = (
                'sync-doc BRIEF-CORE.md'
                if handler == 'sync-doc'
                else 'sync-devtools trailer-grandfathered.json'
            )
        return subprocess.run(
            ['bash', '-c', script, 'worker', str(root), command],
            capture_output=True, text=True, timeout=10, env=env,
        )

    def make_backup_alias(self, root, handler, form):
        member = root / 'devtools/gate.py'
        member.parent.mkdir(parents=True, exist_ok=True)
        member.write_text('coupled gate')
        if handler == 'sync-doc':
            source = root / 'BRIEF-CORE.md'
            backup = root / 'BRIEF-CORE.md.bak-123456'
        else:
            source = root / 'devtools/trailer-grandfathered.json'
            backup = root / 'devtools/trailer-grandfathered.json.bak-123456'
        dangling_target = root / 'devtools/gate_speed.py'
        source.write_text('source document')
        if form == 'file':
            os.link(member, backup)
        elif form in ('directory', 'symlink-directory'):
            directory = backup
            if form == 'symlink-directory':
                directory = root / 'backup-target'
            directory.mkdir()
            os.link(member, directory / source.name)
            if form == 'symlink-directory':
                backup.symlink_to(directory, target_is_directory=True)
        elif form == 'symlink-file':
            backup.symlink_to(member)
        elif form == 'dangling-symlink':
            backup.symlink_to(dangling_target)
        return member

    def make_unsafe_destination(self, root, target, member, form):
        target.parent.mkdir(parents=True, exist_ok=True)
        if form == 'directory':
            target.mkdir()
            os.link(member, target / target.name.removesuffix('.new'))
        elif form == 'symlink':
            target.symlink_to(member)
        elif form == 'dangling-symlink':
            target.symlink_to(root / 'missing-target')
        elif form == 'hard-link':
            independent = root / 'independent-source'
            independent.write_text('independent source')
            os.link(independent, target)
        elif form == 'fifo':
            os.mkfifo(target)

    def test_real_handlers_refuse_each_backup_destination_form(self):
        forms = ('file', 'directory', 'symlink-directory', 'symlink-file', 'dangling-symlink')
        refusal = 'REFUSED: coupled tooling member requires ap3-sync bundle'
        for handler in ('sync-doc', 'sync-devtools'):
            for form in forms:
                with self.subTest(handler=handler, destination=form):
                    with tempfile.TemporaryDirectory() as tmp:
                        root = Path(tmp)
                        marker = root / 'scp-called'
                        member = self.make_backup_alias(root, handler, form)
                        result = self.invoke_handler(root, handler, marker)
                        self.assertEqual(result.stdout, refusal + '\n')
                        self.assertFalse(marker.exists())
                        self.assertEqual(member.read_text(), 'coupled gate')

    def test_real_handlers_refuse_staging_directories_before_identity_checks(self):
        refusal = 'REFUSED: coupled tooling member requires ap3-sync bundle\n'
        cases = (
            ('sync-doc', 'BRIEF-CORE.md', 'BRIEF-CORE.md.new'),
            ('sync-devtools', 'devtools/trailer-grandfathered.json',
             'devtools/trailer-grandfathered.json.new'),
        )
        for handler, source_name, staging_name in cases:
            with self.subTest(handler=handler):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    marker = root / 'scp-called'
                    member = root / 'devtools/gate.py'
                    member.parent.mkdir()
                    member.write_text('coupled gate')
                    (root / source_name).parent.mkdir(parents=True, exist_ok=True)
                    (root / source_name).write_text('source file')
                    staging = root / staging_name
                    staging.mkdir()
                    os.link(member, staging / Path(source_name).name)
                    result = self.invoke_handler(root, handler, marker)
                    self.assertEqual(result.stdout, refusal)
                    self.assertFalse(marker.exists())
                    self.assertEqual(member.read_text(), 'coupled gate')

    def test_real_handlers_refuse_unsafe_staging_backup_and_final_destinations(self):
        refusal = 'REFUSED: coupled tooling member requires ap3-sync bundle\n'
        forms = ('directory', 'symlink', 'dangling-symlink', 'hard-link', 'fifo')
        cases = (
            ('sync-doc', 'BRIEF-CORE.md', 'BRIEF-CORE.md.new', 'BRIEF-CORE.md.bak-123456'),
            ('sync-devtools', 'devtools/trailer-grandfathered.json',
             'devtools/trailer-grandfathered.json.new',
             'devtools/trailer-grandfathered.json.bak-123456'),
        )
        for handler, source_name, staging_name, backup_name in cases:
            for destination_name in (source_name, staging_name, backup_name):
                for form in forms:
                    with self.subTest(handler=handler, destination=destination_name, form=form):
                        with tempfile.TemporaryDirectory() as tmp:
                            root = Path(tmp)
                            member = root / 'devtools/gate.py'
                            member.parent.mkdir()
                            member.write_text('coupled gate')
                            source = root / source_name
                            source.parent.mkdir(parents=True, exist_ok=True)
                            source.write_text('source document')
                            if destination_name == source_name:
                                source.unlink()
                            self.make_unsafe_destination(
                                root, root / destination_name, member, form
                            )
                            marker = root / 'scp-called'
                            result = self.invoke_handler(root, handler, marker)
                            self.assertEqual(result.stdout, refusal)
                            self.assertFalse(marker.exists())
                            self.assertEqual(member.read_text(), 'coupled gate')

    def test_sync_task_refuses_task_staging_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            member = root / 'devtools/gate.py'
            member.parent.mkdir()
            member.write_text('coupled gate')
            staging = root / 'mytask.md.new'
            staging.mkdir()
            os.link(member, staging / 'mytask.md')
            marker = root / 'scp-called'
            result = self.invoke_handler(
                root, 'sync-task', marker, command='sync-task mytask'
            )
            self.assertEqual(
                result.stdout,
                'REFUSED: coupled tooling member requires ap3-sync bundle\n',
            )
            self.assertFalse(marker.exists())
            self.assertEqual(member.read_text(), 'coupled gate')

    def test_sync_task_refuses_refs_staging_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            member = root / 'devtools/gate.py'
            member.parent.mkdir()
            member.write_text('coupled gate')
            (root / 'mytask.md').write_text(
                'input /home/khalid/work/codex-tasks/input.txt\n'
            )
            staging = root / 'input.txt.new'
            staging.mkdir()
            os.link(member, staging / 'input.txt')
            payload = root / 'remote-task.md'
            payload.write_text((root / 'mytask.md').read_text())
            ssh = root / 'fake-ssh'
            ssh.write_text(
                '#!/bin/sh\n'
                'case "$2" in\n'
                '  md5sum*) '
                f'printf "%s  %s\\n" "$(md5sum {shlex.quote(str(payload))} '
                '| cut -d\' \' -f1)" "$3" ;;\n'
                '  *) exit 1 ;;\n'
                'esac\n'
            )
            ssh.chmod(0o755)
            marker = root / 'scp-called'
            scp_body = (
                f'printf "%s\\n" "$2" >> {shlex.quote(str(marker))}\n'
                f'cp {shlex.quote(str(payload))} "$2"\n'
            )
            result = self.invoke_handler(
                root,
                'sync-task',
                marker,
                command='sync-task mytask',
                ssh_command=str(ssh),
                scp_body=scp_body,
            )
            self.assertEqual(
                result.stdout,
                'task-file mytask md5='
                + hashlib.md5(payload.read_bytes()).hexdigest()
                + '\nREFUSED: coupled tooling member requires ap3-sync bundle\n',
            )
            self.assertEqual(marker.read_text(), str(root / 'mytask.md.new') + '\n')
            self.assertEqual(member.read_text(), 'coupled gate')

    def test_sync_task_refuses_unsafe_task_destinations(self):
        refusal = 'REFUSED: coupled tooling member requires ap3-sync bundle\n'
        for destination_name in ('mytask.md', 'mytask.md.new'):
            for form in ('directory', 'symlink', 'dangling-symlink', 'hard-link', 'fifo'):
                with self.subTest(destination=destination_name, form=form):
                    with tempfile.TemporaryDirectory() as tmp:
                        root = Path(tmp)
                        member = root / 'devtools/gate.py'
                        member.parent.mkdir()
                        member.write_text('coupled gate')
                        self.make_unsafe_destination(
                            root, root / destination_name, member, form
                        )
                        marker = root / 'scp-called'
                        result = self.invoke_handler(
                            root, 'sync-task', marker, command='sync-task mytask'
                        )
                        self.assertEqual(
                            result.stdout, refusal
                        )
                        self.assertFalse(marker.exists())
                        self.assertEqual(member.read_text(), 'coupled gate')

    def test_sync_task_refuses_unsafe_refs_destinations(self):
        refusal = 'REFUSED: coupled tooling member requires ap3-sync bundle\n'
        for destination_name in ('input.txt', 'input.txt.new'):
            for form in ('directory', 'symlink', 'dangling-symlink', 'hard-link', 'fifo'):
                with self.subTest(destination=destination_name, form=form):
                    with tempfile.TemporaryDirectory() as tmp:
                        root = Path(tmp)
                        member = root / 'devtools/gate.py'
                        member.parent.mkdir()
                        member.write_text('coupled gate')
                        self.make_unsafe_destination(
                            root, root / destination_name, member, form
                        )
                        (root / 'mytask.md').write_text(
                            'input /home/khalid/work/codex-tasks/input.txt\n'
                        )
                        payload = root / 'remote-task.md'
                        payload.write_text((root / 'mytask.md').read_text())
                        ssh = root / 'fake-ssh'
                        ssh.write_text(
                            '#!/bin/sh\n'
                            'case "$2" in\n'
                            '  md5sum*) '
                            f'printf "%s  %s\\n" "$(md5sum {shlex.quote(str(payload))} '
                            '| cut -d\' \' -f1)" "$3" ;;\n'
                            '  *) exit 1 ;;\n'
                            'esac\n'
                        )
                        ssh.chmod(0o755)
                        marker = root / 'scp-called'
                        scp_body = (
                            f'printf "%s\\n" "$2" >> {shlex.quote(str(marker))}\n'
                            f'cp {shlex.quote(str(payload))} "$2"\n'
                        )
                        result = self.invoke_handler(
                            root,
                            'sync-task',
                            marker,
                            command='sync-task mytask',
                            ssh_command=str(ssh),
                            scp_body=scp_body,
                        )
                        self.assertEqual(
                            result.stdout,
                            'task-file mytask md5='
                            + hashlib.md5(payload.read_bytes()).hexdigest()
                            + '\n'
                            + refusal,
                        )
                        self.assertEqual(
                            marker.read_text(), str(root / 'mytask.md.new') + '\n'
                        )
                        self.assertEqual(member.read_text(), 'coupled gate')

    def test_sync_task_passes_the_staging_path_to_the_coupling_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            member = root / 'devtools/gate.py'
            member.parent.mkdir()
            member.write_text('coupled gate')
            payload = root / 'remote-task.md'
            payload.write_text('input /home/khalid/work/codex-tasks/input.txt\n')
            ssh = root / 'fake-ssh'
            ssh.write_text(
                '#!/bin/sh\n'
                'case "$2" in\n'
                '  md5sum*) '
                f'printf "%s  %s\\n" "$(md5sum {shlex.quote(str(payload))} '
                '| cut -d\' \' -f1)" "$3" ;;\n'
                '  *) exit 1 ;;\n'
                'esac\n'
            )
            ssh.chmod(0o755)
            marker = root / 'scp-called'
            scp_body = (
                f'printf "%s\\n" "$2" >> {shlex.quote(str(marker))}\n'
                f'cp {shlex.quote(str(payload))} "$2"\n'
            )
            coupling_log = root / 'coupling-calls'
            result = self.invoke_handler(
                root,
                'sync-task',
                marker,
                command='sync-task mytask',
                ssh_command=str(ssh),
                scp_body=scp_body,
                coupling_log=coupling_log,
            )
            self.assertEqual(
                result.stdout,
                'task-file mytask md5='
                + hashlib.md5(payload.read_bytes()).hexdigest()
                + '\nMISSING input.txt\n'
                + 'sync-task mytask: synced=0 missing_or_bad=1\n',
                result.stderr,
            )
            self.assertEqual(coupling_log.read_text(), 'mytask.md mytask.md.new\ninput.txt input.txt.new\n')

    def test_sync_task_continues_after_coupled_reference_refusal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            member = root / 'devtools/gate.py'
            member.parent.mkdir()
            member.write_text('coupled gate')
            payload = root / 'remote-task.md'
            payload.write_text(
                'input /home/khalid/work/codex-tasks/devtools/gate.py\n'
            )
            ssh = root / 'fake-ssh'
            ssh.write_text(
                '#!/bin/sh\n'
                'case "$2" in\n'
                '  md5sum*) '
                f'printf "%s  %s\\n" "$(md5sum {shlex.quote(str(payload))} '
                '| cut -d\' \' -f1)" "$3" ;;\n'
                '  *) exit 1 ;;\n'
                'esac\n'
            )
            ssh.chmod(0o755)
            marker = root / 'scp-called'
            scp_body = (
                f'printf "%s\\n" "$2" >> {shlex.quote(str(marker))}\n'
                f'cp {shlex.quote(str(payload))} "$2"\n'
            )
            result = self.invoke_handler(
                root,
                'sync-task',
                marker,
                command='sync-task mytask',
                ssh_command=str(ssh),
                scp_body=scp_body,
            )
            self.assertEqual(
                result.stdout,
                'task-file mytask md5='
                + hashlib.md5(payload.read_bytes()).hexdigest()
                + '\nCOUPLED devtools/gate.py (delivered by ap3-sync)\n'
                + 'sync-task mytask: synced=0 missing_or_bad=0\n',
            )
            self.assertEqual(member.read_text(), 'coupled gate')

    def test_array_equals_the_tooling_closure(self):
        self.assertEqual(len(self.array), 30)
        expected = [name.removeprefix('codex-tasks/') for name in TOOLING_CLOSURE]
        self.assertEqual(self.array, expected)

    def test_every_closure_member_is_coupled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in self.array:
                member = root / name
                member.parent.mkdir(parents=True, exist_ok=True)
                member.write_text('member')
                result = self.invoke(root, name)
                self.assertEqual(result.returncode, 0, name)

    def test_equivalent_spellings_and_links_are_coupled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            member = root / 'devtools/gate.py'
            member.parent.mkdir()
            member.write_text('member')
            alias = root / 'alias.py'
            alias.symlink_to(member)
            hard = root / 'hard.py'
            os.link(member, hard)
            for name in ('devtools/gate.py', './devtools/gate.py', 'devtools//gate.py',
                         'alias.py', 'hard.py'):
                with self.subTest(name=name):
                    self.assertEqual(self.invoke(root, name).returncode, 0)

    def test_independent_paths_are_not_coupled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'notes').mkdir()
            (root / 'notes/input.txt').write_text('independent')
            result = self.invoke(root, 'notes/input.txt')
            self.assertEqual(result.returncode, 1)

    def test_staging_alias_and_resolver_failure_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            member = root / 'devtools/gate.py'
            member.parent.mkdir()
            member.write_text('member')
            staging = root / 'notes/input.txt.new'
            staging.parent.mkdir()
            os.link(member, staging)
            self.assertEqual(self.invoke(root, 'notes/input.txt', 'notes/input.txt.new').returncode, 0)
            (root / 'blocked').write_text('file')
            self.assertEqual(self.invoke(root, 'blocked/child').returncode, 0)

    def test_writer_checks_precede_mutating_commands(self):
        for handler, marker, following in (
            ('sync-task)', 'ap3_coupled_tooling "$2.md" "$2.md.new"', 'tf="$d/$2.md"'),
            ('sync-doc)', 'ap3_coupled_tooling "$2" "$2.new" "$bk"', 'cp "$d/$2"'),
            ('sync-devtools)', 'ap3_coupled_tooling "devtools/$2"', 'cp "$d/devtools/$2"'),
        ):
            with self.subTest(handler=handler):
                start = self.worker.index('    ' + handler)
                section = self.worker[start:]
                self.assertLess(section.index(marker), section.index(following))

    def test_sync_task_preserves_deliverable_skip_order(self):
        section = self.worker.split('sync-task)', 1)[1].split('sync-dcwatch)', 1)[0]
        self.assertLess(section.index('*-result.md'), section.index('ap3_coupled_tooling "$r"'))
        self.assertLess(section.index('"$2"/*) continue'), section.index('ap3_coupled_tooling "$r"'))

    def test_assembled_worker_reads_the_sealed_payload(self):
        assembled = read_cmdlink(WORKER)
        self.assertIn('ap3_coupled_tooling()', assembled)
        self.assertIn('devtools/gate_speed.py', assembled)


if __name__ == '__main__':
    unittest.main()
