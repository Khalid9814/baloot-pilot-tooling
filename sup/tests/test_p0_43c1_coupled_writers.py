"""Resolved-identity checks for the cmdlink single-file writers."""
import os
from pathlib import Path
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
