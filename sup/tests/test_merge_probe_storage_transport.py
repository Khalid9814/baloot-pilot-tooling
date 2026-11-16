"""Hosted private fixtures for GET transport and inert object custody; no services."""
import json
import os
import errno
import shutil
import socket
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
from health_parts import merge_probe_get as get,merge_probe_repository as repository
from health_parts import merge_probe_transport as transport,merge_probe_snapshot as snapshot
from health_parts import merge_probe_io as probe_io


class ClosedGetTransport(unittest.TestCase):
    def test_actual_broker_get_roundtrip_no_json_executable_or_mutation_authority(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);program=root/'fixed-gh';marker=root/'calls'
            program.write_text('#!/bin/sh\nprintf "call\\n" >> '+str(marker)+'\nprintf \'{"ok":true}\\n\'\n')
            program.chmod(0o700)
            with patch.object(get,'REAL_GH',str(program)),get.broker(root,transport.environment(root,{})):
                rc,out,err=get.client(root,['api','repos/Khalid9814/baloot-platform/pulls/7'])
                self.assertEqual((rc,json.loads(out),err),(0,{'ok':True},b''))
                for request in (['api','repos/Khalid9814/baloot-platform/pulls/7','-X','POST'],
                    ['api','user'],{'executable':str(program),'argv':['api']},['auth','token']):
                    rc,out,err=get.client(root,request)
                    self.assertEqual(rc,97);self.assertEqual(out,b'')
                self.assertEqual(marker.read_text(),'call\n')
            self.assertFalse((root/'get.sock').exists())
            rows=[json.loads(line) for line in (root/'transport.jsonl').read_text().splitlines()]
            api_rows=[row for row in rows if row['kind'] in ('GET','refused-api')]
            self.assertEqual([row['kind'] for row in api_rows],['GET']+['refused-api']*4)
            self.assertIn('args_sha256',api_rows[0]);self.assertNotIn('args',api_rows[0])
            self.assertTrue(any(row['kind']=='child-output' for row in rows))
            # Service teardown permits a fresh bounded service, not a stale socket.
            with patch.object(get,'REAL_GH',str(program)),get.broker(root,transport.environment(root,{})):
                self.assertEqual(get.client(root,['api','repos/Khalid9814/baloot-platform/branches/main'])[0],0)

    def test_oversized_child_output_refuses_and_retains_hash_only_diagnostic(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);program=root/'fixed-gh'
            program.write_text('#!/bin/sh\nhead -c 1024 /dev/zero\n');program.chmod(0o700)
            with patch.object(get,'REAL_GH',str(program)),patch.object(get,'LIMIT',512),get.broker(root,transport.environment(root,{})):
                rc,out,err=get.client(root,['api','repos/Khalid9814/baloot-platform/pulls/7'])
                self.assertEqual(rc,97);self.assertEqual(out,b'')
            rows=[json.loads(line) for line in (root/'transport.jsonl').read_text().splitlines()]
            self.assertEqual(rows[-1]['kind'],'refused-api')
            self.assertTrue(any(row['kind']=='refused-output' for row in rows))

    def test_exact_git_object_read_grammar_rejects_option_injection_and_external_transforms(self):
        sha='a'*40;other='b'*40
        for args in (['show',sha+':docs/a.md'],['rev-parse','pr/7'],['rev-list',sha+'..origin/main'],
            ['rev-list','--parents','-n','1',sha],['merge-base','--is-ancestor',sha,'origin/main'],
            ['ls-tree','-rz','--full-tree',sha],['diff','--no-ext-diff','--no-textconv','--name-only',sha,other],
            ['diff','--no-ext-diff','--no-textconv','--full-index',sha+'...'+other,'--','.github']):
            with self.subTest(args=args):self.assertTrue(transport.read_git(args))
        for args in (['-c','alias.show=!bad','show',sha],['show','--textconv',sha+':doc'],
            ['show','--output=/outside',sha],['show','--exec=bad'],['show',sha+':../doc'],
            ['diff',sha,other],['rev-list','--objects','--filter=blob:none',sha],
            ['rev-parse','--git-path','config'],['config','--local','core.pager','bad'],
            ['log',sha],['remote','get-url','foreign'],['status','--porcelain']):
            with self.subTest(args=args):self.assertFalse(transport.read_git(args))

    def test_routes_loader_and_git_environment_are_constructed_not_forwarded(self):
        root=Path('/private/probe')
        hostile={key:'/outside' for key in ('LD_PRELOAD','LD_LIBRARY_PATH','PYTHONPATH','PYTHONHOME',
            'BASH_ENV','ENV','GIT_CONFIG','GIT_CONFIG_COUNT','GIT_OBJECT_DIRECTORY','GIT_ALTERNATE_OBJECT_DIRECTORIES',
            'GIT_TEMPLATE_DIR','GH_DEBUG','GH_HOST','GH_CONFIG_DIR','LEDGER','OWNER_CHAIN','OWNER_APPROVAL_STATE')}
        env=transport.environment(root,hostile)
        for key in hostile:
            if key not in ('GH_HOST','GH_CONFIG_DIR','LEDGER','OWNER_CHAIN','OWNER_APPROVAL_STATE'):
                self.assertNotIn(key,env)
        self.assertEqual(env['LEDGER'],str(root/'tasks/claude-ledger.md'))
        self.assertEqual(env['OWNER_CHAIN'],str(root/'tasks/owner-answers.chain.tsv'))
        self.assertEqual(env['OWNER_APPROVAL_STATE'],str(root/'state'))
        self.assertEqual(env['GH_HOST'],'github.com')

    def test_fresh_main_translation_preserves_api_identity_instead_of_cached_base(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);repo=root/'repo';repo.mkdir();tools=root/'tools'
            shutil.copytree(SUP,tools,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
            transport.install(root,tools)
            program=root/'fixed-gh';branch=root/'branch.json'
            program.write_text('#!/bin/sh\ncat '+str(branch)+'\n');program.chmod(0o700)
            branch.write_text(json.dumps(dict(name='main',commit=dict(sha='c'*40))))
            binding=dict(pr=7,head='a'*40,product_base='b'*40)
            argv=[sys.executable,str(SUP/'pilot_git.py'),'-C',str(repo),
                  'ls-remote','origin','refs/heads/main']
            with (patch.object(get,'REAL_GH',str(program)),
                  patch.object(transport,'client',side_effect=AssertionError('no parent socket client')) as remote,
                  transport.guarded(root,tools,repo,binding),probe_io.confined(root,SUP.parent)):
                for script in (SUP/'pilot_git.py',tools/'pilot_git.py'):
                    args=[argv[0],str(script),*argv[2:]]
                    observed=subprocess.run(args,capture_output=True,text=True,timeout=30,check=True)
                    self.assertEqual(observed.stdout,'c'*40+'\trefs/heads/main\n')
                    self.assertEqual(observed.returncode,0)
                    self.assertEqual(observed.args,args)
                    self.assertEqual(observed.stderr,'')
                    self.assertNotIn(binding['product_base'],observed.stdout)
                observed=subprocess.run(args,capture_output=True,universal_newlines=True,timeout=30)
                self.assertEqual(observed.stdout,'c'*40+'\trefs/heads/main\n')
                observed=subprocess.run(args,capture_output=True,timeout=30)
                self.assertEqual(observed.stdout,('c'*40+'\trefs/heads/main\n').encode())
                self.assertEqual(observed.stderr,b'')
                for row in (dict(commit=dict(sha='c'*40)),dict(name='foreign',commit=dict(sha='c'*40)),
                            dict(name='main',commit=dict(sha='invalid')),dict(name='main',commit=None),[],None):
                    branch.write_text(json.dumps(row))
                    with self.subTest(row=row),self.assertRaisesRegex(ValueError,'identity differs'):
                        subprocess.run(args,capture_output=True,text=True,timeout=30)
                branch.write_text('not JSON')
                with self.assertRaisesRegex(ValueError,'identity differs'):
                    subprocess.run(args,capture_output=True,text=True,timeout=30)
                remote.assert_not_called()
                rows=[json.loads(line) for line in (root/'transport.jsonl').read_text().splitlines()]
                self.assertEqual(len([row for row in rows if row['kind']=='GET']),11)
                self.assertEqual([row['sha'] for row in rows if row['kind']=='REST-main-read'],['c'*40]*4)
                self.assertFalse(any(row['kind']=='refused-io' for row in rows))
                with socket.socket(socket.AF_UNIX) as direct,self.assertRaisesRegex(ValueError,'direct process/network'):
                    direct.connect(str(root/'get.sock'))

    def test_only_exact_private_pilot_git_uses_copied_object_reads_and_captured_streams(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);tools=root/'tools';repo=root/'repo'
            shutil.copytree(SUP,tools,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
            transport.install(root,tools);(root/'home').mkdir();(root/'tmp').mkdir()
            env=transport.environment(root,{})
            def git(*args):
                return subprocess.run(['/usr/bin/git',*args],env=env,capture_output=True,text=True,check=True).stdout.strip()
            git('init','--quiet','--template=',str(repo))
            git('-C',str(repo),'-c','user.name=Fixture','-c','user.email=fixture@example.invalid',
                'commit','--allow-empty','-qm','private fixture')
            head=git('-C',str(repo),'rev-parse','HEAD')
            git('-C',str(repo),'update-ref','refs/remotes/origin/main',head)
            binding=dict(pr=7,head=head,product_base=head)
            argv=[sys.executable,str(tools/'pilot_git.py'),'-C',str(repo),'rev-parse','origin/main']
            with transport.guarded(root,tools,repo,binding),probe_io.confined(root,SUP.parent):
                observed=subprocess.run(argv,capture_output=True,text=True,timeout=30,check=True)
                self.assertEqual(observed.returncode,0);self.assertEqual(observed.stdout,head+'\n')
                self.assertEqual(observed.stderr,'')
                for script in (root/'foreign/pilot_git.py',tools/'foreign/pilot_git.py'):
                    with self.subTest(script=script),self.assertRaisesRegex(ValueError,'unsupported process'):
                        subprocess.run([argv[0],str(script),*argv[2:]],capture_output=True,text=True,timeout=30)
                fresh=[*argv[:4],'ls-remote','origin','refs/heads/main']
                for kwargs in (dict(text=True),dict(capture_output=True,text=True,encoding='utf-8'),
                               dict(capture_output=True,text=True,cwd=str(repo),pass_fds=(1,))):
                    with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):
                        subprocess.run(fresh,**kwargs)
                rows=[json.loads(line) for line in (root/'transport.jsonl').read_text().splitlines()]
                self.assertEqual(len([row for row in rows if row['kind']=='process']),1)
                self.assertFalse(any(row['kind'] in ('GET','refused-io') for row in rows))


class LocalObjectCustody(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.source=self.root/'source';self.private=self.root/'private'
        self.private.mkdir();(self.private/'home').mkdir()
        self.env=dict(PATH='/usr/bin:/bin',HOME=str(self.private/'home'),GIT_CONFIG_NOSYSTEM='1',
            GIT_CONFIG_GLOBAL='/dev/null',GIT_AUTHOR_NAME='Fixture',GIT_AUTHOR_EMAIL='fixture@example.invalid',
            GIT_COMMITTER_NAME='Fixture',GIT_COMMITTER_EMAIL='fixture@example.invalid')
        self.git('init','--quiet','--template=',str(self.source))
        (self.source/'file').write_text('source object only\n')
        self.git('-C',str(self.source),'add','file');self.git('-C',str(self.source),'commit','-qm','fixture')
        self.head=self.git('-C',str(self.source),'rev-parse','HEAD').strip()
        self.binding=dict(head=self.head,product_base=self.head,pr=7,repo=get.REPOSITORY)

    def git(self,*args):
        return subprocess.run(['/usr/bin/git',*args],env=self.env,capture_output=True,text=True,check=True).stdout

    def test_real_object_copy_ignores_all_source_and_caller_configuration(self):
        marker=self.root/'executed';evil=self.root/'evil'
        evil.write_text('#!/bin/sh\necho bad > '+str(marker)+'\n');evil.chmod(0o700)
        config=self.source/'.git/config'
        config.write_text(config.read_text()+'\n[core]\n fsmonitor = '+str(evil)+'\n hooksPath = '+str(self.root)+'\n[include]\n path = '+str(self.root/'missing')+'\n')
        before=config.read_bytes();(self.source/'.gitattributes').write_text('* filter=evil diff=evil\n')
        with patch.dict(os.environ,dict(GIT_CONFIG_COUNT='1',GIT_CONFIG_KEY_0='core.fsmonitor',
            GIT_CONFIG_VALUE_0=str(evil),GIT_TEMPLATE_DIR=str(self.root),LD_PRELOAD=str(evil),
            GIT_ALTERNATE_OBJECT_DIRECTORIES=str(self.root),HOME=str(self.root))):
            result=repository.prepare(self.source,self.private/'repo',self.binding,time.time()+60)
        self.assertEqual(result['head'],self.head);self.assertEqual(result['base'],self.head)
        self.assertEqual(config.read_bytes(),before);self.assertFalse(marker.exists())
        self.assertFalse((self.private/'repo/file').exists(),'no product checkout/filter execution')
        self.assertEqual(self.git('-C',str(self.private/'repo'),'show',self.head+':file'),'source object only\n')

    def test_alternate_promisor_fifo_and_symlink_objects_refuse_without_erasing_source(self):
        objects=self.source/'.git/objects'
        for kind in ('alternate','promisor','fifo','link'):
            with self.subTest(kind=kind):
                path=objects/('info/alternates' if kind=='alternate' else 'pack/evil.promisor' if kind=='promisor' else 'sentinel')
                if kind=='fifo':os.mkfifo(path)
                elif kind=='link':path.symlink_to(self.source/'file')
                else:path.write_text('/outside')
                if kind=='link':
                    with self.assertRaises(OSError) as refused:
                        repository.prepare(self.source,self.private/kind,self.binding,time.time()+60)
                    self.assertEqual(refused.exception.errno,errno.ELOOP)
                    self.assertTrue(path.is_symlink())
                    self.assertFalse((self.private/kind/'.git/objects/sentinel').exists())
                else:
                    with self.assertRaises(ValueError):repository.prepare(self.source,self.private/kind,self.binding,time.time()+60)
                self.assertTrue(path.exists() or path.is_symlink());path.unlink()

    def test_missing_bound_head_fails_before_any_remote_transport(self):
        with self.assertRaises(ValueError):repository.prepare(self.source,self.private/'repo',dict(self.binding,head='f'*40),time.time()+60)
        self.assertFalse((self.private/'repo/.git/FETCH_HEAD').exists())

    def test_tooling_object_copy_needs_no_product_pr_and_keeps_exact_source_base(self):
        tooling=dict(head=self.head,product_base=self.head,repo='Khalid9814/baloot-pilot-tooling')
        target=self.private/'tooling'
        result=repository.prepare(self.source,target,tooling,time.time()+60)
        self.assertEqual((result['head'],result['base']),(self.head,self.head))
        self.assertEqual(self.git('-C',str(target),'remote','get-url','origin').strip(),
                         'https://github.com/Khalid9814/baloot-pilot-tooling.git')
        self.assertEqual(self.git('-C',str(target),'for-each-ref','--format=%(refname)','refs/remotes/pr'),'')
        self.assertEqual(self.git('-C',str(target),'show',self.head+':file'),'source object only\n')
        self.assertFalse((target/'file').exists())
        self.assertFalse((target/'.git/FETCH_HEAD').exists())

    def test_actual_compressed_git_blob_output_is_spooled_bounded_killed_and_reaped(self):
        from health_parts import merge_probe_process as processes
        (self.source/'large').write_bytes(b'private-blob-body\n'*1024)
        self.git('-C',str(self.source),'add','large');self.git('-C',str(self.source),'commit','-qm','large')
        head=self.git('-C',str(self.source),'rev-parse','HEAD').strip()
        binding=dict(self.binding,head=head)
        repository.prepare(self.source,self.private/'repo',binding,time.time()+60)
        with patch.object(processes,'LIMIT',128),transport.guarded(self.private,self.private/'tools',self.private/'repo',binding):
            with self.assertRaisesRegex(ValueError,'output bound'):
                subprocess.run(['/usr/bin/git','-C',str(self.private/'repo'),'show',head+':large'],capture_output=True,text=True,timeout=30)
        rows=[json.loads(line) for line in (self.private/'transport.jsonl').read_text().splitlines()]
        refused=[row for row in rows if row['kind']=='refused-output']
        self.assertEqual(len(refused),1);self.assertGreater(refused[0]['stdout']['bytes'],128)
        self.assertLessEqual(refused[0]['stdout']['captured_bytes'],129)
        self.assertNotIn('private-blob-body',(self.private/'transport.jsonl').read_text())
        self.assertIsNotNone(refused[0]['rc'],'bounded child was reaped')

    def test_actual_prepare_fsck_output_is_bounded_before_returning_private_repository(self):
        from health_parts import merge_probe_process as processes
        for index in range(12):
            subprocess.run(['/usr/bin/git','-C',str(self.source),'hash-object','-w','--stdin'],
                input=('unreferenced fixture '+str(index)).encode(),env=self.env,capture_output=True,check=True)
        with patch.object(processes,'LIMIT',128),self.assertRaisesRegex(ValueError,'output bound'):
            repository.prepare(self.source,self.private/'repo',self.binding,time.time()+60)
        rows=[json.loads(line) for line in (self.private/'transport.jsonl').read_text().splitlines()]
        self.assertTrue(any(row['kind']=='refused-output' and max(row['stdout']['bytes'],row['stderr']['bytes'])>128 for row in rows))
        self.assertEqual(self.git('-C',str(self.source),'rev-parse','HEAD').strip(),self.head)

    def test_safe_diagnostic_never_copies_exception_message_or_source_text(self):
        secret='OWNER answer private token'
        try:raise ValueError(secret)
        except ValueError as error:value=snapshot.diagnostic(error)
        self.assertEqual(value['type'],'ValueError');self.assertTrue(value['frames'])
        self.assertNotIn(secret,json.dumps(value));self.assertTrue(all(set(row)=={'file','function','line'} for row in value['frames']))


class CompleteSnapshotProofReplay(unittest.TestCase):
    def test_actual_sealed_scope_consumes_copied_stores_without_original_proofs_or_new_models(self):
        # Synthetic syscall proofs exercise the full existing verifier. This is
        # evidence-consumer coverage, not physical/runtime qualification.
        from sup.tests import scope_contract_fixture as sources,scope_proof_records_fixture as proofs
        from sup.tests.scope_git_test_support import synthetic
        from scope_production import contract,git_reads
        from plan_evidence import Provider
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);provider=sources.Provider(root)
            repo=root/'repo';tools=root/'tools';(root/'home').mkdir();(root/'tmp').mkdir()
            env=transport.environment(root,{})
            def git(*args):
                return subprocess.run(['/usr/bin/git',*args],env=env,capture_output=True,text=True,check=True).stdout.strip()
            git('init','--quiet','--template=',str(repo))
            for path,raw in provider.files.items():
                target=repo/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(raw)
            git('-C',str(repo),'add','.')
            git('-C',str(repo),'-c','user.name=Fixture','-c','user.email=fixture@example.invalid',
                'commit','-qm','synthetic measured source')
            head=git('-C',str(repo),'rev-parse','HEAD')
            # Only synthetic proof seeding uses the in-memory fixture reader.
            # Consumption below uses the actual Provider and real Scope reader.
            with patch.object(sources,'BASE',head),patch.object(proofs,'BASE',head),patch.object(git_reads,'_live',synthetic):
                plan,row,record,_=proofs.record(provider)
            copied=root/'copied-state';snapshot.inventory(provider.state,copied,state=True)
            replay=Provider.__new__(Provider)
            replay.plan=plan;replay.state=copied;replay.repo=repo;replay.owner=None;replay.inputs={}
            shutil.rmtree(provider.state/'plan-scope-artifacts')
            shutil.rmtree(provider.state/'plan-scope-proof-files')
            shutil.copytree(SUP,tools,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
            transport.install(root,tools)
            with (patch.object(tempfile,'tempdir',str(root/'tmp')),
                  transport.guarded(root,tools,repo,dict(pr=7,head=head,product_base=head)),
                  probe_io.confined(root,SUP.parent)):
                result=contract.validate_record(plan,row,record,replay)
            self.assertEqual(result[0]['kind'],'SCOPE_MEASUREMENT')
            self.assertTrue(any(str(copied/'plan-scope-proof-files') in key for key in replay.inputs))
            self.assertFalse((provider.state/'plan-scope-proof-files').exists())
            self.assertFalse((provider.state/'plan-scope-artifacts').exists())
            self.assertIn(git_reads.key(('ls-tree','-rz','--full-tree',head)),replay.inputs)
            self.assertIn(git_reads.key(('cat-file','-s',git('-C',str(repo),'rev-parse',head+':docs/source.md'))),replay.inputs)
            rows=[json.loads(line) for line in (root/'transport.jsonl').read_text().splitlines()]
            self.assertTrue(any(row['kind']=='scope-git-read' for row in rows))
            self.assertFalse(any(row['kind'].startswith('refused') or row['kind']=='GET' for row in rows))


if __name__=='__main__':unittest.main()
