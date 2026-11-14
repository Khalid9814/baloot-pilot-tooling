"""Meaningful boundaries of the frozen migration size policy."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from sup.checks.size_guard import count, validate_debt, check, ANCHOR


class SizeGuard(unittest.TestCase):
    def test_guard_on_real_candidate_tree(self):
        root = Path(__file__).resolve().parents[2]
        repository = Path(os.environ.get('PILOT_SIZE_GIT_ROOT', root))
        # This round's reviewed parent, not the pre-extraction migration anchor.
        base = os.environ.get('TRUSTED_PR_BASE', '22883e1f27b7729a608fe7728475afb73c825bc3')
        result = subprocess.run(['python3', '-B', str(root/'sup/checks/size_guard.py'),
                                 '--root', str(root), '--git-root', str(repository), '--base', base],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_anchor_and_omitted_base_require_explicit_migration(self):
        for base in (None, ANCHOR):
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
            self.assertEqual(len(errors),2)
            self.assertTrue(any('601 > 600' in error for error in errors))
            self.assertTrue(any('non-regular' in error for error in errors))
            self.assertEqual({r['path'] for r in report}, {'extensionless', 'script.pl'})

    def test_debt_only_shrinks_and_retires_at_600(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            (root/'sup/checks').mkdir(parents=True)
            row=dict(path='old.sh',base_blob='a'*40,count=700)
            (root/'sup/checks/size-debt.json').write_text(json.dumps([row]))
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
