"""Hosted-only inactive raw artifacts; private synthetic source, no app/agents.

The private landing fixture is a validator input, never qualification evidence
for a real head. Actual landing verification is exercised without mocking it.
"""
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import code_generation as legacy
import landing
from worker_execution import ExpectedSource, produce_from_landed, verify_raw
from worker_execution.model import digest, encoded, raw_layout, source_identity
from worker_execution.store import regular


class RawWorkerExecution(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name);self.addCleanup(self.writable)
        self.commit = 'a'*40;self.base = 'b'*40
        self.contents = {
            'baloot-autopilot3/prep.sh':b'#!/bin/bash\nA=/home/khalid/work/baloot-autopilot3\n',
            'baloot-autopilot3/sup/tests/e2e/expected-failures.json':b'{}\n',
            'codex-tasks/devtools/fixture.py':b'ROOT="/home/khalid/work/codex-tasks/devtools"\n',
            'codex-tasks/localci/input.yaml':b'quoted: /home/khalid/work/baloot-autopilot3\n',
            'codex-tasks/localci/raw.bin':b'\xff\x00unmodified\r\n',
        }
        self.modes = {n:0o555 if n.endswith('.sh') else 0o444 for n in self.contents}
        self.types = {n:'file' for n in self.contents}
        self.source = source_identity(self.contents, self.commit, self.modes, self.types)
        stage = self.root/'stage';stage.mkdir()
        for name, value in self.contents.items():
            path = stage/name;path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(value);path.chmod(self.modes[name])
        (stage/'generation.json').write_bytes(encoded(dict(schema=1, commit=self.commit, generation=self.source)))
        (stage/'generation.json').chmod(0o444)
        manifest = landing.inventory(stage)
        # All seam facts below are PRIVATE synthetic fixtures. They do not run
        # qualification or claim real runtime readiness.
        report = dict(seconds=1, seams=[dict(name=n, status='PASS', artifacts=[dict(path='private-fixture')])
                                      for n in sorted(landing.E2E_SEAMS)])
        receipt = dict(schema=1, manifest=manifest, manifest_sha256=landing.digest(landing.encoded(manifest)),
                       commit=self.commit, previous=self.base, e2e=report,
                       checks=[dict(name='selftest', rc=0), dict(name='e2e', rc=0,
                               report_sha256=landing.digest(landing.encoded(report)))])
        identity = landing.digest(landing.encoded(dict(commit=self.commit, manifest=receipt['manifest_sha256'])))
        receipt['generation'] = identity
        self.deployment = self.root/'landed';(self.deployment/'generations').mkdir(parents=True)
        (self.deployment/'receipts').mkdir()
        self.generation = self.deployment/'generations'/identity;shutil.move(stage, self.generation)
        (self.deployment/'current').symlink_to('generations/'+identity)
        self.receipt = self.deployment/'receipts'/(identity+'.json')
        self.receipt.write_bytes(landing.encoded(receipt))
        for parent, _, _ in os.walk(self.generation):Path(parent).chmod(0o555)
        self.expected = ExpectedSource(self.commit, self.source, self.base, identity, digest(self.receipt.read_bytes()))
        self.destination = self.root/'raw'

    def writable(self):
        for parent, dirs, _ in os.walk(self.root, followlinks=False):
            Path(parent).chmod(0o755)
            for name in dirs:
                path = Path(parent)/name
                if not path.is_symlink():path.chmod(0o755)

    def produce(self):
        return produce_from_landed(self.deployment, self.destination, self.expected)

    def inconsistent_raw(self, destination, mutation, link_target=None):
        contents = dict(self.contents)
        modes = dict(self.modes)
        types = dict(self.types)
        receipt = json.loads(self.receipt.read_bytes())
        name = 'baloot-autopilot3/prep.sh'
        if mutation == 'link':
            contents[name] = os.fsencode(link_target)
            modes[name] = 0o777
            types[name] = 'symlink'
            receipt['manifest'][name] = dict(sha256=digest(contents[name]), executable=True)
            receipt['manifest_sha256'] = landing.digest(landing.encoded(receipt['manifest']))
            receipt['generation'] = landing.digest(landing.encoded(dict(
                commit=receipt['commit'], manifest=receipt['manifest_sha256'])))
        elif mutation == 'bytes':
            contents[name] = b'changed qualified bytes\n'
        elif mutation == 'executable':
            modes[name] = 0o444
        receipt_bytes = landing.encoded(receipt)
        expected = replace(
            self.expected,
            landed_generation=receipt['generation'],
            receipt_sha256=digest(receipt_bytes),
        )
        source = source_identity(contents, expected.commit, modes, types)
        expected = replace(expected, generation=source)
        with patch('worker_execution.store.verify_raw'):
            from worker_execution.store import write_raw
            write_raw(destination, contents, modes, types, receipt_bytes, expected)
        return expected

    def test_internal_link_type_check_reaches_qualification(self):
        targets = (
            '../codex-tasks/devtools/fixture.py',
            '/home/khalid/work/codex-tasks/devtools/fixture.py',
        )
        for index, target in enumerate(targets):
            with self.subTest(target=target):
                destination = self.root/f'raw-link-{index}'
                expected = self.inconsistent_raw(destination, 'link', target)
                with self.assertRaises(ValueError) as error:
                    verify_raw(destination, expected)
                self.assertEqual(str(error.exception), 'raw member differs from original qualified manifest')

    def test_regular_bytes_still_match_original_qualified_manifest(self):
        destination = self.root/'raw-bytes'
        expected = self.inconsistent_raw(destination, 'bytes')
        with self.assertRaises(ValueError) as error:
            verify_raw(destination, expected)
        self.assertEqual(str(error.exception), 'raw member differs from original qualified manifest')

    def test_regular_executable_still_matches_original_qualified_manifest(self):
        destination = self.root/'raw-executable'
        expected = self.inconsistent_raw(destination, 'executable')
        with self.assertRaises(ValueError) as error:
            verify_raw(destination, expected)
        self.assertEqual(str(error.exception), 'raw member differs from original qualified manifest')

    def test_real_producer_to_verifier_preserves_source_bytes_and_separate_identity(self):
        row = self.produce()
        self.assertEqual(row, verify_raw(self.destination, self.expected))
        self.assertEqual(row['source'], self.expected.record())
        self.assertNotEqual(row['execution'], self.source)
        for name, value in self.contents.items():
            self.assertEqual((self.destination/name).read_bytes(), value)
            self.assertEqual(stat.S_IMODE((self.destination/name).stat().st_mode), self.modes[name])
        record = json.loads((self.destination/'view.json').read_bytes())
        import base64
        self.assertEqual(base64.b64decode(record['receipt']), self.receipt.read_bytes())
        self.assertFalse((self.root/'codex-tasks/.ap3-current.json').exists())
        self.assertFalse((self.root/'.ap3-execution-current.json').exists())

    def test_independent_expected_facts_cannot_be_replaced_by_envelope_or_environment(self):
        self.produce()
        for field in ('commit', 'generation', 'trusted_base', 'landed_generation', 'receipt_sha256'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                verify_raw(self.destination, replace(self.expected, **{field:'c'*len(getattr(self.expected, field))}))
        with self.assertRaises(ValueError):verify_raw(self.destination, self.expected.record())
        with self.assertRaisesRegex(ValueError, 'candidate commit'):
            replace(self.expected, trusted_base=self.commit)
        with patch.dict(os.environ, {'AP3_DEPLOYMENT':str(self.root/'fake'), 'AP3_LANDED_GENERATION':'fake',
                                    'PILOT_TEST_TOOLS_ROOT':'/fake', 'CODEX_TASKS_DEVTOOLS':'/fake'}):
            other = self.root/'other'
            row = produce_from_landed(self.deployment, other, self.expected)
            self.assertEqual(row, verify_raw(other, self.expected))

    def test_invalid_real_landing_cannot_be_passed_by_consistent_expectations(self):
        receipt = json.loads(self.receipt.read_bytes());receipt['checks'][0]['rc'] = 1
        self.receipt.write_bytes(landing.encoded(receipt))
        expectation = replace(self.expected, receipt_sha256=digest(self.receipt.read_bytes()))
        with self.assertRaisesRegex(ValueError, 'both passing gates'):
            produce_from_landed(self.deployment, self.destination, expectation)
        self.assertFalse(self.destination.exists())

    def test_source_tamper_and_missing_proof_refuse_before_export(self):
        source = self.generation/'codex-tasks/devtools/fixture.py'
        source.chmod(0o644);source.write_bytes(b'changed\n');source.chmod(0o444)
        with self.assertRaises(ValueError):self.produce()
        self.assertFalse(self.destination.exists())
        source.chmod(0o644);source.write_bytes(self.contents['codex-tasks/devtools/fixture.py']);source.chmod(0o444)
        self.receipt.unlink()
        with self.assertRaises(FileNotFoundError):self.produce()
        self.assertFalse(self.destination.exists())

    def test_actual_source_selector_change_during_capture_refuses_before_export(self):
        original = landing.verify_active;calls = []
        def verify(*args, **kwargs):
            generation = original(*args, **kwargs);calls.append(generation)
            if len(calls) == 1:
                pointer = self.deployment/'current';pointer.unlink();pointer.symlink_to('generations/missing')
            return generation
        with patch.object(landing, 'verify_active', side_effect=verify):
            with self.assertRaises((ValueError, FileNotFoundError)):self.produce()
        self.assertEqual(len(calls), 1)
        self.assertFalse(self.destination.exists())

    def test_same_payload_with_source_type_or_mode_tampering_refuses(self):
        self.produce();path = self.destination/'codex-tasks/devtools/fixture.py'
        path.chmod(0o400)
        with self.assertRaises(ValueError):verify_raw(self.destination, self.expected)
        path.chmod(0o444);path.parent.chmod(0o755);path.unlink()
        target = self.root/'external.py';target.write_bytes(self.contents['codex-tasks/devtools/fixture.py'])
        path.symlink_to(target)
        with self.assertRaises(ValueError):verify_raw(self.destination, self.expected)

    def test_manifest_plus_byte_rewrite_cannot_change_independent_source_binding(self):
        self.produce();path = self.destination/'codex-tasks/localci/raw.bin'
        path.chmod(0o644);path.write_bytes(b'changed');path.chmod(0o444)
        metadata = self.destination/'view.json';record = json.loads(metadata.read_bytes())
        record['files']['codex-tasks/localci/raw.bin']['sha256'] = digest(b'changed')
        record['execution'] = digest(encoded({k:v for k,v in record.items() if k != 'execution'}))
        metadata.chmod(0o644);metadata.write_bytes(encoded(record));metadata.chmod(0o444)
        with self.assertRaisesRegex(ValueError, 'source generation differs'):verify_raw(self.destination, self.expected)

    def test_unknown_member_bad_metadata_and_symlink_ancestor_refuse(self):
        self.produce();self.destination.chmod(0o755)
        (self.destination/'unknown').write_bytes(b'unaccounted')
        self.destination.chmod(0o555)
        with self.assertRaises(ValueError):verify_raw(self.destination, self.expected)
        self.destination.chmod(0o755);(self.destination/'unknown').unlink();self.destination.chmod(0o555)
        alias = self.root/'alias';alias.symlink_to(self.destination)
        with self.assertRaisesRegex(ValueError, 'symlink'):verify_raw(alias, self.expected)
        metadata = self.destination/'view.json';raw = metadata.read_bytes()
        metadata.chmod(0o644);metadata.write_bytes(raw[:-1]+b',"schema":"spoof"}');metadata.chmod(0o444)
        with self.assertRaisesRegex(ValueError, 'duplicate'):verify_raw(self.destination, self.expected)

    def test_nonregular_receipt_refuses_before_landing_reader_and_keeps_existing_destination(self):
        self.receipt.unlink();os.mkfifo(self.receipt)
        with patch.object(landing, 'verify_active', side_effect=AssertionError('must not read FIFO')):
            with self.assertRaisesRegex(ValueError, 'nonregular'):self.produce()
        self.assertTrue(stat.S_ISFIFO(self.receipt.lstat().st_mode))
        self.assertFalse(self.destination.exists())

    def test_nonregular_view_source_refuses_without_read_or_removal(self):
        self.produce();path = self.destination/'codex-tasks/localci/raw.bin'
        path.parent.chmod(0o755);path.unlink();os.mkfifo(path)
        with self.assertRaisesRegex(ValueError, 'nonregular'):verify_raw(self.destination, self.expected)
        self.assertTrue(stat.S_ISFIFO(path.lstat().st_mode))

    def test_regular_read_accepts_kernel_atime_refresh_but_refuses_content_mutation(self):
        path = self.root/'regular';path.write_bytes(b'unchanged')
        os.utime(path, ns=(1, path.stat().st_mtime_ns))
        before = path.stat();self.assertEqual(before.st_atime_ns, 1)
        self.assertEqual(regular(path)[0], b'unchanged')
        after = path.stat()
        self.assertEqual(after.st_mtime_ns, before.st_mtime_ns)
        self.assertEqual(after.st_ctime_ns, before.st_ctime_ns)
        self.assertGreaterEqual(after.st_atime_ns, before.st_atime_ns)
        original = os.fdopen
        class MutatingRead:
            def __init__(self, stream):self.stream = stream
            def __enter__(self):self.stream.__enter__();return self
            def __exit__(self, *args):return self.stream.__exit__(*args)
            def fileno(self):return self.stream.fileno()
            def read(self, size=-1):
                value = self.stream.read();path.write_bytes(b'legitimate new bytes');return value
        with patch('worker_execution.store.os.fdopen', side_effect=lambda *args, **kwargs:MutatingRead(original(*args, **kwargs))):
            with self.assertRaisesRegex(ValueError, 'changed during read'):regular(path)
        self.assertEqual(path.read_bytes(), b'legitimate new bytes')

    def test_source_and_execution_store_are_not_v2_and_do_not_modify_retained_artifact(self):
        legacy_root = self.root/'legacy'
        generation = legacy.materialize(legacy_root, self.contents, self.commit, self.modes, self.types)
        pointer = legacy_root/'codex-tasks/.ap3-current.json'
        before = {p.relative_to(legacy_root).as_posix():p.read_bytes() for p in legacy_root.rglob('*')
                  if p.is_file() and not p.is_symlink()}
        pointer_bytes = pointer.read_bytes()
        self.produce()
        self.assertEqual(legacy.pinned(legacy_root), generation)
        self.assertEqual(pointer.read_bytes(), pointer_bytes)
        after = {p.relative_to(legacy_root).as_posix():p.read_bytes() for p in legacy_root.rglob('*')
                 if p.is_file() and not p.is_symlink()}
        self.assertEqual(after, before)
        self.assertNotEqual((generation/'baloot-autopilot3/prep.sh').read_bytes(), self.contents['baloot-autopilot3/prep.sh'])
        self.assertEqual((self.destination/'baloot-autopilot3/prep.sh').read_bytes(), self.contents['baloot-autopilot3/prep.sh'])
        with self.assertRaises(ValueError):self.produce()
        self.assertEqual(verify_raw(self.destination, self.expected)['source']['generation'], self.source)


class TypedRawLayout(unittest.TestCase):
    def layout(self, links):
        contents = {'baloot-autopilot3/source/file.py':b'unchanged', 'codex-tasks/devtools/tool.py':b'raw'}
        contents.update({name:os.fsencode(target) for name,target in links.items()})
        modes = {n:0o777 if n in links else 0o644 for n in contents}
        types = {n:'symlink' if n in links else 'file' for n in contents}
        return contents, raw_layout(contents, modes, types)

    def test_internal_relative_absolute_chained_file_and_directory_payloads_remain_exact(self):
        links = {'baloot-autopilot3/relative.py':'source/file.py',
                 'baloot-autopilot3/absolute.py':'/home/khalid/work/codex-tasks/devtools/tool.py',
                 'baloot-autopilot3/alias':'source',
                 'baloot-autopilot3/alias-tools':'/home/khalid/work/codex-tasks/devtools',
                 'baloot-autopilot3/dotdot.py':'alias-tools/../devtools/tool.py',
                 'baloot-autopilot3/through.py':'alias/file.py',
                 'baloot-autopilot3/chain.py':'relative.py'}
        contents, rows = self.layout(links)
        for name, target in links.items():
            self.assertEqual(contents[name], os.fsencode(target))
            self.assertEqual(rows[name]['target'], target)
            self.assertEqual(rows[name]['sha256'], digest(os.fsencode(target)))

    def test_link_escapes_cycles_unknown_runtime_and_file_traversal_are_refused(self):
        for target in ('/tmp/live.py', '../../../external.py', 'missing.py', 'source/file.py/child',
                       'source/file.py/../file.py',
                       '/home/khalid/work/baloot-autopilot3/baloot-state/state.json'):
            with self.subTest(target=target), self.assertRaises(ValueError):
                self.layout({'baloot-autopilot3/link.py':target})
        with self.assertRaisesRegex(ValueError, 'cycle'):
            self.layout({'baloot-autopilot3/a':'b', 'baloot-autopilot3/b':'a'})
        with self.assertRaises(ValueError):
            self.layout({'baloot-autopilot3/source':'/tmp/live-directory'})

    def test_mode_type_and_normalized_member_names_are_explicit(self):
        for name, mode, kind in (('baloot-autopilot3/../escape',0o644,'file'),
                                  ('baloot-autopilot3//duplicate',0o644,'file'),
                                  ('baloot-autopilot3/a',0o4644,'file'),
                                  ('baloot-autopilot3/a',0o644,'fifo'),
                                  ('baloot-autopilot3/a',0o644,'symlink')):
            with self.subTest(name=name, mode=mode, kind=kind), self.assertRaises(ValueError):
                raw_layout({name:b'target'}, {name:mode}, {name:kind})


PINNED_ENTRY = '''import json,os,shutil,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import landing
from worker_execution import ExpectedSource,produce_from_landed,verify_raw
from worker_execution import binding
deployment=Path(os.environ['AP3_DEPLOYMENT'])
expected=ExpectedSource(**json.loads(Path(sys.argv[2]).read_bytes()))
generation=(deployment/'current').resolve(strict=True)
assert os.path.samefile(binding.__file__,generation/'baloot-autopilot3/sup/worker_execution/binding.py')
receipt=json.loads((deployment/'receipts'/(generation.name+'.json')).read_bytes())
for name,source in receipt['companion_aliases'].items():
 alias=Path(source);target=generation/'codex-tasks'/name
 assert alias.is_symlink() and alias.resolve()!=target
 assert os.path.samefile(alias,target)
# Demonstrate the genuine lexical trap, without mocking the production checker.
try:landing.verify_active(deployment,expected.commit,allow_sync=True)
except ValueError as error:assert 'companion' in str(error),str(error)
else:raise AssertionError('fixture did not enter the real pinned alias layout')
mode=sys.argv[1];destination=Path(sys.argv[3])
if mode=='good':
 row=produce_from_landed(deployment,destination,expected)
 assert row==verify_raw(destination,expected)
 print('PASS raw pinned actual aliases')
else:
 alias=Path(receipt['companion_aliases']['devtools']);alias.unlink()
 if mode=='wrong-inode':
  foreign=alias.parent/'foreign';shutil.copytree(generation/'codex-tasks/devtools',foreign)
  alias.symlink_to(foreign)
 elif mode=='nonlink':alias.mkdir()
 else:raise AssertionError(mode)
 try:produce_from_landed(deployment,destination,expected)
 except (OSError,ValueError):pass
 else:raise AssertionError('unqualified actual alias accepted')
 assert not destination.exists()
 print('PASS raw pinned refusal '+mode)
'''


class PinnedRawWorkerExecution(unittest.TestCase):
    # Reuse the existing genuine bootstrap fixture, without running any app,
    # installed service, gate, network client or model. All bodies stay inert.
    from sup.tests.test_landing import Landing as _fixture
    setUp = _fixture.setUp
    cleanup = _fixture.cleanup
    git = _fixture.git
    commit = _fixture.commit

    def prepare(self):
        from sup.tests import test_landing as fixture, systemd_landing_smoke as smoke
        _, self.live, self.tools = smoke.prepare_fixture(self)
        pilot = self.stage/'baloot-autopilot3'
        shutil.copytree(SUP, pilot/'sup', dirs_exist_ok=True)
        (pilot/'sup/raw_alias_fixture.py').write_text(PINNED_ENTRY)
        (self.tree/'source.py').write_text('new raw-source fixture\n');self.commit()
        self.head = self.git('rev-parse', 'HEAD')
        env = {k:v for k,v in os.environ.items() if k not in ('AP3_DEPLOYMENT', 'AP3_LANDED_GENERATION')}
        with patch.dict(os.environ, env, clear=True):landing.seal_candidate_identity(self.stage, self.head)
        self.identity = landing.activate(self.stage, fixture.receipt(self.stage), self.deployment,
                                         self.tree, self.base, self.head, sync_queue=self.sync)
        source = json.loads((self.deployment/'generations'/self.identity/'generation.json').read_bytes())
        receipt = self.deployment/'receipts'/(self.identity+'.json')
        self.expected = ExpectedSource(self.head, source['generation'], self.base, self.identity, digest(receipt.read_bytes()))
        self.expected_path = self.root/'expected.json';self.expected_path.write_bytes(encoded(self.expected.record()))
        self.env = dict(os.environ)
        for key in ('PYTHONPATH', 'PYTHONHOME', 'GIT_DIR', 'GIT_WORK_TREE', 'AP3_DEPLOYMENT', 'AP3_LANDED_GENERATION'):
            self.env.pop(key, None)

    def launch(self, mode, destination):
        return subprocess.run([sys.executable, '-B', str(self.live/'sup/run-landed.py'),
            '--deployment', str(self.deployment), '--tooling', str(self.tree/'.git'), '--live', str(self.live),
            'sup/raw_alias_fixture.py', mode, str(self.expected_path), str(destination)],
            env=self.env, capture_output=True, text=True, timeout=90)

    def test_actual_bootstrap_and_run_landed_pinned_namespace_export_the_same_raw_source(self):
        self.prepare()
        outside = produce_from_landed(self.deployment, self.root/'outside', self.expected)
        result = self.launch('good', self.root/'pinned')
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        self.assertIn('PASS raw pinned actual aliases', result.stdout)
        self.assertEqual(outside, verify_raw(self.root/'pinned', self.expected))

    def test_pinned_byte_identical_foreign_inode_and_nonlink_alias_refuse(self):
        self.prepare();alias = self.tools/'devtools';target = alias.readlink()
        for mode in ('wrong-inode', 'nonlink'):
            try:
                result = self.launch(mode, self.root/('refused-'+mode))
                self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
                self.assertIn('PASS raw pinned refusal '+mode, result.stdout)
            finally:
                if alias.is_symlink():alias.unlink()
                elif alias.exists():alias.rmdir()
                alias.symlink_to(target)


if __name__ == '__main__':unittest.main()
