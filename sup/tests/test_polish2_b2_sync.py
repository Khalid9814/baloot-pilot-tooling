"""Managed-code regressions; two disposable host roots, no live sync."""
from sup.cmdlink.source import read_cmdlink
import fcntl
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from sup import lesson_index as li
from sup.landing_parts.assembly import TOOLING_CLOSURE

SOURCE = Path(os.environ.get('B2_CMDLINK', str(Path(__file__).resolve().parents[1] / 'cmdlink-worker.sh')))


class ManagedSync(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.remote, self.local = self.root/'remote', self.root/'local'
        for root in (self.remote, self.local):
            for name in ('baloot-autopilot3/sup', 'codex-tasks/devtools',
                         'codex-tasks/localci', 'codex-tasks/conductor'):
                (root/name).mkdir(parents=True)
        rules=self.remote/'baloot-autopilot3/rules';rules.mkdir()
        text='1. Transfer the archive and metadata together under the existing lesson lock.\n'
        (rules/'standing-lessons.md').write_text(text)
        (rules/'standing-lessons.md.lock').touch()
        for name,value in zip(li.FILES,(li.bootstrap(text),li.empty_core(),li.empty_routing())):
            (rules/name).write_text(json.dumps(value))
        for helper in ('lesson_index.py','lesson_inventory.py'):
            (self.remote/'baloot-autopilot3/sup'/helper).write_bytes((Path(__file__).resolve().parents[1]/helper).read_bytes())
        for name in ('baloot-autopilot3/prep.sh', 'codex-tasks/devtools/gate.py',
                     'codex-tasks/devtools/gate_dart_refs.dart', 'codex-tasks/heavy.sh'):
            (self.remote/name).write_text('new code')
        companion=Path(__file__).resolve().parents[2]/'companion'
        for relative in TOOLING_CLOSURE:
            source=companion/relative.removeprefix('codex-tasks/')
            target=self.remote/relative;target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(source.read_bytes())
        for name in ('landing_parts/assembly.py','test-isolated.sh','test-network-filter.py'):
            source=Path(__file__).resolve().parents[1]/name
            target=self.remote/'baloot-autopilot3/sup'/name;target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(source.read_bytes());(self.local/'baloot-autopilot3/sup/test-isolated.sh').write_bytes(source.read_bytes()) if name=='test-isolated.sh' else None
        source_root=self.remote
        subprocess.run(['git','init','-q',str(source_root)],check=True)
        subprocess.run(['git','-C',str(source_root),'add','.'],check=True)
        subprocess.run(['git','-C',str(source_root),'-c','user.name=fixture','-c','user.email=fixture@local','commit','-qm','source fixture'],check=True)
        self.code = read_cmdlink(SOURCE).split("AP3_SYNC_PY=$(cat <<'PY'\n", 1)[1].split('\nPY\n)', 1)[0]
        self.archive = self.root/'code.tar'

    def pack(self):
        with self.archive.open('wb') as stream:
            result = subprocess.run(['python3', '-c', self.code, 'pack', str(self.remote)],
                                    stdout=stream, stderr=subprocess.PIPE,env=dict(os.environ,AP3_TRUSTED_LAUNCHER=str(self.local/'baloot-autopilot3/sup/test-isolated.sh')))
        self.assertEqual(result.returncode, 0, result.stderr)

    def install(self, ok=True):
        result = subprocess.run(['python3', '-c', self.code, 'install', str(self.local),
                                 str(self.archive)], capture_output=True, text=True,env=dict(os.environ,AP3_TRUSTED_LAUNCHER=str(self.local/'baloot-autopilot3/sup/test-isolated.sh')))
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_g052_sync_preserves_held_lock_inode_and_bytes(self):
        for name in ('.prep-roadmap.lock', '.prep-1.lock', '.baloot.lock', 'sup/tooling.lock'):
            with self.subTest(name=name):
                remote = self.remote/'baloot-autopilot3'/name
                local = self.local/'baloot-autopilot3'/name
                remote.write_text('remote lock'); local.write_text('local lock')
                with local.open('r+') as holder:
                    fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    inode = local.stat().st_ino
                    self.pack(); self.install()
                    self.assertEqual(local.stat().st_ino, inode)
                    self.assertEqual(local.read_text(), 'local lock')
                    with local.open('r') as contender:
                        with self.assertRaises(BlockingIOError):
                            fcntl.flock(contender, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_g054_deletion_removes_only_previous_managed_members(self):
        old = self.remote/'baloot-autopilot3/sup/retired.py'
        old.write_text('retired helper')
        self.pack(); self.install()
        unmanaged = self.local/'baloot-autopilot3/sup/operator-note.txt'
        unmanaged.write_text('keep me')
        old.unlink()
        self.pack(); self.install()
        self.assertFalse((self.local/'baloot-autopilot3/sup/retired.py').exists())
        self.assertEqual(unmanaged.read_text(), 'keep me')

    def test_g054_retired_member_changed_to_directory_is_not_certified(self):
        old = self.remote/'baloot-autopilot3/sup/retired.py'
        old.write_text('old')
        self.pack(); self.install()
        target = self.local/'baloot-autopilot3/sup/retired.py'
        target.unlink(); target.mkdir(); (target/'local').write_text('keep')
        old.unlink(); self.pack()
        result = self.install(ok=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue((target/'local').exists())

    def test_g052_source_fifo_is_never_opened_as_code(self):
        os.mkfifo(self.remote/'baloot-autopilot3/sup/runtime.lock')
        # A named synchronization object is excluded before any open/read.
        with self.archive.open('wb') as stream:
            result = subprocess.run(['python3', '-c', self.code, 'pack', str(self.remote)],
                                    stdout=stream, stderr=subprocess.PIPE, timeout=10,env=dict(os.environ,AP3_TRUSTED_LAUNCHER=str(self.local/'baloot-autopilot3/sup/test-isolated.sh')))
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
