"""F09: mutable metadata cannot certify different bytes as the old generation."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import code_generation as code


class GenerationContentIdentity(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.contents={'baloot-autopilot3/prep.sh':b'echo /home/khalid/work/baloot-autopilot3/sup/source.py\n',
                       'baloot-autopilot3/sup/source.py':b'VALUE=1\n'}
        self.gen=code.materialize(self.root,self.contents,'a'*40)
        self.metadata=self.gen/'generation.json';self.pointer=self.root/'codex-tasks/.ap3-current.json'

    def replace_bytes(self,path,raw):
        mode=path.stat().st_mode&0o777
        path.chmod(mode|0o200);path.write_bytes(raw);path.chmod(mode)

    def reseal_pointer(self):
        row=json.loads(self.pointer.read_text());row['manifest_sha256']=hashlib.sha256(self.metadata.read_bytes()).hexdigest()
        self.pointer.write_text(json.dumps(row))

    def test_original_generation_and_path_transformation_verify(self):
        self.assertEqual(code.pinned(self.root),self.gen)
        self.assertIn(str(self.gen).encode(),(self.gen/'baloot-autopilot3/prep.sh').read_bytes())
        self.assertEqual(code.materialize(self.root,self.contents,'a'*40),self.gen)

    def test_file_manifest_and_pointer_reseal_cannot_keep_old_generation(self):
        name='baloot-autopilot3/sup/source.py';self.replace_bytes(self.gen/name,b'VALUE=2\n')
        row=json.loads(self.metadata.read_text());row['source'][name]=hashlib.sha256(b'VALUE=2\n').hexdigest()
        self.replace_bytes(self.metadata,json.dumps(row).encode());self.reseal_pointer()
        with self.assertRaisesRegex(ValueError,'source identity differs'):code.pinned(self.root)

    def test_transformed_source_tampering_cannot_hide_behind_originals(self):
        self.replace_bytes(self.gen/'baloot-autopilot3/prep.sh',b'echo tampered\n')
        self.reseal_pointer()
        with self.assertRaisesRegex(ValueError,'inventory differs'):code.pinned(self.root)

    def test_extra_source_mode_change_or_runtime_redirect_is_rejected(self):
        for mutation in ('extra','mode','runtime'):
            with tempfile.TemporaryDirectory() as td,self.subTest(mutation=mutation):
                root=Path(td);gen=code.materialize(root,self.contents,'a'*40)
                (gen/'baloot-autopilot3').chmod(0o755)
                if mutation=='extra':(gen/'baloot-autopilot3/extra.py').write_text('untracked')
                elif mutation=='mode':(gen/'baloot-autopilot3/prep.sh').chmod(0o777)
                else:
                    p=gen/'baloot-autopilot3/baloot-state';p.unlink();p.symlink_to(root/'foreign')
                (gen/'baloot-autopilot3').chmod(0o555)
                with self.assertRaisesRegex(ValueError,'inventory differs'):code.pinned(root)

    def test_legacy_manifest_is_not_implicitly_trusted(self):
        self.replace_bytes(self.metadata,json.dumps(dict(generation=self.gen.name,commit='a'*40,files={},links={})).encode())
        row=json.loads(self.pointer.read_text());row.pop('manifest_sha256');self.pointer.write_text(json.dumps(row))
        with self.assertRaisesRegex(ValueError,'legacy generation'):code.pinned(self.root)

    def test_failed_reinstall_preserves_current_pointer(self):
        before=self.pointer.read_bytes();self.replace_bytes(self.gen/'baloot-autopilot3/sup/source.py',b'tamper')
        with self.assertRaises(ValueError):code.materialize(self.root,self.contents,'a'*40)
        self.assertEqual(self.pointer.read_bytes(),before)

    def test_unsafe_source_member_does_not_escape_generation(self):
        for name in ('../escaped.py','/tmp/escaped.py','baloot-autopilot3/../escaped.py'):
            with self.subTest(name=name),self.assertRaises(ValueError):code.materialize(self.root,{name:b'bad'},'b'*40)


if __name__=='__main__':unittest.main()
