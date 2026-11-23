"""Adversarial transfer inputs and full state transfers in disposable host trees."""
from sup.cmdlink.source import read_cmdlink
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from sup.tests.test_audit8_b4_sync import SyncTests, SOURCE


class SyncBoundaries(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.script = SyncTests().fixture(self.root)
        self.remote = self.root/'remote'; self.local = self.root/'local'
        self.code = read_cmdlink(SOURCE).split("AP3_SYNC_PY=$(cat <<'PY'\n",1)[1].split('\nPY\n)',1)[0]
        self.archive = self.root/'code.tar'
        self.target = self.local/'baloot-autopilot3/prep.sh'
        self.target.write_text('original destination')
        self.env = dict(os.environ, PATH=str(self.root/'bin')+':'+os.environ['PATH'],
                        LOCAL_WORK=str(self.local), REMOTE_WORK=str(self.remote))

    def snapshot(self):
        return {str(p.relative_to(self.local)):p.read_bytes() for p in self.local.rglob('*')
                if p.is_file() and p.name != '.ap3-install.lock'}

    def pack(self):
        with self.archive.open('wb') as stream:
            return subprocess.run(['python3','-c',self.code,'pack',str(self.remote)],
                                  stdout=stream, stderr=subprocess.PIPE, timeout=10,
                                  env=SyncTests().trusted_env(self.root))

    def install(self):
        return subprocess.run(['python3','-c',self.code,'install',str(self.local),str(self.archive)],
                              capture_output=True,text=True,timeout=10,env=SyncTests().trusted_env(self.root))

    def test_G141_required_member_present_passes_missing_member_refuses(self):
        self.assertEqual(self.pack().returncode,0)
        self.assertEqual(self.install().returncode,0)
        self.assertEqual(self.target.read_text(),'fixture baloot-autopilot3/prep.sh')
        self.target.write_text('original destination')
        (self.remote/'codex-tasks/devtools/gate_dart_refs.dart').unlink()
        r = self.pack()
        self.assertNotEqual(r.returncode,0)
        self.assertIn(b'tooling dependency closure missing: codex-tasks/devtools/gate_dart_refs.dart',r.stderr)
        self.assertEqual(self.target.read_text(),'original destination')
        # Also enforce completeness at the installer (a hostile producer may
        # emit an archive instead of using the normal packer).
        (self.remote/'codex-tasks/devtools/gate_dart_refs.dart').write_text('restored')
        self.assertEqual(self.pack().returncode,0)
        self.rewrite(remove='codex-tasks/devtools/gate_dart_refs.dart')
        before=self.snapshot()
        r=self.install()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('tooling dependency closure missing: codex-tasks/devtools/gate_dart_refs.dart', r.stderr)
        self.assertEqual(self.snapshot(),before)
        self.assertEqual(self.target.read_text(),'original destination')

    def rewrite(self, remove=None, inject=None):
        with tarfile.open(self.archive) as t:
            data={i.name:t.extractfile(i).read() for i in t if i.isfile()}
        manifest=json.loads(data['manifest.json'])
        if remove:
            manifest.pop(remove); data.pop(remove)
        if inject:
            content=b'forbidden incoming value'
            manifest[inject]=dict(type='file',mode=420,sha256=hashlib.sha256(content).hexdigest())
            data[inject]=content
        data['manifest.json']=json.dumps(manifest).encode()
        with tarfile.open(self.archive,'w') as t:
            for name,content in data.items():
                item=tarfile.TarInfo(name); item.size=len(content); t.addfile(item,io.BytesIO(content))

    def test_G141_forbidden_lock_and_reviewer_runtime_refuse_before_install(self):
        for name in ('baloot-autopilot3/.gate.lock','baloot-autopilot3/autoreview/cloud/busy-7'):
            with self.subTest(name=name):
                target=self.local/name; target.parent.mkdir(parents=True,exist_ok=True); target.write_text('local runtime')
                self.assertEqual(self.pack().returncode,0)
                self.rewrite(inject=name)
                before=self.snapshot()
                r=self.install()
                self.assertNotEqual(r.returncode,0); self.assertIn('unsafe manifest member',r.stderr)
                self.assertEqual(self.snapshot(),before)
                self.assertEqual(target.read_text(),'local runtime')
                self.assertEqual(self.target.read_text(),'original destination')

    def sync(self, fail_state=False, benign_tar=False):
        # Code transfer remains real. Only remote transport and the requested
        # state failure are fixtures; no live host is contacted.
        ssh=self.root/'bin/ssh'
        ssh.write_text('''#!/bin/bash
cmd=${!#}; cmd=${cmd//"$LOCAL_WORK"/"$REMOTE_WORK"}
if [[ "$cmd" == *"state_generation.py"*"snapshot"* ]]; then
  if [ "${FAIL_STATE:-0}" = 1 ]; then echo 'fixture state transport failed' >&2; exit 17; fi
  if [ "${BENIGN_TAR:-0}" = 1 ]; then cmd='tar() { /usr/bin/tar "$@"; return 1; }; '"$cmd"; fi
fi
bash -c "$cmd"
''')
        env=dict(self.env, FAIL_STATE=str(int(fail_state)), BENIGN_TAR=str(int(benign_tar)))
        # The command handler certifies convergence after receipt publication.
        return subprocess.run(['bash','-c',self.script+'\nrun_handler ap3-sync'],env=env,
                              capture_output=True,text=True,timeout=20)

    def test_G141_full_state_transfer_success_and_benign_live_tar_status(self):
        for benign in (False,True):
            with self.subTest(benign_tar=benign):
                r=self.sync(benign_tar=benign)
                self.assertEqual(r.returncode,0,r.stdout+r.stderr)
                self.assertIn('SYNC-VERIFY OK',r.stdout)
                self.assertEqual((self.local/'baloot-autopilot3/baloot-state/focus-only.txt').read_text(),'SAFE')

    def test_G141_failed_state_transfer_cannot_certify_code_only_success(self):
        state=self.local/'baloot-autopilot3/baloot-state/focus-only.txt'; state.write_text('local state')
        r=self.sync(fail_state=True)
        self.assertNotEqual(r.returncode,0)
        self.assertIn('fixture state transport failed',r.stderr)
        self.assertNotIn('SYNC-VERIFY OK',r.stdout)
        self.assertEqual(state.read_text(),'local state')
        self.assertEqual(self.target.read_text(),'fixture baloot-autopilot3/prep.sh')


if __name__ == '__main__': unittest.main()
