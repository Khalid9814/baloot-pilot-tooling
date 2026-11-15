"""Hosted occurrence/channel crash and import regressions; no live destinations."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
from watchdog_parts import notification_delivery as n


class Provider:
    """A private provider which writes its own exact terminal acknowledgement."""
    def __init__(self,channel):self.channel=channel;self.calls=[];self.outcomes={};self.proofs={};self.atomic=n.save
    def prepare(self,event):return dict(status='ready')
    def send(self,event,record,directory):
        self.calls.append(event['id']);outcome=self.outcomes.get(event['message'],'confirmed')
        if outcome=='crash':raise KeyboardInterrupt('after remote acceptance, before receipt')
        if outcome=='unknown':return
        target=directory/record['attempt'];target.mkdir(exist_ok=True)
        self.atomic(target/'provider.json',dict(event=event['id'],channel=self.channel,attempt=record['attempt'],
            message_sha256=event['message_sha256'],status=outcome,retryable=True,retry_at=0))
    def reconcile(self,event,record,directory):
        path=directory/record['attempt']/'provider.json'
        if not path.exists():return None
        value=json.loads(path.read_text())
        if any(value.get(k)!=v for k,v in dict(event=event['id'],channel=self.channel,attempt=record['attempt'],message_sha256=event['message_sha256']).items()):return None
        return value
    def late(self,store,eid):
        event=store.event(eid);record=store.channel(eid,self.channel);directory=store.directory(eid)/record['attempt'];directory.mkdir(exist_ok=True)
        self.atomic(directory/'provider.json',dict(event=eid,channel=self.channel,attempt=record['attempt'],message_sha256=event['message_sha256'],status='confirmed'))


class Journal(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.pilot=Path(temporary.name)/'pilot';self.store=n.Delivery(self.pilot)
        self.tg=Provider('telegram');self.wake=Provider('wake')
    def submit(self,*lines):
        n.append_outbox(self.store.w,list(lines));self.store.ingest();return self.store.ids()
    def test_partial_channel_and_second_event_failure_survive_restart_without_duplicate_success(self):
        ids=self.submit('CRITICAL: first','CRITICAL: second');self.wake.outcomes['CRITICAL: second']='unknown'
        self.assertTrue(self.store.deliver('telegram',self.tg));self.assertFalse(self.store.deliver('wake',self.wake))
        self.assertEqual(len(self.tg.calls),2);self.assertEqual(len(self.wake.calls),2)
        restarted=n.Delivery(self.pilot)
        self.assertTrue(restarted.deliver('telegram',self.tg));self.assertFalse(restarted.deliver('wake',self.wake))
        self.assertEqual(len(self.tg.calls),2);self.assertEqual(len(self.wake.calls),2)
        self.assertTrue(list((self.store.root/'escalations').glob('*.json')))
        blocked=next(e for e in ids if self.store.event(e)['message'].endswith('second'))
        self.wake.late(restarted,blocked);self.assertTrue(restarted.deliver('wake',self.wake));restarted.project()
        self.assertFalse((self.store.w/'pending.txt').exists());self.assertEqual(len(self.wake.calls),2)
        self.assertFalse(list((self.store.root/'escalations').glob('*.json')))
    def test_crash_after_provider_receipt_before_journal_commit_recovers_without_send(self):
        eid=self.submit('WARNING: receipt before journal')[0];save=n.save
        def crashing(path,value,**kwargs):
            if path.name=='telegram.json' and value.get('status')=='confirmed':raise OSError('crash after receipt')
            return save(path,value,**kwargs)
        with patch.object(n,'save',side_effect=crashing),self.assertRaises(OSError):self.store.deliver('telegram',self.tg)
        self.assertEqual(self.store.channel(eid,'telegram')['status'],'reserved')
        self.assertTrue(n.Delivery(self.pilot).deliver('telegram',self.tg));self.assertEqual(len(self.tg.calls),1)
    def test_crash_before_receipt_is_unknown_then_late_positive_proof_reconciles(self):
        eid=self.submit('WARNING: postcommit unknown')[0];self.tg.outcomes['WARNING: postcommit unknown']='crash'
        with self.assertRaises(KeyboardInterrupt):self.store.deliver('telegram',self.tg)
        self.assertFalse(n.Delivery(self.pilot).deliver('telegram',self.tg));self.assertEqual(len(self.tg.calls),1)
        self.tg.late(self.store,eid);self.assertTrue(self.store.deliver('telegram',self.tg));self.assertEqual(len(self.tg.calls),1)
    def test_import_crashes_before_or_after_import_receipt_do_not_duplicate_events(self):
        for boundary in ('before','after'):
            with self.subTest(boundary=boundary):
                n.append_outbox(self.store.w,['WARNING: '+boundary]);save=n.save;unlink=Path.unlink
                def crash_save(path,value,**kw):
                    if boundary=='before' and path.suffix=='.done':raise OSError('before imported receipt')
                    return save(path,value,**kw)
                def crash_unlink(path,*args,**kw):
                    if boundary=='after' and path.parent==self.store.root/'queue':raise OSError('after imported receipt')
                    return unlink(path,*args,**kw)
                with patch.object(n,'save',side_effect=crash_save),patch.object(Path,'unlink',new=crash_unlink),self.assertRaises(OSError):self.store.ingest()
                self.store.ingest()
        self.assertEqual(len(self.store.ids()),2)
        self.assertEqual({self.store.event(e)['message'] for e in self.store.ids()},{'WARNING: before','WARNING: after'})
    def test_crash_before_event_directory_publication_reuses_durable_source_without_orphan_poison(self):
        n.append_outbox(self.store.w,['WARNING: staged']);rename=os.rename
        def crash(source,target):
            if Path(source).parent==self.store.root/'staging':raise OSError('before metadata publication')
            return rename(source,target)
        with patch.object(os,'rename',side_effect=crash),self.assertRaises(OSError):self.store.ingest()
        self.assertEqual(self.store.ids(),[])
        self.store.ingest();self.assertEqual(len(self.store.ids()),1)
    def test_partial_line_is_retained_and_never_concatenated_with_a_new_alert(self):
        out=self.store.w/'outbox.txt';out.write_bytes(b'WARNING: incomplete')
        self.store.ingest();self.assertEqual(self.store.ids(),[]);self.assertEqual(out.read_bytes(),b'WARNING: incomplete')
        with self.assertRaisesRegex(ValueError,'partial'):n.append_outbox(self.store.w,['WARNING: unrelated'])
        out.write_bytes(out.read_bytes()+b'\n');self.store.ingest()
        self.assertEqual(len(self.store.ids()),1);self.assertEqual(self.store.event(self.store.ids()[0])['message'],'WARNING: incomplete')
    def test_late_producer_append_waits_for_import_lock_and_enters_next_source_generation(self):
        n.append_outbox(self.store.w,['WARNING: first']);rename=os.rename;thread=[];done=threading.Event()
        def append():n.append_outbox(self.store.w,['WARNING: late']);done.set()
        def racing(source,target):
            if Path(source)==self.store.w/'outbox.txt':
                worker=threading.Thread(target=append);thread.append(worker);worker.start()
                self.assertFalse(done.wait(.05),'source writer bypassed the import mutex')
            return rename(source,target)
        with patch.object(os,'rename',side_effect=racing):self.store.ingest()
        for worker in thread:worker.join(2);self.assertFalse(worker.is_alive())
        self.store.ingest();self.assertEqual({self.store.event(e)['message'] for e in self.store.ids()},{'WARNING: first','WARNING: late'})
    def test_project_waits_for_source_lock_and_preserves_late_source_append(self):
        self.submit('WARNING: original');self.assertTrue(self.store.deliver('telegram',self.tg))
        workers=[];done=threading.Event()
        def append():n.append_outbox(self.store.w,['WARNING: during projection']);done.set()
        def unlink(path,*args,**kwargs):
            if path==self.store.w/'pending.txt':
                worker=threading.Thread(target=append);workers.append(worker);worker.start()
                self.assertFalse(done.wait(.05),'append bypassed the projection mutex')
            return original(path,*args,**kwargs)
        original=Path.unlink
        with patch.object(Path,'unlink',new=unlink):self.store.project()
        for worker in workers:worker.join(2);self.assertFalse(worker.is_alive())
        self.store.ingest()
        self.assertEqual([self.store.event(e)['message'] for e in self.store.ids()],['WARNING: during projection'])
    def test_unexpected_append_after_import_is_retained_instead_of_unlinked(self):
        n.append_outbox(self.store.w,['WARNING: stable']);original=self.store.import_raw
        def changed(source,raw):
            result=original(source,raw);(self.store.root/'queue'/(source+'.txt')).write_bytes(raw+b'WARNING: unexpected\n');return result
        with patch.object(self.store,'import_raw',side_effect=changed),self.assertRaisesRegex(ValueError,'changed after import'):self.store.ingest()
        self.assertTrue(any(b'unexpected' in p.read_bytes() for p in (self.store.root/'queue').glob('*.txt')))
    def test_concurrent_completion_during_projection_save_cannot_mint_a_legacy_occurrence(self):
        eid=self.submit('CRITICAL: concurrently completed')[0]
        self.assertTrue(self.store.deliver('wake',self.wake));save=n.save;results=[]
        def concurrent(path,value,**kwargs):
            if path==self.store.w/'pending.txt':
                worker=threading.Thread(target=lambda:results.append(self.store.deliver('telegram',self.tg)))
                worker.start();worker.join(2);self.assertFalse(worker.is_alive())
            return save(path,value,**kwargs)
        with patch.object(n,'save',side_effect=concurrent):self.store.project()
        self.assertEqual(results,[True]);self.assertEqual(self.store.ids(),[eid])
        self.assertIn('concurrently completed',(self.store.w/'pending.txt').read_text())
        self.store.ingest();self.assertTrue(self.store.deliver('telegram',self.tg));self.store.project()
        self.assertEqual(self.store.ids(),[]);self.assertTrue((self.store.root/'history'/eid).exists())
        self.assertEqual((len(self.tg.calls),len(self.wake.calls)),(1,1))
    def test_restored_terminal_projection_snapshot_never_mints_another_occurrence(self):
        eid=self.submit('WARNING: historical projection')[0];pending=self.store.w/'pending.txt';stale=pending.read_bytes()
        self.assertTrue(self.store.deliver('telegram',self.tg));self.store.project()
        receipts={p.name:p.read_bytes() for p in (self.store.root/'imports').iterdir()}
        pending.write_bytes(stale);self.store.ingest()
        self.assertEqual(self.store.ids(),[]);self.assertFalse(pending.exists())
        self.assertTrue(self.store.deliver('telegram',self.tg));self.assertEqual(len(self.tg.calls),1)
        self.assertTrue((self.store.root/'history'/eid).exists())
        self.assertEqual({p.name:p.read_bytes() for p in (self.store.root/'imports').iterdir()},receipts)
    def test_old_unbound_legacy_projection_snapshot_is_retained_without_minting(self):
        message='WARNING: legacy view snapshot';eid=self.submit(message)[0]
        self.assertTrue(self.store.deliver('telegram',self.tg));self.store.project()
        pending=self.store.w/'pending.txt';raw=(n.HEADER+message+'\n').encode();pending.write_bytes(raw)
        with self.assertRaisesRegex(ValueError,'unbound legacy projection'):self.store.ingest()
        self.assertEqual(pending.read_bytes(),raw);self.assertEqual(self.store.ids(),[])
        self.assertTrue((self.store.root/'history'/eid).exists());self.assertEqual(len(self.tg.calls),1)
        self.assertTrue(list((self.store.root/'escalations').glob('source-*.json')))
    def test_derived_view_is_not_producer_authority_but_later_real_identical_message_is_independent(self):
        message='WARNING: same text remains a new real occurrence';first=self.submit(message)[0]
        raw=(self.store.w/'pending.txt').read_bytes()[len(n.HEADER.encode()):]
        self.assertTrue(self.store.deliver('telegram',self.tg));self.store.project()
        (self.store.w/'outbox.txt').write_bytes(raw)
        with self.assertRaisesRegex(ValueError,'not producer authority'):self.store.ingest()
        self.assertEqual(self.store.ids(),[]);self.assertEqual(len(list((self.store.root/'history').iterdir())),1)
        self.assertTrue(any(p.read_bytes()==raw for p in (self.store.root/'queue').iterdir()))
        n.append_outbox(self.store.w,[message])
        with self.assertRaisesRegex(ValueError,'not producer authority'):self.store.ingest()
        self.assertEqual(len(self.store.ids()),1);self.assertNotEqual(self.store.ids()[0],first)
        self.assertTrue(self.store.deliver('telegram',self.tg));self.store.project()
        self.assertEqual(len(self.tg.calls),2);self.assertEqual(len(list((self.store.root/'history').iterdir())),2)
    def test_later_identical_occurrence_after_terminal_archive_is_a_new_notification(self):
        first=self.submit('WARNING: repeat')[0];self.assertTrue(self.store.deliver('telegram',self.tg));self.store.project()
        self.assertTrue((self.store.root/'history'/first).exists());self.assertFalse(self.store.ids())
        second=self.submit('WARNING: repeat')[0];self.assertNotEqual(first,second)
        self.assertTrue(self.store.deliver('telegram',self.tg));self.assertEqual(len(self.tg.calls),2)
    def test_verified_rejection_retry_is_separate_from_unknown_and_bounded(self):
        eid=self.submit('WARNING: refused')[0];self.tg.outcomes['WARNING: refused']='rejected'
        for _ in range(3):self.assertFalse(self.store.deliver('telegram',self.tg))
        self.assertFalse(self.store.deliver('telegram',self.tg));self.assertEqual(len(self.tg.calls),3)
        self.assertEqual(self.store.channel(eid,'telegram')['attempts'],3)
    def test_wrong_terminal_identity_cannot_confirm_an_unknown_attempt(self):
        eid=self.submit('WARNING: wrong proof')[0];self.tg.outcomes['WARNING: wrong proof']='unknown'
        self.assertFalse(self.store.deliver('telegram',self.tg));self.tg.late(self.store,eid)
        record=self.store.channel(eid,'telegram');path=self.store.directory(eid)/record['attempt']/'provider.json'
        value=json.loads(path.read_text());value['attempt']='wrong';path.write_text(json.dumps(value))
        self.assertFalse(self.store.deliver('telegram',self.tg));self.assertEqual(len(self.tg.calls),1)
    def test_incomplete_legacy_pending_append_remains_visible_without_erasing_known_events(self):
        self.submit('WARNING: first');pending=self.store.w/'pending.txt'
        pending.write_bytes(pending.read_bytes()+b'WARNING: partial')
        self.store.ingest();self.store.project();self.assertTrue(pending.read_bytes().endswith(b'partial'))
        pending.write_bytes(pending.read_bytes()+b'\n');self.store.ingest()
        self.assertEqual({self.store.event(e)['message'] for e in self.store.ids()},{'WARNING: first','WARNING: partial'})
    def test_nonregular_or_symlinked_input_is_retained_without_delivery(self):
        out=self.store.w/'outbox.txt';target=self.pilot/'outside';target.write_text('WARNING: outside\n');out.symlink_to(target)
        with self.assertRaises((OSError,ValueError)):self.store.ingest()
        self.assertTrue(out.is_symlink());self.assertFalse(self.store.ids())
    def test_malformed_reserved_attempt_is_retained_without_a_replacement_send(self):
        eid=self.submit('WARNING: broken attempt')[0];self.tg.outcomes['WARNING: broken attempt']='unknown'
        self.assertFalse(self.store.deliver('telegram',self.tg))
        path=self.store.directory(eid)/'telegram.json';row=json.loads(path.read_text());row.pop('attempt')
        path.write_text(json.dumps(row))
        with self.assertRaisesRegex(ValueError,'attempt identity'):self.store.deliver('telegram',self.tg)
        self.assertEqual(len(self.tg.calls),1)
    def test_changed_message_or_severity_cannot_reuse_a_prior_occurrence_identity(self):
        eid=self.submit('WARNING: exact event')[0];path=self.store.directory(eid)/'event.json'
        value=json.loads(path.read_text());value.update(message='CRITICAL: different',channels=['telegram','wake'],message_sha256=n.sha(b'CRITICAL: different'))
        path.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError,'event identity'):self.store.deliver('telegram',self.tg)
        self.assertEqual(self.tg.calls,[])


if __name__=='__main__':unittest.main()
