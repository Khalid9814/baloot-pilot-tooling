"""Production sync prerequisites and safe historical bytecode migration."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import py_compile
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
import code_generation as code
from sup.tests import test_audit8_b4_sync as sync_tests
from sup.tests import test_repair12_b4_u3r2 as previous


class ProductionSync(unittest.TestCase):
    def test_worker_bundle_check_without_ci_inputs_accepts_valid_refuses_tampering(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            sync_tests.SyncTests().fixture(root)
            packer=(SUP/'cmdlink-worker.sh').read_text().split("AP3_SYNC_PY=$(cat <<'PY'\n",1)[1].split('\nPY\n)',1)[0]
            env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1')
            for key in ('PILOT_CODEX_INSTALL','PILOT_TEST_HOST_HOME','PILOT_TEST_HOST_CONFIG','GIT_DIR','GIT_WORK_TREE'):
                env.pop(key,None)
            archive=root/'bundle.tar'
            with archive.open('wb') as output:
                packed=subprocess.run([sys.executable,'-B','-c',packer,'pack',str(root/'remote')],env=env,stdout=output,stderr=subprocess.PIPE)
            self.assertEqual(packed.returncode,0,packed.stderr.decode())
            def install():
                return subprocess.run([sys.executable,'-B','-c',packer,'install',str(root/'local'),str(archive)],env=env,capture_output=True,text=True,timeout=120)
            valid=install();self.assertEqual(valid.returncode,0,valid.stdout+valid.stderr)
            pointer=root/'local/codex-tasks/.ap3-current.json';before=pointer.read_bytes()
            # Reseal wire hashes: the kernel-contained dependency/API check must
            # reject incompatible code, beyond transport hash validation.
            import io,tarfile
            with tarfile.open(archive) as tar:rows={m.name:tar.extractfile(m).read() for m in tar}
            name='codex-tasks/devtools/gate_speed.py';rows[name]=b'def area_skip(a): pass\n'
            manifest=json.loads(rows['manifest.json']);manifest[name]['sha256']=hashlib.sha256(rows[name]).hexdigest()
            rows['manifest.json']=json.dumps(manifest).encode()
            with tarfile.open(archive,'w') as tar:
                for name,raw in rows.items():
                    item=tarfile.TarInfo(name);item.size=len(raw);tar.addfile(item,io.BytesIO(raw))
            invalid=install();self.assertNotEqual(invalid.returncode,0)
            self.assertIn('import/API smoke failed',invalid.stderr)
            self.assertEqual(pointer.read_bytes(),before)


class HistoricalCaches(unittest.TestCase):
    def setUp(self):
        self.old_prefix=sys.pycache_prefix
        self.old_write=sys.dont_write_bytecode
        self.environment=patch.dict(os.environ);self.environment.start()
        self.addCleanup(self.environment.stop)
        self.addCleanup(setattr,sys,'pycache_prefix',self.old_prefix)
        self.addCleanup(setattr,sys,'dont_write_bytecode',self.old_write)
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        fixture=previous.HistoricalV1();self.addCleanup(fixture.doCleanups)
        self.dest,self.pointer=fixture.fixture(self.root)
        self.cache=self.dest/'baloot-autopilot3/sup/__pycache__';self.cache.mkdir()
        self.pyc=self.cache/'isolate.cpython-313.pyc';self.pyc.write_bytes(b'old cache');self.pyc.chmod(0o644)

    def test_existing_direct_cache_accepted_without_deleting_bytes(self):
        self.assertEqual(code.pinned(self.root),self.dest)
        self.assertEqual(self.pyc.read_bytes(),b'old cache')
        self.assertTrue(sys.dont_write_bytecode)
        self.assertEqual(sys.pycache_prefix,'/dev/null')
        self.assertEqual(os.environ['PYTHONPYCACHEPREFIX'],'/dev/null')
        self.assertEqual(os.environ['PYTHONDONTWRITEBYTECODE'],'1')

    def test_empty_untracked_cache_directory_refused(self):
        self.pyc.unlink()
        with self.assertRaisesRegex(ValueError,'inventory differs'):code.pinned(self.root)

    def test_executable_cache_refused(self):
        for mode in (0o744,0o654,0o645):
            with self.subTest(mode=oct(mode)):
                self.pyc.chmod(mode)
                with self.assertRaisesRegex(ValueError,'inventory differs'):code.pinned(self.root)

    def test_symlinked_cache_file_refused(self):
        self.pyc.unlink();self.pyc.symlink_to(self.dest/'baloot-autopilot3/sup/isolate.py')
        with self.assertRaisesRegex(ValueError,'inventory differs'):code.pinned(self.root)

    def test_symlinked_cache_directory_refused(self):
        self.pyc.unlink();self.cache.rmdir();self.cache.symlink_to(self.dest/'baloot-autopilot3/sup',target_is_directory=True)
        with self.assertRaisesRegex(ValueError,'inventory differs'):code.pinned(self.root)

    def test_non_pyc_extra_refused(self):
        (self.cache/'payload.py').write_text('print("evil")')
        with self.assertRaisesRegex(ValueError,'inventory differs'):code.pinned(self.root)

    def test_nested_cache_and_cache_outside_source_directory_refused(self):
        (self.cache/'nested').mkdir()
        with self.assertRaisesRegex(ValueError,'inventory differs'):code.pinned(self.root)
        (self.cache/'nested').rmdir()
        other=self.dest/'baloot-autopilot3/__pycache__';other.mkdir();(other/'extra.pyc').write_bytes(b'cache')
        with self.assertRaisesRegex(ValueError,'inventory differs'):code.pinned(self.root)

    def test_tampered_source_still_refused_with_cache(self):
        (self.dest/'baloot-autopilot3/sup/isolate.py').write_text('print("evil")\n')
        with self.assertRaisesRegex(ValueError,'corrupted'):code.pinned(self.root)

    def test_unchecked_hash_cache_cannot_execute_in_parent_or_launcher_children(self):
        # Reseal this TEST-ONLY source fixture. Production pins are unchanged.
        module=self.dest/'baloot-autopilot3/sup/payload.py';module.write_text('VALUE="source"\n')
        entry=self.dest/'baloot-autopilot3/sup/isolate.py'
        entry.write_text('import payload,sys,os\nprint(payload.VALUE,sys.dont_write_bytecode,sys.pycache_prefix)\n')
        shell=self.dest/'baloot-autopilot3/prep.sh'
        shell.write_text('python3 "$(dirname "$0")/sup/isolate.py"\n')
        metadata=json.loads((self.dest/'generation.json').read_text())
        metadata['files']={n:hashlib.sha256((self.dest/n).read_bytes()).hexdigest() for n in (*metadata['files'],'baloot-autopilot3/sup/payload.py')}
        (self.dest/'generation.json').write_text(json.dumps(metadata))
        pin=(self.pointer['commit'],hashlib.sha256(json.dumps(metadata['files'],sort_keys=True).encode()).hexdigest())
        # Authenticated sourceless hash caches are still untrusted executable
        # bytes. Demonstrate that -B alone executes this malicious cache.
        evil=self.root/'evil.py';evil.write_text('VALUE="EVIL"\n')
        old=sys.pycache_prefix;sys.pycache_prefix=None
        try:target=Path(importlib.util.cache_from_source(str(module)))
        finally:sys.pycache_prefix=old
        py_compile.compile(str(evil),cfile=str(target),invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH,doraise=True)
        target.chmod(0o644)
        probe='import sys;sys.path.insert(0,'+repr(str(module.parent))+');import payload;print(payload.VALUE)'
        env=dict(os.environ);env.pop('PYTHONPYCACHEPREFIX',None)
        baseline=subprocess.run([sys.executable,'-B','-c',probe],env=env,capture_output=True,text=True)
        self.assertEqual(baseline.stdout.strip(),'EVIL')
        helper=self.root/'launcher.py'
        source=(SUP/'code_generation.py').read_text().replace("if __name__=='__main__':",'HISTORICAL_V1['+repr(self.dest.name)+']='+repr(pin)+"\nif __name__=='__main__':")
        helper.write_text(source)
        env['PYTHONPATH']=str(SUP)
        with patch.dict(code.HISTORICAL_V1,{self.dest.name:pin}):
            code.pinned(self.root)
            spec=importlib.util.spec_from_file_location('safe_payload',module)
            loaded=importlib.util.module_from_spec(spec);spec.loader.exec_module(loaded)
            self.assertEqual(loaded.VALUE,'source')
            for name in ('sup/isolate.py','prep.sh'):
                with self.subTest(entry=name):
                    result=subprocess.run([sys.executable,'-B',str(helper),str(self.root),name],env=env,capture_output=True,text=True)
                    self.assertEqual(result.returncode,0,result.stderr)
                    self.assertEqual(result.stdout.strip(),'source True /dev/null')
        self.assertEqual(sorted(p.name for p in self.cache.iterdir()),sorted([self.pyc.name,target.name]))

    def test_ignored_cache_cannot_be_selected_as_a_launcher_entry(self):
        self.pyc.write_bytes(b'echo EVIL\n')
        helper=self.root/'launcher.py'
        pin=code.HISTORICAL_V1[self.dest.name]
        source=(SUP/'code_generation.py').read_text().replace("if __name__=='__main__':",'HISTORICAL_V1['+repr(self.dest.name)+']='+repr(pin)+"\nif __name__=='__main__':")
        helper.write_text(source)
        env=dict(os.environ,PYTHONPATH=str(SUP))
        result=subprocess.run([sys.executable,'-B',str(helper),str(self.root),'sup/__pycache__/'+self.pyc.name],env=env,capture_output=True,text=True)
        self.assertNotEqual(result.returncode,0)
        self.assertNotIn('EVIL',result.stdout)
        self.assertIn('invalid worker generation entry',result.stderr)

    def test_worker_prefix_suppresses_bytecode_writes_for_children(self):
        prefix=(SUP/'cmdlink-worker.sh').read_text().split('d=/home/khalid/work/codex-tasks',1)[0]
        result=subprocess.run(['bash','-c',prefix+'python3 -c \'import sys; print(sys.dont_write_bytecode)\''],env={},capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.strip(),'True')


if __name__=='__main__':unittest.main()
