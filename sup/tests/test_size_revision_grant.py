"""A candidate cmdlink successor needs a matching grant in the trusted tree."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from sup.checks.size_inventory import check_tools


class SizeRevisionGrant(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/'candidate'
        self.tools=Path(self.temp.name)/'tools'
        worker=self.root/'sup/cmdlink-worker.sh'
        worker.parent.mkdir(parents=True)
        worker.write_bytes(b'worker')
        target=self.tools/'sknana-tools/cmdlink.sh'
        target.parent.mkdir(parents=True)
        self.original=b'historical cmdlink\n'
        self.output=b'revised cmdlink\n'
        self.digest=lambda raw:hashlib.sha256(raw).hexdigest()
        self.certificate=json.dumps({'parent_blob':'a'*40,
                                     'parent_sha256':self.digest(self.original)}).encode()
        self.repository=Path(self.temp.name)/'trusted'
        self.repository.mkdir()
        self.ident='successor-1'
        self.row={'id':self.ident,'target':'sknana-tools/cmdlink.sh',
                  'from_sha256':self.digest(self.original),'to_sha256':self.digest(self.output),
                  'reason':'Reviewed worker output change','parent_row':None}
        self.candidate_rows={'version':1,'revisions':[self.row]}
        self.revision_path=self.root/'sup/checks/size-revisions.json'
        self.revision_path.parent.mkdir(parents=True)
        self.revision_path.write_text(json.dumps(self.candidate_rows))
        self.grant={'version':1,'parent_row':None,'from_sha256':self.row['from_sha256'],
                    'target':self.row['target'],'successor_id':self.ident,
                    'to_sha256':self.row['to_sha256']}
        self._git('init','-q')
        revisions=self.repository/'sup/checks/size-revisions.json'
        revisions.parent.mkdir(parents=True)
        revisions.write_text(json.dumps({'version':1,'revisions':[]}))
        self._git('add','-A')
        self._install_grant(self.grant)
        self.base=self._commit()

    def _git(self,*args):
        return subprocess.check_output(['git','-C',str(self.repository),*args])

    def _install_grant(self,grant,filename=None):
        path=self.repository/(filename or ('docs/rules/size-chain-grants/'+self.ident+'.json'))
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(grant))
        self._git('add','-A')

    def _commit(self):
        subprocess.run(['git','-C',str(self.repository),'-c','user.name=Test',
                        '-c','user.email=test@example.invalid','commit','--allow-empty',
                        '-qm','fixture'],check=True)
        return self._git('rev-parse','HEAD').decode().strip()

    def inspect(self,output=None):
        target=self.tools/'sknana-tools/cmdlink.sh'
        target.write_bytes(output or self.output)
        def read(root,name):
            path=Path(root)/name
            return path.read_bytes() if path.is_file() else None
        def git(root,*args):
            if args[:2]==('cat-file','blob'):
                return self.original
            if args[0]=='show' and args[1].endswith(':sup/cmdlink/extraction.json'):
                return self.certificate
            return subprocess.check_output(['git','-C',str(root),*args])
        with patch('cmdlink.source.read_cmdlink',return_value=(output or self.output).decode()):
            return check_tools(self.root,self.tools,self.repository,self.base,
                git,
                read,{},lambda raw:len(raw.splitlines()),262144,trusted_base=self.base)

    def test_matching_trusted_grant_accepts_exact_successor(self):
        result=self.inspect()
        self.assertEqual(result['sha256'],self.digest(self.output))

    def test_missing_trusted_grant_refuses_candidate_successor(self):
        self._git('rm','-q','docs/rules/size-chain-grants/'+self.ident+'.json')
        self.base=self._commit()
        with self.assertRaisesRegex(ValueError,'generated cmdlink differs from trusted standalone exception'):
            self.inspect()

    def test_grant_with_mismatched_field_refuses(self):
        grant=dict(self.grant,to_sha256='0'*64)
        self._install_grant(grant)
        self.base=self._commit()
        with self.assertRaisesRegex(ValueError,'generated cmdlink differs from trusted standalone exception'):
            self.inspect()

    def test_candidate_digest_must_match_recomputed_output(self):
        with self.assertRaisesRegex(ValueError,'candidate size revision successor does not bind generated cmdlink'):
            self.inspect(b'other bytes\n')

    def test_multiple_candidate_successors_refuse(self):
        self.candidate_rows['revisions'].append(dict(self.row,id='second'))
        self.revision_path.write_text(json.dumps(self.candidate_rows))
        with self.assertRaisesRegex(ValueError,'candidate size revision successor count invalid'):
            self.inspect()

    def test_candidate_duplicate_key_refuses_before_schema(self):
        self.revision_path.write_text('{"version":1,"version":2,"revisions":[]}')
        with self.assertRaisesRegex(ValueError,'duplicate JSON key: version'):
            self.inspect()

    def test_unsafe_successor_id_refuses(self):
        self.candidate_rows['revisions'][0]['id']='../grant'
        self.revision_path.write_text(json.dumps(self.candidate_rows))
        with self.assertRaisesRegex(ValueError,'invalid candidate size revision successor'):
            self.inspect()

    def test_candidate_revision_size_cap_is_enforced(self):
        self.revision_path.write_bytes(b' '*65537)
        with self.assertRaisesRegex(ValueError,'candidate size revisions unavailable'):
            self.inspect()

    def test_candidate_size_boundary_and_path_types(self):
        payload=json.dumps(self.candidate_rows).encode()
        self.revision_path.write_bytes(payload+b' '*(65536-len(payload)))
        self.assertEqual(self.inspect()['sha256'],self.digest(self.output))
        self.revision_path.unlink()
        self.revision_path.symlink_to(self.root/'missing')
        with self.assertRaisesRegex(ValueError,'candidate size revisions unavailable'):
            self.inspect()

    def test_candidate_malformed_shape_and_changed_prefix_refuse(self):
        self.revision_path.write_text('[]')
        with self.assertRaisesRegex(ValueError,'malformed candidate size revisions'):
            self.inspect()
        trusted_row=dict(self.row,id='trusted',to_sha256=self.digest(b'intermediate'))
        revisions=self.repository/'sup/checks/size-revisions.json'
        revisions.write_text(json.dumps({'version':1,'revisions':[trusted_row]}))
        self._install_grant(self.grant)
        self._git('add','-A')
        self.base=self._commit()
        self.revision_path.write_text(json.dumps(self.candidate_rows))
        with self.assertRaisesRegex(ValueError,'candidate size revisions differ from trusted prefix'):
            self.inspect()

    def test_grant_exact_byte_cap_and_executable_regular_file(self):
        payload=json.dumps(self.grant).encode()
        grant_path=self.repository/'docs/rules/size-chain-grants'/f'{self.ident}.json'
        grant_path.write_bytes(payload+b' '*(8192-len(payload)))
        grant_path.chmod(0o755)
        self._git('add','-A')
        self.base=self._commit()
        self.assertEqual(self.inspect()['sha256'],self.digest(self.output))
        grant_path.write_bytes(payload+b' '*(8193-len(payload)))
        self._git('add','-A')
        self.base=self._commit()
        with self.assertRaisesRegex(ValueError,'generated cmdlink differs from trusted standalone exception'):
            self.inspect()

    def test_certificate_only_base_does_not_read_candidate_or_grant(self):
        revisions=self.repository/'sup/checks/size-revisions.json'
        revisions.unlink(missing_ok=True)
        self._git('add','-A')
        self.base=self._commit()
        with self.assertRaisesRegex(ValueError,'generated cmdlink differs from trusted standalone exception'):
            self.inspect()


if __name__=='__main__':
    unittest.main()
