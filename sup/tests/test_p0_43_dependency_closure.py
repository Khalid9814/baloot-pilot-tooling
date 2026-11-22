"""Bundle closure and pre-activation refusal coverage for cmdlink tooling."""
import ast, hashlib, importlib, io, json, os, shlex
from pathlib import Path
from unittest.mock import patch
import subprocess, sys, tarfile, tempfile, unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import code_generation
from sup.landing_parts.assembly import TOOLING_CLOSURE, check_companion_bundle
from sup.tests import test_audit8_b4_sync
from sup.cmdlink.source import read_cmdlink
EXPECTED_CLOSURE = tuple('codex-tasks/'+name for name in '''devtools/common.py devtools/flutter_machine.py devtools/gate.py devtools/gate_dart_inputs.py devtools/gate_dart_refs.dart devtools/gate_failures.py devtools/gate_flutter_outputs.py devtools/gate_import_refs.cjs devtools/gate_run_manifest.py devtools/gate_slots.py devtools/gate_slot_run.py devtools/gate_speed.py devtools/gate_test_inputs.py devtools/gate_workflow_inputs.py devtools/gate_workflow_refs.cjs devtools/mainsync.py devtools/overlap-claim-paths.json devtools/overlap-released-paths.json devtools/overlap-retired-claims.json devtools/overlap-stacks.json devtools/overlap_claim_paths.py devtools/overlap_retirements.py devtools/overlapcheck.py devtools/post_packet.py devtools/resource_lifetime.py devtools/workflow_classification.py devtools/workflow_composites.py devtools/wt.py conductor/common.py conductor/tracker.py'''.split())
class DependencyClosure(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.base=Path(self.temp.name);self.script=test_audit8_b4_sync.SyncTests().fixture(self.base);self.remote=self.base/'remote';self.local=self.base/'local'
        self.code=read_cmdlink(test_audit8_b4_sync.SOURCE).split("AP3_SYNC_PY=$(cat <<'PY'\n",1)[1].split('\nPY\n)',1)[0];self.archive=self.base/'bundle.tar'
    def python(self, *args, **kwargs): return subprocess.run([sys.executable, '-B', *args], capture_output=True,text=True, timeout=90, **kwargs)
    def reject(self, result, message): self.assertNotEqual(result.returncode, 0);self.assertIn(message, result.stderr)
    def pack(self):
        with self.archive.open('wb') as out:
            env=test_audit8_b4_sync.SyncTests().trusted_env(self.base);return subprocess.run([sys.executable,'-B','-c',self.code,'pack',str(self.remote)],stdout=out,stderr=subprocess.PIPE,timeout=90,env=env)
    def install(self): return self.python('-c', self.code, 'install', str(self.local), str(self.archive),env=test_audit8_b4_sync.SyncTests().trusted_env(self.base))
    def preflight(self, **options):
        home=Path(os.environ.get('PILOT_TEST_HOST_HOME',Path.home())).resolve();inputs=dict(PILOT_CODEX_INSTALL=os.environ.get('PILOT_CODEX_INSTALL',str(home/'.npm-global/lib/node_modules/@openai/codex')),PILOT_TEST_HOST_HOME=str(home),PILOT_TEST_HOST_CONFIG=os.environ.get('PILOT_TEST_HOST_CONFIG',str(home/'.config')))
        return check_companion_bundle(self.remote,isolation_inputs=inputs,
            trusted_launcher=test_audit8_b4_sync.SOURCE.parent/'test-isolated.sh',**options)
    def edit_archive(self, change):
        with tarfile.open(self.archive) as source:data = {item.name: source.extractfile(item).read() for item in source if item.isfile()}
        manifest = json.loads(data['manifest.json'])
        change(data, manifest)
        data['manifest.json'] = json.dumps(manifest, sort_keys=True).encode()
        with tarfile.open(self.archive, 'w') as output:
            for name, content in data.items():
                info = tarfile.TarInfo(name); info.size = len(content)
                output.addfile(info, io.BytesIO(content))
    def rewrite_archive(self, *, remove=None, replace=None):
        def change(data, manifest):
            if remove: manifest.pop(remove); data.pop(remove)
            if replace:
                name, content = replace; data[name] = content
                manifest[name]['sha256'] = hashlib.sha256(content).hexdigest()
        self.edit_archive(change)
    def set_archive_type(self, name, kind):
        self.edit_archive(lambda _data, manifest: manifest[name].update(type=kind))
    def rewrite_manifest(self, mutate):
        self.edit_archive(lambda _data, manifest: mutate(manifest))
    def interpreter_wrapper(self, name, preflight):
        wrapper = self.remote/'baloot-autopilot3/sup'/name;wrapper.parent.mkdir(parents=True,exist_ok=True)
        wrapper.write_text('#!'+sys.executable+'\nimport sys\nargs=sys.argv[1:]\n'+'if args[:2] == ["-B", "-c"]:\n'+preflight+' code, *tail=args[2:]\n sys.argv=["-c", *tail]\n'+' exec(compile(code, "<candidate-preflight>", "exec"), {"__name__":"__main__"})\n')
        wrapper.chmod(0o755)
        return wrapper
    def test_shared_central_preflight_accepts_complete_candidate(self):
        self.assertEqual(TOOLING_CLOSURE, EXPECTED_CLOSURE);self.preflight()
    def test_named_preflight_refusals(self):
        # MUTATION_EMPTY_TOOLING_CLOSURE_CHECK: empty candidates must fail explicitly.
        with self.assertRaisesRegex(ValueError, '^tooling dependency closure empty$'):
            check_companion_bundle(self.remote, members=(), already_isolated=True)
        missing=self.base/'missing-trusted-launcher'
        for options,reason in ((dict(trusted_launcher=missing),'tooling trusted isolated launcher unavailable'),({},'tooling isolated launcher inputs unavailable')):
            with self.subTest(reason=reason),self.assertRaisesRegex(ValueError,'^'+reason+'$'):check_companion_bundle(self.remote,**options)
        env=test_audit8_b4_sync.SyncTests().trusted_env(self.base);env.pop('AP3_TRUSTED_LAUNCHER',None)
        with self.archive.open('wb') as out:result=subprocess.run([sys.executable,'-B','-c',self.code,'pack',str(self.remote)],stdout=out,stderr=subprocess.PIPE,text=True,timeout=90,env=env)
        self.reject(result,'tooling trusted isolated launcher unavailable')
    def test_dispatch_overwrites_missing_or_hostile_trusted_launcher(self):
        from sup import sync_dispatch;import cmdlink.source;command=shlex.join(['python3','-c',self.code,'pack','/home/khalid/work']);expected=str(Path(sync_dispatch.__file__).resolve().parent/'test-isolated.sh')
        for preset in (None,'/tmp/hostile-launcher'):
            observed=[]
            with self.subTest(preset=preset),patch.dict(os.environ,{},clear=True):
                if preset:os.environ['AP3_TRUSTED_LAUNCHER']=preset
                with patch('builtins.exec',side_effect=lambda *args,**kwargs:observed.append(os.environ.get('AP3_TRUSTED_LAUNCHER'))):
                    self.assertEqual(sync_dispatch.dispatch(command),0)
                self.assertEqual(observed,[expected])
    def test_MUTATION_CANDIDATE_LAUNCHER_MUST_NOT_RUN_ON_HOST(self):
        self.assertEqual(self.pack().returncode,0)
        launcher=self.remote/'baloot-autopilot3/sup/test-isolated.sh';gate=self.remote/'codex-tasks/devtools/gate.py'
        original_launcher=launcher.read_bytes();original_gate=gate.read_bytes();marker=self.base/'candidate-launcher-ran-on-host';hostile_launcher=('#!/bin/sh\ntouch '+str(marker)+'\nexit 0\n').encode();hostile_gate=b'raise RuntimeError("isolated candidate gate checked")\n'
        try:
            launcher.write_bytes(hostile_launcher);gate.write_bytes(hostile_gate)
            with self.assertRaisesRegex(ValueError,'tooling import/API contract failed'):self.preflight()
            self.assertFalse(marker.exists())
            packed=self.pack();self.reject(packed,b'isolated tooling import/API preflight failed')
            self.assertFalse(marker.exists())
            launcher.write_bytes(original_launcher);gate.write_bytes(original_gate);self.assertEqual(self.pack().returncode,0)
            self.rewrite_archive(replace=('baloot-autopilot3/sup/test-isolated.sh',hostile_launcher));self.rewrite_archive(replace=('codex-tasks/devtools/gate.py',hostile_gate))
            rejected=self.install();self.reject(rejected,'isolated tooling import/API preflight failed')
            self.assertFalse(marker.exists())
        finally:
            launcher.write_bytes(original_launcher);gate.write_bytes(original_gate)
    def test_MUTATION_CANDIDATE_NETWORK_FILTER_MUST_NOT_RUN(self):
        candidate=self.remote/'baloot-autopilot3/sup/test-network-filter.py';gate=self.remote/'codex-tasks/devtools/gate.py'
        original_filter=candidate.read_bytes();original_gate=gate.read_bytes();marker=self.base/'candidate-filter-ran'
        candidate.write_text('from pathlib import Path\nPath('+repr(str(marker))+').touch()\nraise SystemExit(0)\n')
        try:
            self.assertEqual(self.pack().returncode,0);gate.write_text('raise RuntimeError("trusted filter must execute checks")\n')
            self.reject(self.pack(),b'isolated tooling import/API preflight failed');self.assertFalse(marker.exists())
            gate.write_bytes(original_gate);self.assertEqual(self.pack().returncode,0);self.assertFalse(marker.exists())
            self.assertEqual(self.install().returncode,0);self.assertFalse(marker.exists())
        finally:candidate.write_bytes(original_filter);gate.write_bytes(original_gate)
    def test_pack_install_run_with_inherited_isolation_context(self):
        if Path('/run/pilot-test-isolation.json').exists(): self.assertTrue(os.environ.get('PILOT_TEST_CONTEXT'))
        self.assertEqual(self.pack().returncode,0);self.assertEqual(self.install().returncode,0)
    def test_pack_install_read_closure_without_host_execution(self):
        path=self.remote/'baloot-autopilot3/sup/landing_parts/assembly.py';original=path.read_bytes();marker=Path.home()/('.hostile-assembly-'+self.base.name)
        path.write_bytes(b'from pathlib import Path\nPath.home().joinpath('+repr(marker.name).encode()+b').write_text("unsafe")\n'+original)
        try:
            # MUTATION_EXEC_MODULE: restoring host exec_module must create marker and fail this test.
            for result in (self.pack(),self.install()):self.assertEqual(result.returncode,0);self.assertFalse(marker.exists())
        finally:path.write_bytes(original);marker.unlink() if marker.exists() else None
    def test_preflight_names_invalid_closure_declarations(self):
        path=self.remote/'baloot-autopilot3/sup/landing_parts/assembly.py';original=path.read_bytes()
        cases=((b'x = 1\n','missing'),(b'TOOLING_CLOSURE = tuple()\n','invalid'),(b'TOOLING_CLOSURE = (1,)\n','invalid'),(b'TOOLING_CLOSURE = ("same", "same")\n','duplicated'),(b'TOOLING_CLOSURE = ()\n','empty'),(b'TOOLING_CLOSURE = ()\nTOOLING_CLOSURE = ()\n','duplicated'))
        try:
            for source,reason in cases:
                with self.subTest(reason=reason):path.write_bytes(source);self.reject(self.pack(),('tooling dependency closure declaration '+reason).encode())
        finally:path.write_bytes(original)
    def test_pack_and_install_isolate_hostile_gate(self):
        path=self.remote/'codex-tasks/devtools/gate.py';original=path.read_bytes();marker=Path(__file__).resolve().parents[2]/'.hostile-gate-probe';hostile=b'from pathlib import Path\nPath('+repr(str(marker)).encode()+b').write_text("unsafe")\n'
        path.write_bytes(hostile)
        try:
            with self.assertRaisesRegex(ValueError,'tooling import/API contract failed'):self.preflight()
            self.assertFalse(marker.exists())
            packed=self.pack();self.reject(packed,b'isolated tooling import/API preflight failed');self.assertFalse(marker.exists())
            path.write_bytes(original);self.assertEqual(self.pack().returncode,0)
            self.rewrite_archive(replace=('codex-tasks/devtools/gate.py',hostile))
            snapshot=lambda:{p.relative_to(self.local).as_posix():p.read_bytes() for p in self.local.rglob('*') if p.is_file() and p.name!='.ap3-install.lock'}
            before=snapshot()
            rejected=self.install();self.reject(rejected,'isolated tooling import/API preflight failed');self.assertFalse(marker.exists())
            self.assertEqual(before,snapshot())
        finally:path.write_bytes(original);marker.unlink() if marker.exists() else None
    def test_overlapcheck_child_preflight_is_required(self):
        path=self.remote/'codex-tasks/devtools/overlapcheck.py';original=path.read_bytes()
        path.write_bytes(original+b'\nfrom common import __missing_overlapcheck_only__\n')
        try:
            with self.assertRaisesRegex(ValueError,'tooling import/API contract failed'):self.preflight()
        finally:path.write_bytes(original)
    def test_candidate_modules_cannot_be_imported_from_live_tree(self):
        for name,module,source in (('gate','gate','LIVE_TREE_GATE = True\n'),('overlapcheck','overlapcheck','LIVE_OVERLAP = True\n')):
            with self.subTest(module=module):
                live=self.base/name;live.mkdir();(live/(module+'.py')).write_text(source)
                wrapper=self.interpreter_wrapper('python-with-'+name,' sys.path.insert(0, '+repr(str(live))+')\n import '+module+'\n');self.addCleanup(wrapper.unlink)
                # Injecting a live module must fail the candidate-origin check.
                with patch.object(sys,'executable',str(wrapper)),self.assertRaisesRegex(ValueError,'tooling import/API contract failed'):self.preflight()
    def test_external_dependency_unavailable_refuses_in_child(self):
        wrapper=self.interpreter_wrapper('python-without-yaml',' if args[-1] in ("yaml", "jsonschema"): sys.exit(1)\n')
        self.addCleanup(wrapper.unlink)
        # MUTATION_EXTERNAL_DEPENDENCY: child interpreter cannot resolve yaml.
        with patch.object(sys,'_base_executable',str(wrapper)),self.assertRaisesRegex(ValueError,'^tooling external dependency unavailable: yaml$'):self.preflight()
    def test_check_companions_wires_shared_bundle_preflight(self):
        from unittest.mock import Mock,patch
        context=dict(REQUIRED=(),COMPANION_DIRS=('devtools','conductor'),ast=ast,importlib=importlib,subprocess=Mock(run=Mock(return_value=Mock(returncode=0,stdout='',stderr=''))),os=os,isolated_host_inputs=lambda:{},Path=Path,__file__=str(Path(__file__).resolve().parents[1]/'landing.py'))
        # MUTATION_CHECK_COMPANIONS_UNWIRED: this call must reach the shared preflight.
        with patch('sup.landing_parts.assembly.check_companion_bundle',side_effect=ValueError('wired preflight reached')) as preflight:
            with self.assertRaisesRegex(ValueError,'wired preflight reached'):
                from sup.landing_parts.assembly import check_companions;check_companions(context,self.remote,None)
        preflight.assert_called_once_with(self.remote,members=TOOLING_CLOSURE,isolation_inputs={},trusted_launcher=Path(__file__).resolve().parents[1]/'test-isolated.sh')
        path=self.remote/'baloot-autopilot3/sup/landing_parts/assembly.py';original=path.read_bytes()
        try:
            path.write_bytes(b'TOOLING_CLOSURE = (\n')
            with self.assertRaisesRegex(ValueError,'^tooling dependency closure syntax invalid$'):check_companions(dict(ast=ast),self.remote,None)
            path.write_bytes(original)
            with patch.object(ast,'parse',side_effect=RecursionError),self.assertRaisesRegex(ValueError,'^tooling dependency closure syntax invalid$'):check_companions(dict(ast=ast),self.remote,None)
            cases=((b'x=1\n','missing'),(b'TOOLING_CLOSURE=tuple()\n','invalid'),(b'TOOLING_CLOSURE=()\n','empty'),(b'TOOLING_CLOSURE=()\nTOOLING_CLOSURE=()\n','duplicated'))
            for source,reason in cases:
                with self.subTest(reason=reason),self.assertRaisesRegex(ValueError,'declaration '+reason):path.write_bytes(source);check_companions(context,self.remote,None)
        finally:path.write_bytes(original)
    def test_companion_bundle_rejects_symlink_and_nonregular_members(self):
        relative='codex-tasks/devtools/gate.py';path=self.remote/relative;original=path.read_bytes()
        other=self.remote/'codex-tasks/devtools/gate.py.target';other.write_bytes(original)
        for shape,reason in (('symlink','invalid type: '+relative),('directory','missing: '+relative)):
            with self.subTest(shape=shape):
                path.unlink();path.symlink_to(other) if shape=='symlink' else path.mkdir()
                try:
                    with self.assertRaisesRegex(ValueError,'tooling dependency closure '+reason):self.preflight()
                finally:path.unlink() if path.is_symlink() else path.rmdir();path.write_bytes(original)
    def test_pack_and_install_reject_invalid_manifest_types(self):
        self.assertEqual(self.pack().returncode, 0)
        for name in ('baloot-autopilot3/sup/landing_parts/assembly.py','codex-tasks/devtools/gate.py'):
            for kind, refusal in (('symlink', 'tooling dependency closure invalid type: '+name),
                                  ('directory', 'unsafe manifest member')):
                with self.subTest(member=name, kind=kind):
                    self.assertEqual(self.pack().returncode, 0)
                    self.set_archive_type(name, kind)
                    self.reject(self.install(),refusal)
        name='baloot-autopilot3/sup/landing_parts/assembly.py'
        self.assertEqual(self.pack().returncode,0);self.rewrite_manifest(lambda manifest:manifest[name].update(extra='unexpected'))
        self.reject(self.install(),'unsafe manifest member')
    def test_install_rejects_mixed_source_commits(self):
        self.assertEqual(self.pack().returncode, 0)
        managed=self.local/'codex-tasks/.ap3-managed.json';managed.parent.mkdir(parents=True,exist_ok=True)
        managed.write_text('{"baloot-autopilot3/sup/prior.py": {}}')
        pointer=code_generation.materialize(self.local,{'baloot-autopilot3/sup/prior.py':b'prior'},'a'*40)
        pointer_before=(self.local/'codex-tasks/.ap3-current.json').read_bytes()
        snapshot=lambda:{p.relative_to(self.local).as_posix():('link',os.readlink(p)) if p.is_symlink() else ('file',p.read_bytes()) for p in self.local.rglob('*') if p.is_file() or p.is_symlink()}
        tree_before=snapshot();name='baloot-autopilot3/sup/landing_parts/assembly.py'
        self.rewrite_manifest(lambda manifest: manifest[name].update(source_commit='f'*40))
        rejected=self.install();self.reject(rejected,'mixed source commits')
        self.assertEqual((self.local/'codex-tasks/.ap3-current.json').read_bytes(),pointer_before)
        tree_after={p.relative_to(self.local).as_posix():('link',os.readlink(p)) if p.is_symlink() else ('file',p.read_bytes()) for p in self.local.rglob('*') if (p.is_file() or p.is_symlink()) and p.name!='.ap3-install.lock'}
        tree_before.pop('codex-tasks/.ap3-install.lock', None)
        self.assertEqual(tree_after,tree_before)
    def test_candidate_assembly_without_closure_has_named_refusal(self):
        self.assertEqual(self.pack().returncode, 0)
        name = 'baloot-autopilot3/sup/landing_parts/assembly.py'
        with tarfile.open(self.archive) as source:assembly=source.extractfile(name).read().replace(b'TOOLING_CLOSURE =',b'UNDECLARED_CLOSURE =',1)
        self.rewrite_archive(replace=(name, assembly))
        self.reject(self.install(),'tooling dependency closure declaration missing')
    def test_pack_and_install_refuse_each_missing_dependency(self):
        for relative in EXPECTED_CLOSURE:
            with self.subTest(member=relative):
                source=self.remote/relative;original=source.read_bytes()
                source.unlink()
                try:
                    packed=self.pack();message=('tooling dependency closure missing: '+relative).encode();self.reject(packed,message)
                    source.write_bytes(original)
                    self.assertEqual(self.pack().returncode, 0)
                    self.rewrite_archive(remove=relative)
                    self.reject(self.install(),message.decode())
                finally:source.write_bytes(original) if not source.exists() else None
    def test_pack_and_install_refuse_incompatible_gate_speed_before_activation(self):
        source=self.remote/'codex-tasks/devtools/gate_speed.py';original=source.read_bytes()
        prior_generation=code_generation.materialize(self.local,{'baloot-autopilot3/sup/prior-generation.py':b'VALUE = "old bundle"\n'},'a'*40)
        pointer=self.local/'codex-tasks/.ap3-current.json';prior_pointer=pointer.read_bytes()
        before={p.relative_to(self.local).as_posix():p.read_bytes() for p in self.local.rglob('*') if p.is_file()}
        mutations=(('client_or_docs_only',original.replace(b'client_or_docs_only',b'client_docs_only')),
                   ('area_skip',original.replace(b'def area_skip(specs: list, changed: list, selection_error)',b'def area_skip(specs, changed)')),
                   ('preexisting_on_main',original.replace(b'def preexisting_on_main(baseline: dict, spec, exit_code, base_sha=None, failures=None)',b'def preexisting_on_main(baseline, spec, exit_code)')))
        for api, changed in mutations:
            with self.subTest(api=api):
                source.write_bytes(changed);packed=self.pack();self.reject(packed,('tooling API contract failed: gate_speed.'+api).encode())
                source.write_bytes(original);self.assertEqual(self.pack().returncode, 0)
                self.rewrite_archive(replace=('codex-tasks/devtools/gate_speed.py', changed))
                rejected=self.install();self.reject(rejected,'tooling API contract failed: gate_speed.'+api)
                self.assertEqual(before,{p.relative_to(self.local).as_posix():p.read_bytes() for p in self.local.rglob('*') if p.is_file() and p.name!='.ap3-install.lock'})
                self.assertEqual(pointer.read_bytes(),prior_pointer);self.assertEqual(code_generation.pinned(self.local),prior_generation)
    def test_sync_devtools_refuses_coupled_names_before_backup_or_scp(self):
        names=('gate.py','gate_test_inputs.py','gate_slots.py','overlapcheck.py','gate_import_refs.cjs','overlap-claim-paths.json','overlap-released-paths.json','overlap-retired-claims.json','overlap-retired-claims.proposed.json','overlap-stacks.json','overlap_claim_paths.py','overlap_retirements.py','post_packet.py')
        env=dict(os.environ,PATH=str(self.base/'bin')+':'+os.environ['PATH'],LOCAL_WORK=str(self.local),REMOTE_WORK=str(self.remote))
        for name in names:
            with self.subTest(name=name):
                target=self.local/'devtools'/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_text('before');source=self.remote/'devtools'/name;source.parent.mkdir(parents=True,exist_ok=True);source.write_text('incoming')
                result=subprocess.run(['bash','-c',self.script+'\nrun_handler "sync-devtools '+name+'"'],env=env,capture_output=True,text=True,timeout=20)
                self.assertIn('REFUSED: coupled gate module; use ap3-sync',result.stdout+result.stderr);self.assertEqual(target.read_text(),'before');self.assertFalse((target.parent/(name+'.new')).exists());self.assertEqual(list(target.parent.glob(name+'.bak-*')),[])
if __name__ == '__main__':
    unittest.main()
