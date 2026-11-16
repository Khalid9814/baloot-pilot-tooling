"""Hosted real descriptor readers inside the same trusted-worker refusal layer."""
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
from health_parts import merge_probe_io as boundary,merge_probe_snapshot as snapshot
from health_parts import merge_probe_transport as transport
from scope_production.storage import read_regular


class DescriptorBoundary(unittest.TestCase):
    def test_live_source_reader_bounds_bytes_and_refuses_nonphysical_inputs(self):
        from health_parts import merge_probe_context as context
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);good=root/'good';good.write_bytes(b'a'*128)
            large=root/'large';large.write_bytes(b'b'*129)
            fifo=root/'fifo';os.mkfifo(fifo)
            alias=root/'alias';alias.symlink_to(good)
            directory=root/'linked-root';directory.symlink_to(root,target_is_directory=True)
            with patch.object(context,'READ_LIMIT',128):
                self.assertEqual(context.regular(good),b'a'*128)
                for path in (large,fifo,alias,directory/'good'):
                    with self.subTest(path=path),self.assertRaises((ValueError,OSError)):
                        context.regular(path)
            self.assertEqual(good.read_bytes(),b'a'*128)
            self.assertEqual(large.read_bytes(),b'b'*129)
            self.assertTrue(fifo.exists());self.assertTrue(alias.is_symlink())

    def test_root_traversal_is_not_root_read_or_listing_authority_and_reuse_refuses(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);workspace=root/'private';workspace.mkdir();source=root/'source';source.mkdir()
            outside=root/'outside';outside.write_bytes(b'private outside sentinel')
            inside=workspace/'inside';inside.write_bytes(b'allowed')
            outside_fd=os.open(outside,os.O_RDONLY);outside_dir=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
            try:
                with boundary.confined(workspace,source):
                    self.assertEqual(read_regular(inside,128),b'allowed')
                    with self.assertRaises(ValueError):read_regular(outside,128)
                    with self.assertRaises(ValueError):outside.read_bytes()
                    with self.assertRaises(ValueError):os.fdopen(outside_fd,'rb',closefd=False)
                    root_fd=os.open('/',os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
                    try:
                        for path in ('/',root_fd,str(root)):
                            with self.subTest(path=path),self.assertRaises(ValueError):os.listdir(path)
                            with self.subTest(path=path),self.assertRaises(ValueError):os.scandir(path)
                        with self.assertRaises(ValueError):os.open(str(outside).lstrip('/'),os.O_RDONLY,dir_fd=root_fd)
                    finally:os.close(root_fd)
                    valid_fd=os.open(workspace,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
                    os.dup2(outside_dir,valid_fd)
                    try:
                        with self.assertRaises(ValueError):os.open('outside',os.O_RDONLY,dir_fd=valid_fd)
                        with self.assertRaises(ValueError):os.listdir(valid_fd)
                    finally:os.close(valid_fd)
                    with self.assertRaises(ValueError):os.open(outside,os.O_WRONLY|os.O_TRUNC)
                    with self.assertRaises(ValueError):os.mkdir('forbidden',dir_fd=outside_dir)
                    with self.assertRaises(ValueError):os.unlink('outside',dir_fd=outside_dir)
                    self.assertEqual(read_regular(inside,128),b'allowed','refusals do not create blanket access')
            finally:os.close(outside_fd);os.close(outside_dir)
            self.assertEqual(outside.read_bytes(),b'private outside sentinel');self.assertFalse((root/'forbidden').exists())
            self.assertTrue(all(row['kind']=='refused-io' for row in map(json.loads,(workspace/'transport.jsonl').read_text().splitlines())))

    def test_actual_sealed_scope_consumer_under_capture_guard_and_descriptor_policy(self):
        from sup.tests import scope_contract_fixture as sources,scope_proof_records_fixture as proofs
        from scope_production import contract
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);provider=sources.Provider(root)
            plan,row,record,_=proofs.record(provider)
            workspace=root/'private';workspace.mkdir();(workspace/'tmp').mkdir();(workspace/'repo').mkdir()
            copied=workspace/'state';snapshot.inventory(provider.state,copied,state=True)
            replay=copy.copy(provider);replay.state=copied
            replay.inputs={key:value for key,value in provider.inputs.items() if str(provider.state) not in key}
            shutil.rmtree(provider.state/'plan-scope-artifacts');shutil.rmtree(provider.state/'plan-scope-proof-files')
            binding=dict(pr=7,head='a'*40,product_base='b'*40)
            # Same context ordering as execute(): broker first, then I/O guard.
            with (patch.object(subprocess,'Popen',side_effect=AssertionError('sealed proof must not start any child')) as child,
                 patch.object(tempfile,'tempdir',str(workspace/'tmp')),
                 transport.guarded(workspace,SUP,workspace/'repo',binding),boundary.confined(workspace,SUP.parent)):
                result=contract.validate_record(plan,row,record,replay)
                self.assertEqual(result[0]['kind'],'SCOPE_MEASUREMENT')
                with self.assertRaises(ValueError):read_regular(provider.tasks/'unread-outside',1024)
                child.assert_not_called()
            self.assertTrue(any(str(copied/'plan-scope-proof-files') in key for key in replay.inputs))
            self.assertFalse((provider.state/'plan-scope-proof-files').exists())


if __name__=='__main__':unittest.main()
