"""Meaningful boundaries of the frozen migration size policy."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from sup.checks.size_guard import count, validate_debt, check, ANCHOR, BOOTSTRAP_BASE
from sup.tests.support.size_policy import policy_parent


class SizeGuard(unittest.TestCase):
    def test_separate_git_root_with_unshipped_tracked_paths(self):
        source = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as temp:
            repository = Path(temp)/'git'
            repository.mkdir()
            inputs = policy_parent(repository, source)
            for name in ('runtime.json', 'omitted.py', 'unshipped/old.sh', 'present.sh'):
                path = repository/name
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(b'x\n'*601)
            subprocess.run(['git', '-C', str(repository), 'add', '.'], check=True)
            candidate = Path(temp)/'generation'
            shutil.copytree(repository, candidate, ignore=shutil.ignore_patterns('.git'))
            for name in ('runtime.json', 'omitted.py', 'unshipped/old.sh'):
                (candidate/name).unlink()
            (candidate/'unshipped').rmdir()

            def errors():
                return check(candidate, inputs['TRUSTED_PR_BASE'], git_root=repository)[0]

            # A missing tracked script or runtime artifact is not shipped; the
            # oversized script still present in the candidate must be refused.
            self.assertEqual(errors(), ['present.sh: 601 > 600'])
            (candidate/'present.sh').write_bytes(b'x\n'*600)
            self.assertEqual(errors(), [])
            # Presence is decided from candidate bytes, never source Git bytes.
            (candidate/'omitted.py').write_bytes(b'x\n'*601)
            self.assertEqual(errors(), ['omitted.py: 601 > 600'])

    def test_separate_candidate_read_failures_are_not_absence(self):
        from unittest.mock import patch
        source = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as temp:
            repository = Path(temp)/'git'
            repository.mkdir()
            inputs = policy_parent(repository, source)
            (repository/'file.py').write_text('pass\n')
            (repository/'parent').mkdir()
            (repository/'parent/file.py').write_text('pass\n')
            (repository/'artifact.json').write_text('{}\n')
            subprocess.run(['git', '-C', str(repository), 'add', '.'], check=True)
            candidate = Path(temp)/'generation'
            shutil.copytree(repository, candidate, ignore=shutil.ignore_patterns('.git'))
            path = candidate/'file.py'

            def refused(message):
                errors, _ = check(candidate, inputs['TRUSTED_PR_BASE'], git_root=repository)
                self.assertTrue(any(message in error for error in errors), errors)

            path.chmod(0)
            try:
                refused('unreadable')
            finally:
                path.chmod(0o644)
            path.write_bytes(b'\xff\n')
            refused('decode')
            path.unlink()
            for target in ('parent/file.py', 'missing-target'):
                path.symlink_to(target)
                refused('non-regular')
                path.unlink()
            path.mkdir()
            refused('non-regular')
            path.rmdir()
            path.write_text('pass\n')
            # EACCES and a read-time ENOENT both remain errors, even after a
            # successful lstat. Only lookup-time ENOENT means unshipped.
            original = Path.read_bytes
            for error in (PermissionError(13, 'denied'), FileNotFoundError(2, 'read race')):
                def read_bytes(current, failure=error):
                    if current == path:
                        raise failure
                    return original(current)
                with patch.object(Path, 'read_bytes', read_bytes):
                    refused(str(error))
            shutil.rmtree(candidate/'parent')
            (candidate/'parent').symlink_to('missing-directory')
            refused('symlink parent')
            (candidate/'artifact.json').unlink()
            (candidate/'artifact.json').symlink_to('missing-runtime')
            refused('artifact.json: non-regular')

    def test_guard_on_real_candidate_tree(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as temp:
            fixture = Path(temp)
            inputs = policy_parent(fixture, root, real_tree=True)
            result = subprocess.run(['python3', '-B', str(root/'sup/checks/size_guard.py'),
                                     '--root', str(root), '--git-root', str(fixture),
                                     '--base', inputs['TRUSTED_PR_BASE']],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_bootstrap_is_explicit_and_bound_to_pre_policy_commits(self):
        root = Path(__file__).resolve().parents[2]
        repository = Path(os.environ.get('PILOT_SIZE_GIT_ROOT', root))
        for base in (ANCHOR, BOOTSTRAP_BASE):
            with self.subTest(base=base):
                # Historical Python/shell migration cannot authorize the new
                # S12 evidence exceptions from a different trusted base.
                with self.assertRaisesRegex(ValueError,'text debt not frozen'):
                    check(root, base, migration=True, git_root=repository)
                with self.assertRaisesRegex(ValueError, 'requires --migration'):
                    check(root, base, git_root=repository)
        with tempfile.TemporaryDirectory() as temp:
            fixture = Path(temp)
            inputs = policy_parent(fixture, root, real_tree=True)
            with self.assertRaisesRegex(ValueError, 'restricted'):
                check(root, inputs['TRUSTED_PR_BASE'], migration=True, git_root=fixture)
        for base in (None, 'HEAD', 'f'*40):
            with self.subTest(base=base), self.assertRaises(ValueError):
                check(root, base, migration=True, git_root=repository)

    def test_anchor_and_omitted_base_require_explicit_migration(self):
        for base in (None, ANCHOR, BOOTSTRAP_BASE):
            with self.subTest(base=base), self.assertRaisesRegex(ValueError, 'trusted parent'):
                check(Path('.'), base)
        root = Path(__file__).resolve().parents[2]
        result = subprocess.run(['python3', '-B', str(root/'sup/checks/size_guard.py')],
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('trusted parent', result.stderr)

    def test_physical_lines_including_final_unterminated_line(self):
        self.assertEqual(count(b''), 0)
        self.assertEqual(count(b'x\n'*600), 600)
        self.assertEqual(count(b'x\n'*600+b'x'), 601)
        self.assertEqual(count(b'x\n'*599+b'x'), 600)

    def test_frozen_blob_count_and_no_self_admission(self):
        anchor={'old.sh':dict(blob='a'*40, count=700)}
        row=dict(path='old.sh',base_blob='a'*40,count=700)
        validate_debt([row], anchor, [row])
        for debt in ([dict(row,count=701)], [dict(row,base_blob='b'*40)],
                     [dict(row,path='new.sh')], [row,row]):
            with self.subTest(debt=debt), self.assertRaises(ValueError):
                validate_debt(debt, anchor, [row])
        with self.assertRaises(ValueError):
            validate_debt([row], anchor, [])  # retired debt cannot return

    def test_tracked_whitespace_names_vendor_exception_and_symlinks(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            def git(*args):
                return subprocess.check_output(['git','-C',str(root),*args])
            git('init','-q')
            (root/'sup/checks').mkdir(parents=True)
            (root/'sup/checks/size-debt.json').write_text('[]\n')
            (root/'sup/checks/other-text-debt.json').write_text('{"version":2,"byte_limit":262144,"exceptions":[]}\n')
            (root/'a space\nand newline.sh').write_bytes(b'x\n'*601)
            (root/'companion').mkdir()
            (root/'companion/vendor.sh').write_bytes(b'x\n'*900)
            (root/'link.py').symlink_to('companion/vendor.sh')
            for name in ('extensionless', 'script.pl'):
                (root/name).write_bytes(b'#!/usr/bin/env perl\n' + b'x\n'*600)
            git('add','.')
            # Base inspection is supplied from an immutable fixture inventory.
            from unittest.mock import patch
            with patch('sup.checks.size_guard.base_inventory',return_value={}):
                errors,report=check(root,ANCHOR,migration=True)
            self.assertEqual(len(errors),5)
            self.assertTrue(any('601 > 600' in error for error in errors))
            self.assertTrue(any('non-regular' in error for error in errors))
            self.assertTrue(any('missing sealed vendor manifest' in error for error in errors))
            for name in ('extensionless','script.pl'):
                self.assertIn(name+': 601 > 600',errors)
            self.assertEqual({r['path'] for r in report}, {'extensionless', 'script.pl'})

    def test_debt_only_shrinks_and_retires_at_600(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            (root/'sup/checks').mkdir(parents=True)
            row=dict(path='old.sh',base_blob='a'*40,count=700)
            (root/'sup/checks/size-debt.json').write_text(json.dumps([row]))
            (root/'sup/checks/other-text-debt.json').write_text('{"version":2,"byte_limit":262144,"exceptions":[]}\n')
            anchor={'old.sh':dict(blob='a'*40,count=700)}
            prior={'old.sh':dict(blob='b'*40,count=650), 'sup/checks/size-debt.json':dict(blob='c'*40,count=1)}
            def fake_git(root,*args):
                if args[0]=='ls-files':return b'old.sh\0'
                if args[0]=='show':return json.dumps([row]).encode()
                raise AssertionError(args)
            for size,blocked in ((651,True),(650,False),(601,False),(600,True)):
                (root/'old.sh').write_bytes(b'x\n'*size)
                with self.subTest(size=size), patch('sup.checks.size_guard.base_inventory',side_effect=[anchor,prior]), patch('sup.checks.size_guard.git',side_effect=fake_git):
                    errors,_=check(root,'trusted-parent')
                self.assertEqual(bool(errors),blocked)
