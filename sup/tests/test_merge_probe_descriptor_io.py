"""Hosted real descriptor readers inside the same trusted-worker refusal layer."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
from health_parts import merge_probe_io as boundary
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
        from sup.tests.merge_probe_scope_fixture import CapturedScope
        from scope_production import contract,git_reads
        with tempfile.TemporaryDirectory() as name:
            fixture=CapturedScope(Path(name));provider=fixture.source;copied=fixture.state
            live=git_reads._live
            # Same context ordering as execute(): broker first, then I/O guard.
            with fixture.guarded() as replay:
                result=contract.validate_record(fixture.plan,fixture.row,fixture.record,replay)
                self.assertEqual(result[0]['kind'],'SCOPE_MEASUREMENT')
                with self.assertRaises(ValueError):read_regular(provider.tasks/'unread-outside',1024)
                self.assertIs(git_reads._live,live,'actual Scope reads remain bounded, not mocked')
            self.assertTrue(any(str(copied/'plan-scope-proof-files') in key for key in replay.inputs))
            self.assertFalse((provider.state/'plan-scope-proof-files').exists())
            rows=[json.loads(line) for line in (fixture.workspace/'transport.jsonl').read_text().splitlines()]
            self.assertTrue(any(row['kind']=='scope-git-read' for row in rows))
            self.assertEqual([row['event'] for row in rows if row['kind']=='refused-io'],['os.open'])

    def test_tracked_private_dirfd_cleanup_refuses_foreign_unknown_reused_and_moved_handles(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);workspace=root/'private';workspace.mkdir();source=root/'source';source.mkdir()
            outside=root/'outside';outside.mkdir();(outside/'sentinel').write_bytes(b'foreign unchanged')
            (source/'sentinel').write_bytes(b'source unchanged');(workspace/'sentinel').write_bytes(b'private unchanged')
            foreign=os.open(outside,os.O_RDONLY|os.O_DIRECTORY)
            unknown=os.open(workspace,os.O_RDONLY|os.O_DIRECTORY)
            try:
                with boundary.confined(workspace,source):
                    with tempfile.TemporaryDirectory(dir=workspace) as temp:
                        temporary=Path(temp);(temporary/'nested').mkdir();(temporary/'nested/member').write_bytes(b'proof')
                    self.assertFalse(temporary.exists(),'real symlink-safe rmtree cleanup completed')
                    owned=os.open(workspace,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
                    readonly=os.open(source,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
                    moving=workspace/'moving';moving.mkdir();(moving/'member').write_bytes(b'retained')
                    moved=os.open(moving,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
                    try:
                        os.mkdir('nested',dir_fd=owned)
                        fd=os.open('nested/member',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600,dir_fd=owned)
                        os.close(fd);os.unlink('nested/member',dir_fd=owned);os.rmdir('nested',dir_fd=owned)
                        self.assertFalse((workspace/'nested').exists())
                        for fd,path in ((owned,'../outside/sentinel'),(foreign,'sentinel'),(unknown,'sentinel'),(readonly,'sentinel')):
                            with self.subTest(fd=fd,path=path),self.assertRaises(ValueError):os.unlink(path,dir_fd=fd)
                        os.rename(moving,workspace/'moved')
                        with self.assertRaises(ValueError):os.unlink('member',dir_fd=moved)
                        os.dup2(foreign,owned)
                        with self.assertRaises(ValueError):os.unlink('sentinel',dir_fd=owned)
                    finally:os.close(moved);os.close(readonly);os.close(owned)
            finally:os.close(unknown);os.close(foreign)
            self.assertEqual((outside/'sentinel').read_bytes(),b'foreign unchanged')
            self.assertEqual((source/'sentinel').read_bytes(),b'source unchanged')
            self.assertEqual((workspace/'sentinel').read_bytes(),b'private unchanged')
            self.assertEqual((workspace/'moved/member').read_bytes(),b'retained')


if __name__=='__main__':unittest.main()
