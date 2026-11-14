import contextlib; from sup.checks.baloot_source import read_baloot
import fcntl
import importlib.util
import io
import json
import json
import multiprocessing
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from owner_requests import Requests,TTL
from sup.tests.test_enforce_0d import row
import merge_slot
SUP=Path(__file__).resolve().parents[1]

def reserve_child(state,pipe):
    r=row(2,owner_merge=True);pipe.send('starting')
    Requests(state,100000).reserve(r,'MERGE-APPROVAL',[r]);pipe.send('reserved')

class RequestBoundaries(unittest.TestCase):
    def test_reservation_waits_for_actual_merge_lock(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d)/'state';state.mkdir()
            with (Path(d)/'.baloot.lock').open('a') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX)
                ctx=multiprocessing.get_context('spawn');parent,child=ctx.Pipe()
                p=ctx.Process(target=reserve_child,args=(state,child));p.start()
                try:
                    self.assertEqual(parent.recv(),'starting')
                    early=parent.poll(.3)
                    fcntl.flock(lock,fcntl.LOCK_UN)
                    self.assertTrue(parent.poll(5));self.assertEqual(parent.recv(),'reserved')
                    p.join(5);self.assertEqual(p.exitcode,0)
                    self.assertFalse(early,'reservation entered during merge PUT transaction')
                finally:
                    if p.is_alive():p.terminate();p.join()
                    parent.close();child.close()

    def test_changed_and_expired_successor_retire_and_allow_new_request(self):
        for change in ['head','red','expired']:
            with self.subTest(change=change),tempfile.TemporaryDirectory() as d:
                q=Requests(Path(d)/'state',100000);r=row(2,task_code='CI-READY-2-P1B3B')
                q.reserve(r,'OWN-RULESET-PRE',[r]);q.decision([r],dict(pr=2,head=r['head']))
                if change=='head':r['head']='b'*40
                elif change=='red':r['green']=False
                else:q.now+=TTL
                self.assertIsNone(q.decision([r])['next'])
                self.assertTrue(q.load()['retired'])
                r['head']='c'*40;r['green']=True
                q.reserve(r,'OWN-RULESET-PRE',[r]);self.assertEqual(q.decision([r])['pause'],'OWN-RULESET-PRE')

    def test_ruleset_successor_overrides_shell_priority_filter(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d)/'state';state.mkdir();q=Requests(state,100000)
            r=row(2,task_code='CI-READY-2-P1B3B');q.reserve(r,'OWN-RULESET-PRE',[r]);q.decision([r],dict(pr=2,head=r['head']))
            out=io.StringIO()
            with patch.object(merge_slot,'collect',return_value=[row(1,priority=True),r]),patch.object(merge_slot,'ruleset_execution',return_value=dict(pr=2,head=r['head'])),patch.object(merge_slot.time,'time',return_value=100001),contextlib.redirect_stdout(out):
                self.assertEqual(merge_slot.main(['order','--state',str(state)]),0)
            self.assertEqual((state/'owner-merge-priority').read_text().strip(),'2')
            import subprocess
            line=next(l for l in read_baloot(SUP.parent/'baloot.sh').splitlines() if l.startswith('_owner_next='))
            script='S="$1"; prio=1; _ordered="$2"; '+line+'; for cand in $_ordered; do [ -n "$prio" ] && [ "$cand" != "$prio" ] && continue; echo "$cand"; break; done'
            result=subprocess.run(['bash','-c',script,'_',str(state),out.getvalue()],capture_output=True,text=True)
            self.assertEqual(result.stdout.strip(),'2')

    def test_owner_ask_runs_without_plan_and_reserves_pause(self):
        spec=importlib.util.spec_from_file_location('ask_fix',SUP/'owner-ask.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
        with tempfile.TemporaryDirectory() as d:
            state=Path(d)/'state';state.mkdir();r=row(2,owner_merge=True)
            # Stub only network collection/wake; execute the real main, outbox and request writer.
            with patch.object(sys,'argv',['owner-ask.py','--plan',d+'/missing','--state',str(state),'--outbox',d+'/outbox']),patch.object(m,'collect',return_value=[r]),patch.object(m,'ruleset_execution',return_value=None),patch.object(m.subprocess,'call',return_value=0),patch.object(m.subprocess,'run'):
                self.assertEqual(m.main(),0)
            self.assertEqual(Requests(state,9999999999).load()['active']['kind'],'MERGE-APPROVAL')
            self.assertIn('MERGE-APPROVAL',(Path(d)/'outbox').read_text())

    def test_expired_successor_reasks_same_head_and_rejects_old_execution(self):
        with tempfile.TemporaryDirectory() as d:
            q=Requests(Path(d)/'state',100000);r=row(2,task_code='CI-READY-2-P1B3B')
            q.reserve(r,'OWN-RULESET-PRE',[r]);old=dict(pr=2,head=r['head'],recorded_at=q.now)
            q.decision([r],old);q.now+=TTL
            self.assertIsNone(q.decision([r],old)['next'])
            self.assertIsNone(q.current_execution([r],old))
            q.reserve(r,'OWN-RULESET-PRE',[r])
            self.assertEqual(q.decision([r],old)['pause'],'OWN-RULESET-PRE')
            q.now+=1;new=dict(old,recorded_at=q.now)
            self.assertEqual(q.decision([r],new)['next'],2)

    def test_owner_ask_re_requests_changed_ruleset_head_with_old_execution(self):
        spec=importlib.util.spec_from_file_location('ask_changed',SUP/'owner-ask.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
        with tempfile.TemporaryDirectory() as d:
            state=Path(d)/'state';state.mkdir();plan=Path(d)/'plan'
            plan.write_text(json.dumps(dict(slices=[],execution_policy={})))
            r=row(2,task_code='CI-READY-2-P1B3B',ruleset_ready=True)
            q=Requests(state,100000);q.reserve(r,'OWN-RULESET-PRE',[r]);old=dict(pr=2,head=r['head'])
            q.decision([r],old);r['head']='b'*40
            with patch.object(sys,'argv',['owner-ask.py','--plan',str(plan),'--state',str(state),'--outbox',d+'/outbox']),patch.object(m.time,'time',return_value=100001),patch.object(m,'collect',return_value=[r]),patch.object(m,'ruleset_execution',return_value=old),patch.object(m.subprocess,'run'):
                self.assertEqual(m.main(),0)
            active=Requests(state,100002).load()['active']
            self.assertEqual((active['kind'],active['head']),('OWN-RULESET-PRE',r['head']))

    def test_actual_lock_guard_put_sequence_serializes_reservation(self):
        import subprocess
        text=read_baloot(SUP.parent/'baloot.sh');lines=text.splitlines()
        locking='\n'.join(next(l for l in lines if l.startswith(prefix)) for prefix in ['exec 9>','flock -n 9'])
        start=text.index('  if (\n    flock -x 7',text.index('# Final guard refreshes'))
        end=text.index('; then',text.index('  ) 7>"$S/.claimlock.mutex"',start))+len('; then')
        put=text[start:end]+'\n :\nelse exit 1; fi\n'
        start=text.index('slot_merge_intent() {');end=text.index('\n}',start)+2
        intent=text[start:end]

        with tempfile.TemporaryDirectory() as d:
            state=Path(d)/'state';state.mkdir()
            script='D="$1"; W="$1"; S="$1/state"; R=fixture; pr=7; GATE_SHA='+('a'*40)+'; '+locking+'\n'+intent+'\nmerge_slot_yield() { echo guarded; read -r continue_merge; }; gh() { echo PUT >> "$W/events"; }; merge_slot_yield || exit 0; D="$2"; '+put
            proc=subprocess.Popen(['bash','-c',script,'_',d,str(SUP.parent)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            ctx=multiprocessing.get_context('spawn');parent,child=ctx.Pipe();worker=ctx.Process(target=reserve_child,args=(state,child))
            try:
                self.assertEqual(proc.stdout.readline().strip(),'guarded')
                worker.start();self.assertTrue(parent.poll(5));self.assertEqual(parent.recv(),'starting')
                early=parent.poll(.3)
                out,err=proc.communicate('go\n',timeout=5);self.assertEqual(proc.returncode,0,err)
                self.assertTrue(parent.poll(5));self.assertEqual(parent.recv(),'reserved')
                self.assertFalse(early,'owner pause was reserved between final guard and actual PUT')
                self.assertEqual((Path(d)/'events').read_text().strip(),'PUT')
                self.assertEqual(json.loads((state/'slot-merge-intent-7.json').read_text()),dict(pr=7,head='a'*40))
                worker.join(5);self.assertEqual(worker.exitcode,0)
            finally:
                if proc.poll() is None:proc.kill();proc.wait()
                if worker.pid and worker.is_alive():worker.terminate();worker.join()
                parent.close();child.close()
