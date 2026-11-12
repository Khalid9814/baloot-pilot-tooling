"""G105/G111 actual editor acceptance/refusal/retry and mutation pairs.
CI: sup/enforcement-selftest.sh -> unittest discover.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT=Path(os.environ.get('B4_SAFE_EDIT',str(Path(__file__).resolve().parents[1]/'safe-edit.py')))


class Editor(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)

    def edit(self,target,old,new,script=SCRIPT):
        a,b=self.root/'old',self.root/'new';a.write_text(old);b.write_text(new)
        return subprocess.run([sys.executable,str(script),str(target),str(a),str(b)],
                              capture_output=True,text=True,timeout=10)

    def create(self,target,text,script=SCRIPT):
        source=self.root/'source';source.write_text(text)
        return subprocess.run([sys.executable,str(script),'--create',str(target),str(source)],
                              capture_output=True,text=True,timeout=10)

    def test_G105_extensionless_supported_shebangs_validate_final_bytes(self):
        for shebang in ('#!/bin/bash','#!/bin/sh','#!/usr/bin/env bash','#!/usr/bin/env -S bash -e'):
            with self.subTest(shebang=shebang):
                target=self.root/'commit-msg';original=shebang+'\necho old\n';target.write_text(original);target.chmod(0o751)
                refused=self.edit(target,'echo old','if then')
                self.assertNotEqual(refused.returncode,0);self.assertIn('validation failed',refused.stderr)
                self.assertEqual(target.read_text(),original)
                retry=self.edit(target,'echo old','echo fixed')
                self.assertEqual(retry.returncode,0,retry.stderr);self.assertIn('echo fixed',target.read_text())
                self.assertEqual(target.stat().st_mode & 0o777,0o751)
        target=self.root/'python-hook';target.write_text('#!/usr/bin/env python3\nx=1\n')
        refused=self.edit(target,'x=1','def :')
        self.assertNotEqual(refused.returncode,0);self.assertIn('validation failed',refused.stderr)
        self.assertEqual(self.edit(target,'x=1','x=2').returncode,0)

    def test_G105_create_extensionless_shell_refuses_invalid_and_allows_retry(self):
        target=self.root/'hook'
        r=self.create(target,'#!/bin/bash\nif then\n')
        self.assertNotEqual(r.returncode,0);self.assertIn('validation failed',r.stderr);self.assertFalse(target.exists())
        r=self.create(target,'#!/bin/bash\necho valid\n');self.assertEqual(r.returncode,0,r.stderr)

    def test_G111_shell_python_json_utf8_have_actual_positive_negative_retry_pairs(self):
        for name,before,bad,after in [('a.sh','echo old\n','if then\n','echo new\n'),
                                     ('a.py','x=1\n','def :\n','x=2\n'),
                                     ('a.json','{"ok":1}\n','{"ok":}\n','{"ok":2}\n'),
                                     ('a.md','old text\n','bad\0text\n','new text\n')]:
            with self.subTest(name=name):
                target=self.root/name;target.write_text(before)
                r=self.edit(target,before,bad);self.assertNotEqual(r.returncode,0)
                self.assertIn('validation failed',r.stderr);self.assertEqual(target.read_text(),before)
                r=self.edit(target,before,after);self.assertEqual(r.returncode,0,r.stderr);self.assertEqual(target.read_text(),after)
                target.unlink()
                r=self.create(target,bad);self.assertNotEqual(r.returncode,0);self.assertFalse(target.exists())
                r=self.create(target,after);self.assertEqual(r.returncode,0,r.stderr);self.assertEqual(target.read_text(),after)
                r=self.create(target,before);self.assertNotEqual(r.returncode,0);self.assertEqual(target.read_text(),after)

    def test_G111_symlink_and_fifo_refusal_leave_destination_and_allow_regular_retry(self):
        target=self.root/'hook.sh';outside=self.root/'outside.sh';outside.write_text('echo old\n')
        target.symlink_to(outside)
        r=self.edit(target,'echo old','echo bad')
        self.assertNotEqual(r.returncode,0);self.assertIn('regular file',r.stderr)
        self.assertTrue(target.is_symlink());self.assertEqual(outside.read_text(),'echo old\n')
        target.unlink();os.mkfifo(target)
        r=self.edit(target,'echo old','echo bad')
        self.assertNotEqual(r.returncode,0);self.assertIn('regular file',r.stderr)
        self.assertTrue(__import__('stat').S_ISFIFO(target.stat().st_mode))
        target.unlink();target.mkdir()
        r=self.edit(target,'echo old','echo bad')
        self.assertNotEqual(r.returncode,0);self.assertIn('regular file',r.stderr)
        self.assertTrue(target.is_dir());target.rmdir();target.write_text('echo old\n')
        r=self.edit(target,'echo old','echo fixed');self.assertEqual(r.returncode,0,r.stderr)

    def test_G111_suffix_validation_cannot_be_bypassed_by_shebang(self):
        target=self.root/'data.json';target.write_text('{"ok":1}\n')
        r=self.edit(target,'{"ok":1}\n','#!/bin/bash\necho invalid-json\n')
        self.assertNotEqual(r.returncode,0);self.assertIn('validation failed',r.stderr)
        self.assertEqual(target.read_text(),'{"ok":1}\n')
        self.assertEqual(self.edit(target,'1','2').returncode,0)

    def test_G111_mutations_of_validation_and_reject_all_are_observable(self):
        # Run the actual editor code with only its validator replaced, as a
        # mutation control for the pairs above. No shell source fragment census.
        source=SCRIPT.read_text();target=self.root/'mutated.sh';target.write_text('echo old\n')
        mutant=self.root/'mutant.py'
        for rc,bad in [(0,'if then'),(1,'echo good')]:
            replacement=f'def validation(f, tmp):\n    return [sys.executable, "-c", "raise SystemExit({rc})"]\n'
            start=source.index('def validation(');end=source.index('\ndef main(',start)
            mutant.write_text(source[:start]+replacement+source[end:])
            r=self.edit(target,'echo old',bad,mutant)
            self.assertEqual(r.returncode,rc,r.stderr)
            if rc==0:self.assertEqual(target.read_text(),'if then\n')
            else:self.assertIn('validation failed',r.stderr)
            target.write_text('echo old\n')


if __name__=='__main__':unittest.main()
