"""Bundle closure and pre-activation refusal coverage for cmdlink tooling."""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import code_generation

from sup.landing_parts.assembly import TOOLING_CLOSURE, check_companion_bundle
from sup.tests.test_audit8_b4_sync import SyncTests, SOURCE
from sup.cmdlink.source import read_cmdlink

EXPECTED_CLOSURE = tuple('codex-tasks/' + name for name in '''
devtools/common.py devtools/flutter_machine.py devtools/gate.py
devtools/gate_dart_inputs.py devtools/gate_dart_refs.dart devtools/gate_failures.py
devtools/gate_flutter_outputs.py devtools/gate_import_refs.cjs devtools/gate_run_manifest.py
devtools/gate_slots.py devtools/gate_slot_run.py devtools/gate_speed.py
devtools/gate_test_inputs.py devtools/gate_workflow_inputs.py devtools/gate_workflow_refs.cjs
devtools/mainsync.py devtools/overlap-claim-paths.json devtools/overlap-released-paths.json
devtools/overlap-retired-claims.json devtools/overlap-stacks.json
devtools/overlap_claim_paths.py devtools/overlap_retirements.py devtools/overlapcheck.py
devtools/post_packet.py devtools/resource_lifetime.py devtools/workflow_classification.py
devtools/workflow_composites.py devtools/wt.py conductor/common.py conductor/tracker.py
'''.split())


class DependencyClosure(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.script = SyncTests().fixture(self.base)
        self.remote = self.base/'remote'
        self.local = self.base/'local'
        self.code = read_cmdlink(SOURCE).split("AP3_SYNC_PY=$(cat <<'PY'\n", 1)[1].split('\nPY\n)', 1)[0]
        self.archive = self.base/'bundle.tar'

    def python(self, *args, **kwargs):
        return subprocess.run([sys.executable, '-B', *args], capture_output=True,
                              text=True, timeout=90, **kwargs)

    def pack(self):
        with self.archive.open('wb') as out:
            return subprocess.run([sys.executable, '-B', '-c', self.code, 'pack', str(self.remote)],
                                  stdout=out, stderr=subprocess.PIPE, timeout=90)

    def install(self):
        return self.python('-c', self.code, 'install', str(self.local), str(self.archive))

    def rewrite_archive(self, *, remove=None, replace=None):
        with tarfile.open(self.archive) as source:
            data = {item.name: source.extractfile(item).read() for item in source if item.isfile()}
        manifest = json.loads(data['manifest.json'])
        if remove:
            manifest.pop(remove); data.pop(remove)
        if replace:
            name, content = replace
            data[name] = content
            manifest[name]['sha256'] = hashlib.sha256(content).hexdigest()
        data['manifest.json'] = json.dumps(manifest, sort_keys=True).encode()
        with tarfile.open(self.archive, 'w') as output:
            for name, content in data.items():
                info = tarfile.TarInfo(name); info.size = len(content)
                output.addfile(info, io.BytesIO(content))

    def test_shared_central_preflight_accepts_complete_candidate(self):
        self.assertEqual(TOOLING_CLOSURE, EXPECTED_CLOSURE)
        check_companion_bundle(self.remote)

    def test_pack_and_install_refuse_each_missing_dependency(self):
        for relative in EXPECTED_CLOSURE:
            with self.subTest(member=relative):
                source = self.remote/relative
                original = source.read_bytes()
                source.unlink()
                try:
                    packed = self.pack()
                    message = ('tooling dependency closure missing: ' + relative).encode()
                    self.assertNotEqual(packed.returncode, 0)
                    self.assertIn(message, packed.stderr)
                    source.write_bytes(original)
                    self.assertEqual(self.pack().returncode, 0)
                    self.rewrite_archive(remove=relative)
                    rejected = self.install()
                    self.assertNotEqual(rejected.returncode, 0)
                    self.assertIn(message.decode(), rejected.stderr)
                finally:
                    if not source.exists():
                        source.write_bytes(original)

    def test_pack_and_install_refuse_incompatible_gate_speed_before_activation(self):
        source = self.remote/'codex-tasks/devtools/gate_speed.py'
        original = source.read_bytes()
        prior_contents = {'baloot-autopilot3/sup/prior-generation.py': b'VALUE = "old bundle"\n'}
        prior_generation = code_generation.materialize(self.local, prior_contents, 'a'*40)
        pointer = self.local/'codex-tasks/.ap3-current.json'
        prior_pointer = pointer.read_bytes()
        before = {p.relative_to(self.local).as_posix(): p.read_bytes()
                  for p in self.local.rglob('*') if p.is_file()}
        mutations = (
            ('client_or_docs_only', original.replace(b'client_or_docs_only', b'client_docs_only')),
            ('area_skip', original.replace(b'def area_skip(specs: list, changed: list, selection_error)',
                                           b'def area_skip(specs, changed)')),
            ('preexisting_on_main', original.replace(
                b'def preexisting_on_main(baseline: dict, spec, exit_code, base_sha=None, failures=None)',
                b'def preexisting_on_main(baseline, spec, exit_code)')),
        )
        for api, changed in mutations:
            with self.subTest(api=api):
                source.write_bytes(changed)
                packed = self.pack()
                self.assertNotEqual(packed.returncode, 0)
                self.assertIn(('tooling API contract failed: gate_speed.'+api).encode(), packed.stderr)
                source.write_bytes(original)
                self.assertEqual(self.pack().returncode, 0)
                self.rewrite_archive(replace=('codex-tasks/devtools/gate_speed.py', changed))
                rejected = self.install()
                self.assertNotEqual(rejected.returncode, 0)
                self.assertIn('tooling API contract failed: gate_speed.'+api, rejected.stderr)
                after = {p.relative_to(self.local).as_posix(): p.read_bytes()
                         for p in self.local.rglob('*') if p.is_file() and p.name != '.ap3-install.lock'}
                self.assertEqual(before, after)
                self.assertEqual(pointer.read_bytes(), prior_pointer)
                self.assertEqual(code_generation.pinned(self.local), prior_generation)

    def test_sync_devtools_refuses_coupled_names_before_backup_or_scp(self):
        names = ('gate.py','gate_test_inputs.py','gate_slots.py','overlapcheck.py',
                 'gate_import_refs.cjs','overlap-claim-paths.json','overlap-released-paths.json',
                 'overlap-retired-claims.json','overlap-retired-claims.proposed.json',
                 'overlap-stacks.json','overlap_claim_paths.py','overlap_retirements.py','post_packet.py')
        env = dict(os.environ, PATH=str(self.base/'bin')+':'+os.environ['PATH'],
                   LOCAL_WORK=str(self.local), REMOTE_WORK=str(self.remote))
        for name in names:
            with self.subTest(name=name):
                target = self.local/'devtools'/name
                target.parent.mkdir(parents=True, exist_ok=True); target.write_text('before')
                source = self.remote/'devtools'/name
                source.parent.mkdir(parents=True, exist_ok=True); source.write_text('incoming')
                result = subprocess.run(['bash','-c',self.script+'\nrun_handler "sync-devtools '+name+'"'],
                                        env=env,capture_output=True,text=True,timeout=20)
                self.assertIn('REFUSED: coupled gate module; use ap3-sync', result.stdout+result.stderr)
                self.assertEqual(target.read_text(), 'before')
                self.assertFalse((target.parent/(name+'.new')).exists())
                self.assertEqual(list(target.parent.glob(name+'.bak-*')), [])


if __name__ == '__main__':
    unittest.main()
