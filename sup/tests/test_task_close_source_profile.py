"""Hosted source-attestation cases; authoring/static review is not execution.

Copies the actual complete producer/verifier source. Worker positives invoke the
real v2 materializer and pointer verifier, with no fake qualification/proof mode.
Checkout positives bind source bytes only, never deployment launch permission.
"""
import ast
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[2]
_CALL = '''import json,sys
sys.dont_write_bytecode=True
sys.path.insert(0,sys.argv[1])
from task_close import source_profile
try:
    row=json.loads(sys.argv[2])
    value=source_profile.capture() if row is None else source_profile.require(row)
    print(json.dumps(dict(ok=True,value=value),sort_keys=True))
except source_profile.Held as error:
    print(json.dumps(dict(ok=False,error=str(error))))
'''
_MATERIALIZE = '''import json,sys
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,sys.argv[1]+'/sup')
from code_generation import materialize,pilot_runtime_member
source=Path(sys.argv[1]);host=Path(sys.argv[2])
contents={};modes={};types={}
for member in sorted(source.rglob('*')):
    if member.is_file():
        relative=member.relative_to(source)
        if pilot_runtime_member(relative) or any(p in {'.git','node_modules','__pycache__','.agents','.aws','.codex','.claude','.config'} for p in relative.parts):continue
        if member.is_symlink():raise ValueError('source fixture symlink')
        key='baloot-autopilot3/'+relative.as_posix()
        contents[key]=member.read_bytes();modes[key]=member.stat().st_mode&0o777&~0o222
        types[key]='file'
print(json.dumps(str(materialize(host,contents,'1'*40,modes,types))))
'''


class SourceProfileTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.pilot = self.base / 'source/baloot-autopilot3'
        self.pilot.mkdir(parents=True)
        shutil.copytree(SOURCE / 'sup', self.pilot / 'sup',
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        for name in ('prep.sh', 'baloot-autoreview-cloud.sh'):
            shutil.copy2(SOURCE / name, self.pilot / name)

    def call(self, pilot=None, row=None, environment=None):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
        if environment:
            env.update(environment)
        result = subprocess.run([sys.executable, '-B', '-c', _CALL,
                                 str((pilot or self.pilot) / 'sup'), json.dumps(row)],
                                env=env, text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, timeout=30, check=True)
        return json.loads(result.stdout)

    def profile(self):
        result = self.call()
        self.assertTrue(result['ok'], result)
        return result['value']

    def worker(self):
        result = subprocess.run([sys.executable, '-B', '-c', _MATERIALIZE,
                                 str(self.pilot), str(self.base / 'host')],
                                text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, timeout=60, check=True)
        generation = Path(json.loads(result.stdout))
        # Real materializer removes directory write bits. Restore only for
        # private fixture cleanup; negatives deliberately mutate exact files.
        def cleanup_modes():
            for directory, _, _ in os.walk(generation):
                Path(directory).chmod(0o755)
        self.addCleanup(cleanup_modes)
        return generation, generation / 'baloot-autopilot3'

    def rewrite(self, path, raw):
        path.chmod(0o644)
        path.write_bytes(raw)

    def test_complete_actual_copy_captures_and_requires(self):
        profile = self.profile()
        self.assertEqual(self.call(row={'source_profile': profile})['value'], profile)
        self.assertEqual(profile['schema'], 'task-source-profile/v2')
        self.assertIn('baloot-autopilot3/sup/task_close/source_profile.py', profile['files'])
        self.assertIn('baloot-autopilot3/prep.sh', profile['files'])
        self.assertIn('baloot-autopilot3/baloot-autoreview-cloud.sh', profile['files'])
        self.assertIn('baloot-autopilot3/sup/landing_parts/custody.py', profile['files'])

    def test_relocation_preserves_canonical_profile(self):
        expected = self.profile()
        other = self.base / 'other/baloot-autopilot3'
        shutil.copytree(self.pilot, other)
        self.assertEqual(self.call(other)['value'], expected)
        self.assertNotIn(str(self.pilot), json.dumps(expected))

    def test_changed_producer_rejects_retained_profile(self):
        expected = self.profile()
        with (self.pilot / 'sup/prep/publication.sh').open('ab') as stream:
            stream.write(b'\n# changed source\n')
        self.assertFalse(self.call(row={'source_profile': expected})['ok'])
        self.assertNotEqual(self.profile()['digest'], expected['digest'])

    def test_added_immediate_producer_changes_profile(self):
        expected = self.profile()
        (self.pilot / 'sup/prep/future-publisher.sh').write_text('# source\n')
        self.assertFalse(self.call(row={'source_profile': expected})['ok'])
        self.assertIn('baloot-autopilot3/sup/prep/future-publisher.sh', self.profile()['files'])

    def test_missing_fixed_root_entry_is_held(self):
        (self.pilot / 'prep.sh').unlink()
        self.assertFalse(self.call()['ok'])

    def test_missing_minimum_module_is_held(self):
        (self.pilot / 'sup/prep/claims.sh').unlink()
        self.assertFalse(self.call()['ok'])

    def test_empty_module_directory_is_held(self):
        shutil.rmtree(self.pilot / 'sup/cloud_review')
        (self.pilot / 'sup/cloud_review').mkdir()
        self.assertFalse(self.call()['ok'])

    def test_legacy_partial_producer_is_held(self):
        (self.pilot / 'sup/task_close/publishers.py').unlink()
        self.assertFalse(self.call()['ok'])

    def test_symlink_producer_is_held(self):
        target = self.pilot / 'sup/claim.sh'
        external = self.base / 'external.sh'
        target.rename(external)
        target.symlink_to(external)
        self.assertFalse(self.call()['ok'])

    def test_descendant_directory_symlink_is_held(self):
        target = self.pilot / 'sup/prep'
        external = self.base / 'external-prep'
        target.rename(external)
        target.symlink_to(external, target_is_directory=True)
        self.assertFalse(self.call()['ok'])

    def test_fixed_policy_parent_symlink_is_held(self):
        target = self.pilot / 'sup/tests/e2e'
        external = self.base / 'external-e2e'
        target.rename(external)
        target.symlink_to(external, target_is_directory=True)
        self.assertFalse(self.call()['ok'])

    def test_unqualified_pilot_alias_is_held(self):
        alias = self.base / 'alias/baloot-autopilot3'
        alias.parent.mkdir()
        alias.symlink_to(self.pilot, target_is_directory=True)
        self.assertFalse(self.call(alias)['ok'])

    def test_nonregular_and_oversized_producers_are_held(self):
        target = self.pilot / 'sup/prep/claims.sh'
        target.unlink()
        os.mkfifo(target)
        self.assertFalse(self.call()['ok'])
        target.unlink()
        target.write_bytes(b'x' * (32 * 1024 * 1024 + 1))
        self.assertFalse(self.call()['ok'])

    def test_missing_and_forged_caller_profiles_are_held(self):
        self.assertFalse(self.call(row={})['ok'])
        profile = self.profile()
        profile['files']['baloot-autopilot3/sup/claim.sh'] = '0' * 64
        profile['digest'] = hashlib.sha256(json.dumps(
            {key: profile[key] for key in ('schema', 'files', 'modes', 'types')},
            sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        self.assertFalse(self.call(row={'source_profile': profile})['ok'])

    def test_bad_digest_and_extra_profile_fields_are_held(self):
        profile = self.profile()
        profile['digest'] = '0' * 64
        self.assertFalse(self.call(row={'source_profile': profile})['ok'])
        profile = self.profile()
        profile['qualified'] = True
        self.assertFalse(self.call(row={'source_profile': profile})['ok'])

    def test_caller_environment_cannot_select_source(self):
        expected = self.profile()
        actual = self.call(environment={'AP3_DEPLOYMENT': str(self.base / 'forged'),
            'AP3_LANDED_GENERATION': '0' * 64, 'AP3_TOOLING': '/forged',
            'PILOT_SOURCE_ROOT': '/forged', 'TASK_SOURCE_PROFILE': '{}'})
        self.assertTrue(actual['ok'], actual)
        self.assertEqual(actual['value'], expected)

    def test_public_api_does_not_accept_caller_roots_or_hashes(self):
        tree = ast.parse((self.pilot / 'sup/task_close/source_profile.py').read_text())
        public = {node.name: node for node in tree.body
                  if isinstance(node, ast.FunctionDef) and node.name in ('capture', 'require')}
        self.assertEqual([a.arg for a in public['capture'].args.args], [])
        self.assertEqual([a.arg for a in public['require'].args.args], ['row'])
        self.assertIsNone(public['capture'].args.kwarg)
        self.assertIsNone(public['require'].args.kwarg)

    def test_real_materialized_worker_uses_canonical_originals(self):
        # The real layout rewrites this actual producer's absolute path.
        target = self.pilot / 'sup/prep/publication.sh'
        with target.open('ab') as stream:
            stream.write(b'\n# /home/khalid/work/baloot-autopilot3/sup/task-publish.py\n')
        expected = self.profile()
        generation, worker = self.worker()
        record = json.loads((generation / 'generation.json').read_text())
        self.assertIn('baloot-autopilot3/sup/prep/publication.sh', record['originals'])
        self.assertNotEqual(target.read_bytes(), (worker / 'sup/prep/publication.sh').read_bytes())
        actual = self.call(worker, {'source_profile': expected})
        self.assertTrue(actual['ok'], actual)
        self.assertEqual(actual['value'], expected)

    def changed_helper_retains_old_task(self, name):
        expected = self.profile()
        target = self.pilot / 'sup' / name
        with target.open('ab') as stream:
            stream.write(b'\n# verified new helper source\n')
        _, worker = self.worker()
        actual = self.call(worker)
        self.assertTrue(actual['ok'], actual)
        self.assertNotEqual(actual['value']['files']['baloot-autopilot3/sup/' + name],
                            expected['files']['baloot-autopilot3/sup/' + name])
        self.assertFalse(self.call(worker, {'source_profile': expected})['ok'])

    def test_changed_creation_transport_in_verified_generation_blocks_old_task(self):
        self.changed_helper_retains_old_task('creation_transport.py')

    def test_changed_integration_scope_in_verified_generation_blocks_old_task(self):
        self.changed_helper_retains_old_task('integration_scope.py')

    def test_changed_resource_lifetime_in_verified_generation_blocks_old_task(self):
        self.changed_helper_retains_old_task('resource_lifetime.py')

    def test_changed_nonproducer_source_mode_blocks_old_task(self):
        expected = self.profile()
        target = self.pilot / 'sup/creation_transport.py'
        target.chmod(0o755 if not target.stat().st_mode & 0o111 else 0o644)
        self.assertFalse(self.call(row={'source_profile': expected})['ok'])

    def test_nonproducer_source_symlink_is_held(self):
        target = self.pilot / 'sup/creation_transport.py'
        foreign = self.base / 'foreign-source.py'
        target.rename(foreign)
        target.symlink_to(foreign)
        self.assertFalse(self.call()['ok'])

    def test_worker_modified_installed_bytes_are_held(self):
        _, worker = self.worker()
        target = worker / 'sup/prep/publication.sh'
        self.rewrite(target, target.read_bytes() + b'\n# tampered\n')
        self.assertFalse(self.call(worker)['ok'])

    def test_worker_forged_source_inventory_is_held(self):
        generation, worker = self.worker()
        path = generation / 'generation.json'
        record = json.loads(path.read_text())
        record['source']['baloot-autopilot3/sup/claim.sh'] = '0' * 64
        self.rewrite(path, json.dumps(record).encode())
        path.chmod(0o444)
        self.assertFalse(self.call(worker)['ok'])

    def test_worker_forged_pointer_is_held(self):
        _, worker = self.worker()
        pointer = self.base / 'host/codex-tasks/.ap3-current.json'
        record = json.loads(pointer.read_text())
        record['manifest_sha256'] = '0' * 64
        pointer.write_text(json.dumps(record))
        self.assertFalse(self.call(worker)['ok'])

    def test_worker_unbound_legacy_pointer_is_held(self):
        _, worker = self.worker()
        pointer = self.base / 'host/codex-tasks/.ap3-current.json'
        record = json.loads(pointer.read_text())
        del record['manifest_sha256']
        pointer.write_text(json.dumps(record))
        self.assertFalse(self.call(worker)['ok'])

    def test_worker_old_selected_generation_is_held(self):
        _, worker = self.worker()
        target = self.pilot / 'sup/prep/publication.sh'
        with target.open('ab') as stream:
            stream.write(b'\n# new generation\n')
        self.worker()
        self.assertFalse(self.call(worker)['ok'])

    def test_worker_forged_originals_and_rebound_pointer_still_fail_identity(self):
        generation, worker = self.worker()
        path = generation / 'generation.json'
        record = json.loads(path.read_text())
        key = 'baloot-autopilot3/sup/prep/publication.sh'
        raw = b'forged source'
        import base64
        record['originals'][key] = base64.b64encode(raw).decode()
        record['source'][key] = hashlib.sha256(raw).hexdigest()
        self.rewrite(path, json.dumps(record).encode())
        path.chmod(0o444)
        pointer = self.base / 'host/codex-tasks/.ap3-current.json'
        binding = json.loads(pointer.read_text())
        binding['manifest_sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
        pointer.write_text(json.dumps(binding))
        self.assertFalse(self.call(worker)['ok'])

    def test_central_receipt_without_independent_tooling_is_held(self):
        generation = self.base / 'deploy/generations' / ('a' * 64)
        generation.mkdir(parents=True)
        self.pilot.rename(generation / 'baloot-autopilot3')
        receipts = self.base / 'deploy/receipts'
        receipts.mkdir()
        (receipts / ('a' * 64 + '.json')).write_text(json.dumps(
            dict(schema=1, commit='1' * 40, generation='a' * 64)))
        self.assertFalse(self.call(generation / 'baloot-autopilot3')['ok'])

    def test_forged_current_receipt_file_and_environment_are_held(self):
        target = self.base / 'deploy/current/baloot-autopilot3'
        target.parent.mkdir(parents=True)
        self.pilot.rename(target)
        anchor = target.parents[1] / '.task-source-receipt.json'
        anchor.write_text(json.dumps(dict(schema=1, generation='a' * 64,
                                         commit='1' * 40, manifest={})))
        anchor.chmod(0o444)
        actual = self.call(target, environment={'AP3_DEPLOYMENT': str(target.parents[1]),
            'AP3_LANDED_GENERATION': 'a' * 64, 'AP3_TOOLING': '/forged'})
        self.assertFalse(actual['ok'])
        self.assertIn('exact fixed read-only launcher bind', actual['error'])

    def test_launcher_binds_only_selected_receipt_after_real_verification(self):
        source = (self.pilot / 'sup/run-landed.py').read_text()
        tree = ast.parse(source)
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
        verified = next(node for node in calls if isinstance(node.func, ast.Name)
                        and node.func.id == 'verify_active')
        bound = next(node for node in ast.walk(tree) if isinstance(node, ast.Constant)
                     and node.value == '.task-source-receipt.json')
        self.assertLess(verified.lineno, bound.lineno)
        self.assertIn("str(a.deployment/'receipts'/(gen.name+'.json'))", source)
        self.assertIn("'--ro-bind',str(a.deployment/'receipts'", source)
        self.assertEqual(source.count("'.task-source-receipt.json'"), 1)

    def test_unanchored_current_directory_is_held(self):
        target = self.base / 'deploy/current/baloot-autopilot3'
        target.parent.mkdir(parents=True)
        self.pilot.rename(target)
        self.assertFalse(self.call(target)['ok'])


_NAMESPACE_ENTRY = """import json,os,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from task_close import source_profile
actual=Path(__file__).resolve()
assert actual.parents[2].name=='current',actual
# Caller environment cannot select a deployment or canonical source.
os.environ.update(AP3_DEPLOYMENT='/forged',AP3_TOOLING='/forged',AP3_LANDED_GENERATION='0'*64)
profile=source_profile.capture()
source_profile.require({'source_profile':profile})
anchor=actual.parents[3]/'.task-source-receipt.json'
try:anchor.write_text('forged')
except OSError:readonly=True
else:raise AssertionError('selected receipt bind writable')
print('TASK-SOURCE-NAMESPACE '+json.dumps(dict(profile=profile,readonly=readonly,module=str(actual))))
"""
_SEAL = """import json,sys
from pathlib import Path
sys.dont_write_bytecode=True
stage=Path(sys.argv[1]);sys.path.insert(0,str(stage/'baloot-autopilot3/sup'))
from code_generation import source_generation
(stage/'generation.json').write_text(json.dumps(dict(schema=1,**source_generation(
    stage,commit=sys.argv[2],readonly=True,qualified=True)),sort_keys=True))
"""


class SourceProfileNamespaceTests(unittest.TestCase):
    """Real bootstrap/bwrap/profile boundary, SYNTHETIC gate receipt inputs.

    This proves namespace source binding/RO exposure, not qualification, a live
    Task GO, provider behavior, or the acceptance status of an entire candidate.
    """
    call = SourceProfileTests.call
    profile = SourceProfileTests.profile

    def setUp(self):
        from sup.tests import test_landing as fixture
        self.fixture = fixture
        self.case = fixture.Landing()
        self.case.setUp()
        self.addCleanup(self.case.cleanup)
        self.base = self.case.root
        self.pilot = self.case.stage / 'baloot-autopilot3'
        shutil.copytree(SOURCE / 'sup', self.pilot / 'sup', dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        for name in ('prep.sh', 'baloot-autoreview-cloud.sh'):
            shutil.copy2(SOURCE / name, self.pilot / name)
        (self.pilot / 'sup/source_profile_namespace_fixture.py').write_text(_NAMESPACE_ENTRY)
        for name in (*fixture.land.RUNTIME_DIRS, 'autoreview'):
            (self.pilot / name).mkdir(exist_ok=True)
        for name in fixture.land.RUNTIME_FILES:
            path = self.pilot / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch(exist_ok=True)
        for name in fixture.land.COMPANION_DIRS:
            (self.case.stage / 'codex-tasks' / name).mkdir(exist_ok=True)
        self.environment = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
        for key in ('PYTHONPATH', 'PYTHONHOME', 'GIT_DIR', 'GIT_WORK_TREE',
                    'AP3_DEPLOYMENT', 'AP3_TOOLING', 'AP3_LANDED_GENERATION'):
            self.environment.pop(key, None)
        subprocess.run([sys.executable, '-B', '-c', _SEAL, str(self.case.stage), self.case.base],
                       env=self.environment, text=True, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, timeout=60, check=True)
        self.expected = self.profile()
        self.tooling = self.base / 'ap3-tooling.git'
        self.case.git('clone', '--bare', str(self.case.tree), str(self.tooling))
        self.live = self.base / 'live'
        shutil.copytree(self.pilot, self.live)
        tools = self.base / 'tools'
        shutil.copytree(self.case.stage / 'codex-tasks', tools)
        # Existing fixture receipt inputs deliberately synthesize gate outcomes;
        # activation, full inventory, bootstrap exchange and namespace stay real.
        self.identity = fixture.land.activate(
            self.case.stage, fixture.receipt(self.case.stage), self.case.deployment,
            self.case.tree, self.case.base, self.case.base, sync_queue=self.case.sync,
            bootstrap_live=self.live,
            companion_aliases={name: str(tools / name) for name in fixture.land.ALIAS_DIRS})

    def launch(self, live=None):
        return subprocess.run([sys.executable, '-B', str(self.live / 'sup/run-landed.py'),
            '--deployment', str(self.case.deployment), '--tooling', str(self.tooling),
            '--live', str(live or self.live), 'sup/source_profile_namespace_fixture.py'],
            env=self.environment, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=90)

    def test_actual_bootstrap_namespace_exposes_exact_readonly_source_receipt(self):
        result = self.launch()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lines = [line for line in result.stdout.splitlines()
                 if line.startswith('TASK-SOURCE-NAMESPACE ')]
        self.assertEqual(len(lines), 1)
        value = json.loads(lines[0].split(' ', 1)[1])
        self.assertEqual(value['profile'], self.expected)
        self.assertTrue(value['readonly'])
        self.assertIn('/current/baloot-autopilot3/sup/', value['module'])
        receipt = self.case.deployment / 'receipts' / (self.identity + '.json')
        self.assertEqual(json.loads(receipt.read_text())['generation'], self.identity)

    def test_actual_launcher_foreign_live_alias_refuses_before_namespace_entry(self):
        wrong = self.base / 'foreign-live'
        wrong.symlink_to(self.pilot, target_is_directory=True)
        result = self.launch(wrong)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('TASK-SOURCE-NAMESPACE ', result.stdout)
        self.assertIn('live pilot is not the landed generation alias', result.stderr)


if __name__ == '__main__':
    unittest.main()
