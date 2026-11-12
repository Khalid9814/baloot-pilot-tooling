"""Cross-file contracts: each regression was run against the pre-fix implementation."""
import importlib.util,json,os,subprocess,sys,tempfile,time,unittest
from datetime import datetime,timezone
from pathlib import Path
from unittest.mock import patch
SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))

def load(name,file):
    spec=importlib.util.spec_from_file_location(name,file);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

class Contracts(unittest.TestCase):
    def test_G090_each_named_point_keeps_its_latest_chain_answer(self):
        from plan_owner import Owner
        from plan_completion import Completion
        from sup.tests import owner_fixture
        extra='- 2026-11-12T00:00:00Z OWNER chat OWN-X Question: «OWN-X approve?» Answer verbatim: «(a): yes»\n- 2026-11-12T00:01:00Z OWNER chat OWN-X Question: «OWN-X approve?» Answer verbatim: «(b): no»\n'
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);env=owner_fixture.write(p,extra)
            with patch.dict(os.environ,env):
                owner=Owner({'slices':[{'slice_id':'OWN-X'}]},(p/'ledger').read_text,(p/'chain.tsv').read_text)
                rows=[dict(sid='OWN-X',attempt=str(i+1),kind='OWNER',outcome='PASS',evidence_url='ledger:2026-11-12T00:0'+str(i)+':00Z') for i in range(2)]
                engine=Completion(dict(slices=[]),rows,type('P',(),dict(owner=owner,merged=[]))())
                self.assertEqual(engine.point_answer('OWN-X','a')['answer'],'yes')
                self.assertEqual(engine.point_answer('OWN-X','b')['answer'],'no')
                owner_fixture.write(p,extra+'- 2026-11-12T00:02:00Z OWNER chat OWN-X Question: «OWN-X approve?» Answer verbatim: «(a): no»\n')
                self.assertIsNone(engine.point_answer('OWN-X','a')) # no record for new answer yet; old must retire

    def test_G096_bad_csv_is_contained_and_invalidates_identifiable_slice(self):
        from plan_records import read_records
        rows=read_records('r\tS\tCHECK\t1\t-\t2026-11-12T00:00:00Z\tPASS\tu\t'+'a'*64+'\tx\n"broken\tS\t',{'S'})
        self.assertTrue(rows[-1]['invalid'])
        chooser=load('c3_chooser',SUP/'plan-next.py')
        for value in ([None],[{'number':1,'title':'T','files':[{}]}]):
            with self.assertRaises(chooser.Fatal):chooser.norm_open(value)
        with self.assertRaises(chooser.Fatal):chooser.merged_commit_index([None])

    def test_G097_inventory_refreshes_mutable_revert_metadata_without_main_movement(self):
        from merged_inventory import inventory
        with tempfile.TemporaryDirectory() as d:
            rows=[dict(number=1,title='old',body='',merged_at='2026-01-01',merge_commit_sha='a'*40,base={'ref':'main'},updated_at='2026-01-01T00:00:00Z')]
            calls=[]
            def fetch(since):calls.append(since);return list(rows)
            self.assertEqual(inventory(Path(d),'b'*40,fetch,now=1000)[0]['body'],'')
            rows[0]=dict(rows[0],body='Reverts #2',updated_at='2026-11-12T00:00:00Z')
            self.assertEqual(inventory(Path(d),'b'*40,fetch,now=1400)[0]['body'],'Reverts #2')
            self.assertIsNotNone(calls[-1])

    def test_G110_both_git_adapters_use_sibling_candidate_and_fail_if_missing(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'git-bin').mkdir()
            for src,dest in ((SUP/'git-bin/git',p/'git-bin/git'),(SUP/'pilot-git.sh',p/'pilot-git.sh')):dest.write_bytes(src.read_bytes());dest.chmod(0o755)
            for body in ('import sys;print("candidate");sys.exit(17)\n',None):
                impl=p/'pilot_git.py'
                if body:impl.write_text(body)
                else:impl.unlink()
                for argv in ([str(p/'git-bin/git'),'status'],['bash','-c','source "$1"; git status','_',str(p/'pilot-git.sh')]):
                    r=subprocess.run(argv,capture_output=True,text=True)
                    self.assertEqual(r.returncode,17 if body else 2,r.stdout+r.stderr)
                    if body:self.assertIn('candidate',r.stdout)

    def test_G113_distinct_startless_attempts_survive_reused_round_and_mirroring(self):
        from nochange_metrics import collect
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);a=p/'a';b=p/'b'
            lines='2026-11-12T00:00:00Z [prep1] NOCHANGE class=scope pr=7 round=1 attempt='+ 'a'*32+'\n2026-11-12T00:01:00Z [prep1] NOCHANGE class=scope pr=7 round=1 attempt='+'b'*32+'\n'
            a.write_text(lines);b.write_text(lines)
            result=collect([a,b],datetime(2026,11,12,1,tzinfo=timezone.utc))
            self.assertEqual(result['nochange'],2);self.assertEqual(result['by_pr']['7']['count'],2)
            a.write_text('2026-11-12T00:00:00Z [prep1] NOCHANGE class=scope pr=7 round=1\n2026-11-12T00:01:00Z [prep1] NOCHANGE class=scope pr=7 round=1\n')
            result=collect([a],datetime(2026,11,12,1,tzinfo=timezone.utc));self.assertEqual(result['nochange'],2)
            self.assertTrue(result['ambiguous_attempts'])

    def test_G114_inventory_and_body_validation_are_shared(self):
        from lesson_inventory import inventory,encoded_lesson
        from health_invariants import lessons_alerts
        digest=load('c3_lessons',SUP/'lessons-digest.py')
        for text in ('','# only header','1. 12345678901234567890123456789012345678901234567890\n','2. '+'words '*12+'\n1. '+'words '*12):
            with self.assertRaises(ValueError):inventory(text)
            with self.assertRaises(ValueError):digest.digest(text)
            with tempfile.TemporaryDirectory() as d:
                path=Path(d)/'lessons';path.write_text(text);self.assertTrue(lessons_alerts(path))
        body='This lesson has enough substantive text to describe the whole rule. (2026-11-12)'
        text='55. '+body+'\n57. '+body+'\n'
        self.assertEqual([n for n,_ in inventory(text)],[55,57])
        with self.assertRaises(ValueError):encoded_lesson('x'*40+' (2026-11-12)' if False else '1234 '*10)

    def test_G119_missing_stale_future_governor_uses_bounded_shared_fallback(self):
        from governor_snapshot import decision,alerts
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'load-level'
            for raw in ('','LEVEL=green\nSLOTS=99\n', 'LEVEL=green\nSLOTS=5\nVITEST_WORKERS=4\nUPDATED=1\nSINCE=1\nGENERATION='+'a'*32+'\n', 'LEVEL=green\nSLOTS=5\nVITEST_WORKERS=4\nUPDATED=1100\nSINCE=1\nGENERATION='+'a'*32+'\n'):
                path.write_text(raw);self.assertTrue(alerts(path,now=1000));self.assertEqual(decision(path,now=1000)['slots'],2)
            path.write_text('LEVEL=green\nSLOTS=5\nVITEST_WORKERS=4\nUPDATED=990\nSINCE=1\nGENERATION='+'a'*32+'\n')
            self.assertFalse(alerts(path,now=1000));self.assertEqual(decision(path,now=1000)['workers'],4)

    def test_G122_completed_cache_generations_are_bounded(self):
        from merged_inventory import inventory
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            for i in range(12):inventory(p,f'{i:040x}',lambda since:[],now=1000+i)
            self.assertLessEqual(len(list(p.glob('*.json.gz'))),3)
            self.assertLessEqual(sum(x.stat().st_size for x in p.glob('*.json.gz')),32*1024*1024)

    def test_G122_cache_writer_lock_cannot_block_independent_observation(self):
        import fcntl
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with (root/'.inventory.lock').open('a') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX)
                script='import sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]);from merged_inventory import inventory;print(inventory(Path(sys.argv[2]),"a"*40,lambda since:[],now=1000))'
                child=subprocess.Popen([sys.executable,'-c',script,str(SUP),d],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
                try:
                    try:out,err=child.communicate(timeout=5)
                    except subprocess.TimeoutExpired:self.fail('cache writer lock blocked an independent observation')
                    self.assertEqual(child.returncode,0,err);self.assertEqual(out.strip(),'[]')
                finally:
                    if child.poll() is None:child.kill();child.communicate()

if __name__=='__main__':unittest.main()
