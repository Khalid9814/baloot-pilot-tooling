"""Hosted real Scope Git/byte contracts inside the private probe refusal layer."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
from health_parts import merge_probe_transport as transport,merge_probe_io as probe_io
from scope_production import contract,git_reads
from plan_evidence import Provider


class ScopeProbeTransport(unittest.TestCase):
    def test_actual_scope_reader_keeps_exact_eof_limits_repository_and_process_boundary(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);tools=root/'tools';repo=root/'repo'
            (root/'home').mkdir();(root/'tmp').mkdir()
            shutil.copytree(SUP,tools,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
            transport.install(root,tools);env=transport.environment(root,{})
            def git(*args):
                return subprocess.run(['/usr/bin/git',*args],env=env,capture_output=True,text=True,check=True).stdout.strip()
            git('init','--quiet','--template=',str(repo))
            (repo/'exact.txt').write_bytes(b'x'*64);(repo/'over.txt').write_bytes(b'x'*65)
            git('-C',str(repo),'add','.')
            git('-C',str(repo),'-c','user.name=Fixture','-c','user.email=fixture@example.invalid',
                'commit','-qm','bounded Scope source')
            head=git('-C',str(repo),'rev-parse','HEAD')
            provider=Provider.__new__(Provider);provider.repo=repo;provider.inputs={}
            original_module=git_reads.subprocess;original_live=git_reads._live
            with transport.guarded(root,tools,repo,dict(pr=7,head=head,product_base=head)),probe_io.confined(root,SUP.parent):
                self.assertIs(git_reads._live,original_live,'the existing bounded reader is not replaced')
                tree=contract.inventory(provider,head)
                self.assertEqual(set(tree),{'exact.txt','over.txt'})
                self.assertEqual(contract.source(provider,head,'exact.txt',tree,remaining=64),b'x'*64)
                exact=git_reads.query(provider,('show',head+':exact.txt'),64)
                self.assertEqual((exact.returncode,exact.stdout,exact.stderr),(0,'x'*64,''))
                with self.assertRaisesRegex(ValueError,'exceeds limit'):
                    git_reads.query(provider,('show',head+':over.txt'),64)
                self.assertNotIn(git_reads.key(('show',head+':over.txt')),provider.inputs)
                self.assertIn(git_reads.key(('cat-file','-t',tree['exact.txt']['blob'])),provider.inputs)
                self.assertIn(git_reads.key(('cat-file','-s',tree['exact.txt']['blob'])),provider.inputs)
                rows=[json.loads(line) for line in (root/'transport.jsonl').read_text().splitlines()]
                before=len([row for row in rows if row['kind']=='scope-git-read'])
                self.assertGreater(before,0);self.assertFalse(any(row['kind'].startswith('refused') for row in rows))
                expected=dict(stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                              start_new_session=True,close_fds=True)
                argv=[sys.executable,str(SUP/'pilot_git.py'),'-C',str(repo),'ls-tree','-rz','--full-tree',head]
                for args,kwargs in (([argv[0],str(root/'foreign/pilot_git.py'),*argv[2:]],expected),
                                    ([*argv[:3],str(root/'foreign'),*argv[4:]],expected),
                                    ([*argv[:4],'cat-file','--batch'],expected),
                                    (argv,dict(expected,env=env)),(argv,dict(expected,pass_fds=(1,)))):
                    with self.subTest(args=args,kwargs=kwargs),self.assertRaisesRegex(ValueError,'Scope Git transport'):
                        git_reads.subprocess.Popen(args,**kwargs)
                with self.assertRaisesRegex(ValueError,'never direct Popen'):
                    subprocess.Popen(argv,**expected)
                rows=[json.loads(line) for line in (root/'transport.jsonl').read_text().splitlines()]
                self.assertEqual(len([row for row in rows if row['kind']=='scope-git-read']),before)
            self.assertIs(git_reads.subprocess,original_module)
            self.assertIs(git_reads._live,original_live)


if __name__=='__main__':unittest.main()
