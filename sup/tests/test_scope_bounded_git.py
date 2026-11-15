"""Hosted actual readonly Git and sealed Replay limits; never model/runtime calls."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
from scope_production import contract,git_reads,provenance
from plan_evidence import Provider
from plan_audit import Replay,Snapshots


class ScopeBoundedGit(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)
        self.repo=self.root/'repo';home=self.root/'home';home.mkdir()
        self.env=dict(PATH='/usr/bin:/bin',HOME=str(home),LANG='C.UTF-8',GIT_CONFIG_GLOBAL='/dev/null',
            GIT_CONFIG_NOSYSTEM='1',GIT_AUTHOR_NAME='fixture',GIT_AUTHOR_EMAIL='fixture@example.invalid',
            GIT_COMMITTER_NAME='fixture',GIT_COMMITTER_EMAIL='fixture@example.invalid',PYTHONDONTWRITEBYTECODE='1')
        self.enterContext(patch.dict(os.environ,self.env,clear=True))
        self.git('init','-q','--template=',str(self.repo))
        for name,raw in [('exact.txt',b'x'*64),('over.txt',b'x'*65),('large.txt',b'z'*(contract.MAX_SOURCE_BYTES+1)),
                         ('crlf.txt',b'original\r\nline\r\n'),('cr.txt',b'original\rline\r')]:
            (self.repo/name).write_bytes(raw)
        self.git('-C',str(self.repo),'add','.');self.git('-C',str(self.repo),'commit','-qm','bounded source fixture')
        self.base=self.git('-C',str(self.repo),'rev-parse','HEAD').strip()
        self.p=Provider.__new__(Provider);self.p.repo=self.repo;self.p.inputs={}

    def git(self,*args):
        return subprocess.run(['/usr/bin/git',*args],capture_output=True,text=True,check=True,env=self.env).stdout

    def snapshots(self,values):
        root=self.root/('snapshots-'+str(len(list(self.root.glob('snapshots-*')))));root.mkdir()
        manifest=[]
        for index,(name,raw) in enumerate(values.items()):
            path=str(index)+'.json';(root/path).write_bytes(raw)
            manifest.append(dict(source=name,file=path,sha256=hashlib.sha256(raw).hexdigest()))
        reader=Replay.__new__(Replay);reader.snapshots=Snapshots(root,manifest);reader.inputs={}
        reader.repo=self.root/'never-live';return reader

    def test_actual_pilot_git_exact_eof_and_overflow_preserve_old_recording_key(self):
        args=('show',self.base+':exact.txt')
        result=git_reads.query(self.p,args,64)
        self.assertEqual(result.stdout,'x'*64);self.assertEqual(result.returncode,0)
        self.assertEqual(json.loads(self.p.inputs['git:'+json.dumps(args)]),dict(returncode=0,stdout='x'*64,stderr=''))
        with self.assertRaisesRegex(ValueError,'exceeds limit'):
            git_reads.query(self.p,('show',self.base+':over.txt'),64)
        self.assertNotIn(git_reads.key(('show',self.base+':over.txt')),self.p.inputs,'truncated bytes are never a successful recorded read')

    def test_oid_type_size_preflight_rejects_large_compressed_blob_before_show(self):
        self.git('-C',str(self.repo),'repack','-ad')
        tree=contract.inventory(self.p,self.base)
        with patch.object(git_reads,'query',wraps=git_reads.query) as calls,self.assertRaisesRegex(ValueError,'bounded source budget'):
            contract.source(self.p,self.base,'large.txt',tree)
        commands=[call.args[1] for call in calls.call_args_list]
        self.assertIn(('cat-file','-s',tree['large.txt']['blob']),commands)
        self.assertFalse(any(command[0]=='show' for command in commands))
        self.assertNotIn(git_reads.key(('show',self.base+':large.txt')),self.p.inputs)

    def test_remaining_total_budget_refuses_before_blob_body_and_keeps_source_bytes_exact(self):
        tree=contract.inventory(self.p,self.base)
        with patch.object(git_reads,'query',wraps=git_reads.query) as calls,self.assertRaisesRegex(ValueError,'bounded source budget'):
            contract.source(self.p,self.base,'exact.txt',tree,remaining=63)
        self.assertFalse(any(call.args[1][0]=='show' for call in calls.call_args_list))
        self.assertEqual(contract.source(self.p,self.base,'exact.txt',tree,remaining=64),b'x'*64)
        with self.assertRaisesRegex(ValueError,'exact Git blob bytes'):
            contract.source(self.p,self.base,'crlf.txt',tree)
        with self.assertRaisesRegex(ValueError,'regular blob'):
            contract.source(self.p,self.base,'exact.txt',dict(tree,**{'exact.txt':dict(tree['exact.txt'],mode='120000')}))

    def test_git_hub_blob_reference_uses_bounded_cited_commit_not_provider_read_or_current_base(self):
        url='https://github.com/Khalid9814/baloot-platform/blob/'+self.base+'/exact.txt'
        with patch.object(self.p,'read',side_effect=AssertionError('unbounded Provider.read is forbidden')) as old:
            result=provenance.snapshot(dict(objective='Read '+url),self.p,'f'*40)
            old.assert_not_called()
        self.assertEqual(result[url]['text'],'x'*64)
        self.assertIn(git_reads.key(('show',self.base+':exact.txt')),self.p.inputs)
        self.assertNotIn(git_reads.key(('ls-tree','-rz','--full-tree','f'*40)),self.p.inputs)
        with patch.object(self.p,'read',side_effect=AssertionError('no legacy fallback')) as old,self.assertRaisesRegex(ValueError,'bounded source budget'):
            provenance.snapshot(dict(objective='Read '+url.replace('/exact.txt','/large.txt')),self.p,self.base)
        old.assert_not_called()

    def test_url_crlf_and_cr_keep_actual_provider_text_pins_and_sealed_replay(self):
        expected=b'original\nline\n';pin=hashlib.sha256(expected).hexdigest();cases=[]
        for name in ('crlf.txt','cr.txt'):
            url='https://github.com/Khalid9814/baloot-platform/blob/'+self.base+'/'+name
            self.assertEqual(self.p.read(url),expected,'the actual legacy URL reader normalizes line endings')
            cases.append((name,url,dict(source_refs=[dict(source=url,sha256=pin)])))
        self.p.inputs.clear()
        for name,url,row in cases:
            with self.subTest(name=name),patch.object(self.p,'read',side_effect=AssertionError('no unbounded fallback')):
                result=provenance.snapshot(row,self.p,self.base)
                self.assertEqual(result[url],dict(sha256=pin,text=expected.decode()))
                saved=json.loads(self.p.inputs[git_reads.key(('show',self.base+':'+name))])
                self.assertEqual(saved,dict(returncode=0,stdout=expected.decode(),stderr=''))
                oid=self.git('-C',str(self.repo),'rev-parse',self.base+':'+name).strip()
                self.assertIn(git_reads.key(('cat-file','-t',oid)),self.p.inputs)
                self.assertIn(git_reads.key(('cat-file','-s',oid)),self.p.inputs)
                wrong=dict(source_refs=[dict(source=url,sha256='0'*64)])
                with self.assertRaises(ValueError):provenance.snapshot(wrong,self.p,self.base)
        values=dict(self.p.inputs)
        legacy={name:raw for name,raw in values.items() if name.startswith('git:["show"')}
        readers=[self.snapshots(values),self.snapshots(legacy)];shutil.rmtree(self.repo)
        with patch.object(git_reads,'_live',side_effect=AssertionError('no live Replay fallback')) as live, \
             patch.object(subprocess,'Popen',side_effect=AssertionError('Replay cannot spawn')) as child:
            for reader in readers:
                for name,url,row in cases:
                    self.assertEqual(provenance.snapshot(row,reader,self.base)[url],dict(sha256=pin,text=expected.decode()))
                reader.snapshots.items.pop(git_reads.key(('show',self.base+':crlf.txt')))
                with self.assertRaisesRegex(ValueError,'input missing from snapshots'):
                    provenance.snapshot(cases[0][2],reader,self.base)
            live.assert_not_called();child.assert_not_called()

    def test_repo_crlf_and_cr_still_refuse_normalized_bytes_live_and_in_replay(self):
        tree=contract.inventory(self.p,self.base)
        for name in ('crlf.txt','cr.txt'):
            with self.subTest(name=name),self.assertRaisesRegex(ValueError,'exact Git blob bytes'):
                contract.source(self.p,self.base,name,tree)
        reader=self.snapshots(dict(self.p.inputs));shutil.rmtree(self.repo)
        with patch.object(git_reads,'_live',side_effect=AssertionError('no live compensation')) as live:
            saved_tree=contract.inventory(reader,self.base)
            for name in ('crlf.txt','cr.txt'):
                with self.subTest(name=name),self.assertRaisesRegex(ValueError,'exact Git blob bytes'):
                    contract.source(reader,self.base,name,saved_tree)
            live.assert_not_called()

    def test_legacy_recorded_scope_replays_without_metadata_repo_or_live_fallback(self):
        tree=contract.inventory(self.p,self.base);self.assertEqual(contract.source(self.p,self.base,'exact.txt',tree),b'x'*64)
        legacy={name:value for name,value in self.p.inputs.items() if not name.startswith('git:["cat-file"')}
        replay=self.snapshots(legacy);shutil.rmtree(self.repo)
        with patch.object(git_reads,'_live',side_effect=AssertionError('Replay cannot execute live Git')) as live,\
             patch.object(subprocess,'Popen',side_effect=AssertionError('Replay cannot start children')) as child:
            saved_tree=contract.inventory(replay,self.base)
            self.assertEqual(contract.source(replay,self.base,'exact.txt',saved_tree),b'x'*64)
            self.assertEqual(git_reads.github_blob(replay,'https://github.com/Khalid9814/baloot-platform/blob/'+self.base+'/exact.txt',64),b'x'*64)
            replay.snapshots.items.pop(git_reads.key(('show',self.base+':exact.txt')))
            with self.assertRaisesRegex(ValueError,'input missing from snapshots'):
                contract.source(replay,self.base,'exact.txt',saved_tree)
            live.assert_not_called();child.assert_not_called()

    def test_recorded_overflow_and_changed_oid_refuse_without_reading_a_live_repository(self):
        tree=contract.inventory(self.p,self.base);contract.source(self.p,self.base,'exact.txt',tree)
        values=dict(self.p.inputs);name=git_reads.key(('show',self.base+':exact.txt'))
        values[name]=json.dumps(dict(returncode=0,stdout='different',stderr='')).encode()
        replay=self.snapshots(values)
        with patch.object(git_reads,'_live',side_effect=AssertionError('no live compensation')):
            with self.assertRaisesRegex(ValueError,'exact Git blob bytes'):contract.source(replay,self.base,'exact.txt',tree)
            replay.snapshots.items[name]=json.dumps(dict(returncode=0,stdout='x'*65,stderr='')).encode()
            with self.assertRaisesRegex(ValueError,'exceeds limit'):git_reads.query(replay,('show',self.base+':exact.txt'),64)

    def test_unknown_provider_and_arbitrary_options_refuse_before_process_creation(self):
        with patch.object(subprocess,'Popen',side_effect=AssertionError('no unsupported dispatch')) as child:
            for args in (('show','HEAD:exact.txt'),('-c','alias.x=!bad','show',self.base),
                         ('fetch','origin'),('show','--textconv',self.base+':exact.txt'),
                         ('show',self.base+':./exact.txt'),('show',self.base+':/exact.txt'),
                         ('show',self.base+':docs/a%20b'),('show',self.base+':docs/a b')):
                with self.subTest(args=args),self.assertRaises(ValueError):git_reads.query(self.p,args,128)
            fake=SimpleNamespace(repo=self.repo,inputs={},snapshots=self.snapshots({}).snapshots)
            with self.assertRaisesRegex(ValueError,'real provider or sealed Replay'):
                git_reads.query(fake,('show',self.base+':exact.txt'),128)
            child.assert_not_called()

    def test_blob_url_canonical_path_refuses_before_any_query(self):
        prefix='https://github.com/Khalid9814/baloot-platform/blob/'+self.base+'/'
        with patch.object(git_reads,'query',side_effect=AssertionError('noncanonical URL must refuse before I/O')) as query:
            for path in ('./exact.txt','/exact.txt','docs//a','docs/../a','docs/a%20b','docs/a b'):
                with self.subTest(path=path),self.assertRaises(ValueError):git_reads.github_blob(self.p,prefix+path,64)
            query.assert_not_called()

    def test_exited_leader_with_pipe_holding_descendant_is_killed_on_deadline(self):
        import psutil
        original=subprocess.Popen;leaders=[];identities=[];marker=self.root/'descendant-pid'
        program=('import subprocess,sys; p=subprocess.Popen([sys.executable,"-c","import time; time.sleep(30)"]); '
                 'open(sys.argv[1],"w").write(str(p.pid))')
        def spawned(argv,**kwargs):
            child=original([sys.executable,'-c',program,str(marker)],**kwargs);leaders.append(child)
            # Simulate a completed leader status while its descendant retains
            # both pipes; cleanup must use failure, not returncode alone.
            child.wait(timeout=10)
            descendant=psutil.Process(int(marker.read_text()));identities.append((descendant.pid,descendant.create_time()))
            return child
        with patch.object(subprocess,'Popen',side_effect=spawned),patch.object(git_reads,'DEADLINE',.5),self.assertRaisesRegex(ValueError,'deadline'):
            git_reads.query(self.p,('ls-tree','-rz','--full-tree',self.base),128)
        self.assertEqual(leaders[0].returncode,0)
        with self.assertRaises(ChildProcessError):os.waitpid(leaders[0].pid,os.WNOHANG)
        descendant,created=identities[0];deadline=time.monotonic()+2
        while True:
            try:
                live=psutil.Process(descendant)
                done=live.create_time()!=created or live.status() in (psutil.STATUS_ZOMBIE,psutil.STATUS_DEAD)
            except psutil.NoSuchProcess:done=True
            if done or time.monotonic()>=deadline:break
            time.sleep(.01)
        if not done:
            live.kill()  # Private fixture cleanup, even when this regression fails.
        self.assertTrue(done,'pipe-holding descendant survived deadline cleanup')

    def test_timeout_kills_and_reaps_the_read_process_group_with_bounded_stderr(self):
        original=subprocess.Popen;children=[]
        def stalled(argv,**kwargs):
            self.assertEqual(argv[1],str(SUP/'pilot_git.py'));self.assertTrue(kwargs['start_new_session'])
            child=original([sys.executable,'-c','import time; time.sleep(30)'],**kwargs);children.append(child);return child
        with patch.object(subprocess,'Popen',side_effect=stalled),patch.object(git_reads,'DEADLINE',.1),self.assertRaisesRegex(ValueError,'deadline'):
            git_reads.query(self.p,('ls-tree','-rz','--full-tree',self.base),128)
        self.assertIsNotNone(children[0].returncode)
        with self.assertRaises(ChildProcessError):os.waitpid(children[0].pid,os.WNOHANG)
        def noisy(argv,**kwargs):
            child=original([sys.executable,'-c','import os; os.write(2,b"e"*128)'],**kwargs);children.append(child);return child
        with patch.object(subprocess,'Popen',side_effect=noisy),patch.object(git_reads,'STDERR_BYTES',64),self.assertRaisesRegex(ValueError,'exceeds limit'):
            git_reads.query(self.p,('ls-tree','-rz','--full-tree',self.base),128)
        self.assertIsNotNone(children[-1].returncode)
        with self.assertRaises(ChildProcessError):os.waitpid(children[-1].pid,os.WNOHANG)


if __name__=='__main__':unittest.main()
