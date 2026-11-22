"""Worker distribution stays standalone and byte-identical after source splitting."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from sup.checks.size_inventory import size_revision_head
from sup.cmdlink.source import read_cmdlink

ROOT=Path(os.environ.get('PILOT_TREE',Path(__file__).resolve().parents[2])).resolve()


class CmdlinkExtraction(unittest.TestCase):
    def assert_bundle_is_trusted(self,bundle,record,candidate_root):
        output_sha=hashlib.sha256(bundle).hexdigest()
        if output_sha==record['parent_sha256']:
            return
        repository=candidate_root if (candidate_root/'.git').exists() else None
        if repository is None:
            source=os.environ.get('PILOT_SIZE_GIT_ROOT')
            if source:repository=Path(source).resolve()
        if repository is None or not repository.is_dir():
            self.fail('changed cmdlink bundle requires a Git repository; none is available from ROOT or PILOT_SIZE_GIT_ROOT')
        git_dir=subprocess.run(['git','rev-parse','--git-dir'],cwd=repository,
            capture_output=True,text=True)
        if git_dir.returncode:
            self.fail('changed cmdlink bundle requires a Git repository at ROOT or PILOT_SIZE_GIT_ROOT')
        base=os.environ.get('TRUSTED_PR_BASE')
        if not base:
            merge_base=subprocess.run(['git','merge-base','origin/main','HEAD'],cwd=repository,
                capture_output=True,text=True)
            if merge_base.returncode==0:base=merge_base.stdout.strip()
        if not base:
            self.fail('changed cmdlink bundle requires TRUSTED_PR_BASE or an origin/main merge-base')
        try:
            tree_entry=subprocess.run(['git','ls-tree','-z',base,'--','sup/checks/size-revisions.json'],
                cwd=repository,check=True,capture_output=True).stdout
            head=None
            if tree_entry:
                metadata,name=tree_entry.rstrip(b'\0').split(b'\t',1)
                mode,kind,_blob=metadata.decode().split()
                self.assertEqual(name.decode(),'sup/checks/size-revisions.json')
                self.assertIn((mode,kind),{('100644','blob'),('100755','blob')})
                revisions=subprocess.run(['git','show',base+':sup/checks/size-revisions.json'],
                    cwd=repository,check=True,capture_output=True).stdout
                head=size_revision_head(revisions,record['parent_sha256'])
        except (OSError,subprocess.SubprocessError,ValueError) as error:
            self.fail('could not validate cmdlink revision chain at trusted base '+base+': '+str(error))
        self.assertIn(output_sha,{record['parent_sha256'],head},
                      'changed cmdlink bundle is absent from the trusted-base revision chain')

    def test_current_bundle_reconstructs_original_worker_bytes(self):
        record=json.loads((ROOT/'sup/cmdlink/extraction.json').read_bytes())
        entry=ROOT/'sup/cmdlink-worker.sh'
        self.assertEqual(hashlib.sha256(entry.read_bytes()).hexdigest(),record['entry_sha256'])
        bundle=read_cmdlink(entry).encode()
        self.assertEqual(hashlib.sha256(bundle).hexdigest(),
                         'be6bb87795a89d1aa12db2ffb9e89dfc6d8ebf41066955fc00f921c480403c67')
        self.assert_bundle_is_trusted(bundle,record,ROOT)
        self.assertNotIn(b'# BEGIN cmdlink sync payload',bundle)

    def test_git_free_copy_accepts_historical_bundle_without_git(self):
        with tempfile.TemporaryDirectory() as tmp:
            candidate=Path(tmp)/'candidate';(candidate/'sup').mkdir(parents=True)
            bundle=b'fixture historical cmdlink worker\n'
            record_path=candidate/'sup/cmdlink-extraction.json'
            record_path.write_text(json.dumps({'parent_sha256':hashlib.sha256(bundle).hexdigest()}))
            record=json.loads(record_path.read_bytes())
            with patch.dict(os.environ,{'PILOT_SIZE_GIT_ROOT':'','TRUSTED_PR_BASE':''}):
                self.assert_bundle_is_trusted(bundle,record,candidate)

    def test_changed_bundle_without_trusted_base_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            repository=Path(tmp)/'source';repository.mkdir()
            subprocess.run(['git','init','-q'],cwd=repository,check=True)
            subprocess.run(['git','-c','user.name=Test','-c','user.email=test@example.invalid',
                            'commit','--allow-empty','-qm','fixture'],cwd=repository,check=True)
            record={'parent_sha256':hashlib.sha256(b'historical').hexdigest()}
            with patch.dict(os.environ,{'PILOT_SIZE_GIT_ROOT':str(repository),'TRUSTED_PR_BASE':''}):
                with self.assertRaisesRegex(AssertionError,'requires TRUSTED_PR_BASE or an origin/main merge-base'):
                    self.assert_bundle_is_trusted(b'changed',record,Path(tmp)/'git-free-candidate')

    def test_changed_bundle_with_trusted_base_chain_head_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            repository=Path(tmp)/'source';revisions=repository/'sup/checks/size-revisions.json'
            revisions.parent.mkdir(parents=True)
            original=b'historical';changed=b'changed'
            parent_sha=hashlib.sha256(original).hexdigest()
            changed_sha=hashlib.sha256(changed).hexdigest()
            revisions.write_text(json.dumps({'version':1,'revisions':[dict(id='r1',
                target='sknana-tools/cmdlink.sh',from_sha256=parent_sha,to_sha256=changed_sha,
                reason='Reviewed worker output update',parent_row=None)]}))
            subprocess.run(['git','init','-q'],cwd=repository,check=True)
            subprocess.run(['git','add','sup/checks/size-revisions.json'],cwd=repository,check=True)
            subprocess.run(['git','-c','user.name=Test','-c','user.email=test@example.invalid',
                            'commit','-qm','trusted revision fixture'],cwd=repository,check=True)
            base=subprocess.run(['git','rev-parse','HEAD'],cwd=repository,check=True,
                                capture_output=True,text=True).stdout.strip()
            with patch.dict(os.environ,{'PILOT_SIZE_GIT_ROOT':str(repository),'TRUSTED_PR_BASE':base}):
                self.assert_bundle_is_trusted(changed,{'parent_sha256':parent_sha},Path(tmp)/'candidate')

    def test_changed_bundle_absent_from_trusted_base_chain_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            repository=Path(tmp)/'source';revisions=repository/'sup/checks/size-revisions.json'
            revisions.parent.mkdir(parents=True)
            original=b'historical';changed=b'changed';unrecorded=b'unrecorded'
            parent_sha=hashlib.sha256(original).hexdigest()
            changed_sha=hashlib.sha256(changed).hexdigest()
            revisions.write_text(json.dumps({'version':1,'revisions':[dict(id='r1',
                target='sknana-tools/cmdlink.sh',from_sha256=parent_sha,to_sha256=changed_sha,
                reason='Reviewed worker output update',parent_row=None)]}))
            subprocess.run(['git','init','-q'],cwd=repository,check=True)
            subprocess.run(['git','add','sup/checks/size-revisions.json'],cwd=repository,check=True)
            subprocess.run(['git','-c','user.name=Test','-c','user.email=test@example.invalid',
                            'commit','-qm','trusted revision fixture'],cwd=repository,check=True)
            base=subprocess.run(['git','rev-parse','HEAD'],cwd=repository,check=True,
                                capture_output=True,text=True).stdout.strip()
            with patch.dict(os.environ,{'PILOT_SIZE_GIT_ROOT':str(repository),'TRUSTED_PR_BASE':base}):
                with self.assertRaisesRegex(AssertionError,'absent from the trusted-base revision chain'):
                    self.assert_bundle_is_trusted(unrecorded,{'parent_sha256':parent_sha},Path(tmp)/'candidate')

    def test_missing_or_changed_declared_payload_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);entry=root/'cmdlink-worker.sh'
            shutil.copy2(ROOT/'sup/cmdlink-worker.sh',entry)
            with self.assertRaises(FileNotFoundError):read_cmdlink(entry)
            shutil.copytree(ROOT/'sup/cmdlink',root/'cmdlink')
            payload=root/'cmdlink/sync-payload.sh'
            payload.write_text(payload.read_text()+'# changed\n')
            with self.assertRaisesRegex(ValueError,'digest or wiring'):read_cmdlink(entry)

    def test_assembled_worker_needs_no_local_module_for_transport(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'cmdlink.sh';expected=read_cmdlink(ROOT/'sup/cmdlink-worker.sh')
            path.write_text(expected)
            self.assertEqual(read_cmdlink(path),expected)
