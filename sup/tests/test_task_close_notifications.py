"""Hosted stable terminal enqueue/replay through the actual PR78 journal.

Provider is an explicit private fake transport; this suite never targets TG or
wake. Developing this overlay uses AST only, not execution of this suite.
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
from task_close import accounting as a,notifications
from watchdog_parts import notification_delivery as delivery
from watchdog_parts.notification_source import encode_source
from sup.tests.test_notification_journal import Provider


class TerminalNotifications(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.pilot=Path(temporary.name)/'pilot';self.state=self.pilot/'baloot-state'
        (self.state/'task-leases').mkdir(parents=True)
        live=patch.dict(os.environ,BALOOT2_SHADOW='0');live.start();self.addCleanup(live.stop)
        self.task=dict(task_code='S1',generation='1'*32,packet='TASK_CODE: S1\n',branch='codex/s1',
                       phase='bound',pr=7,run='/fixture/run')
        self.event,self.counted=self.merge(7,'a'*40,'b'*40)

    def merge(self,pr,head,merge):
        self.task['pr']=pr
        (self.state/'task-leases/S1.json').write_text(json.dumps(self.task))
        generation=a.admit(self.state,pr,self.task['run'],a.REPO,self.task['branch'],head)['generation']
        a.marker(self.state,pr,generation,'reviewed',head)
        a.merge_intent(self.state,pr,generation,head,a.REPO)
        identity=dict(repo=a.REPO,task_code='S1',generation=self.task['generation'],
                      packet_sha256=hashlib.sha256(self.task['packet'].encode()).hexdigest(),pr=pr,
                      branch=self.task['branch'],head=head,base_repo=a.REPO,base_ref='main',
                      terminal='merged',merge_sha=merge)
        event=dict(schema='task-terminal-event/v1',id=a.digest(identity),identity=identity)
        a.store(self.state,'.task-close/events/'+event['id']+'.json',event)
        a.retire(self.state,event)
        return event,a.commit(self.state,event)

    def test_replay_even_accounted_false_returns_same_actual_import_receipt(self):
        first=notifications.emit(self.state,self.event,self.counted)
        repeated=notifications.emit(self.state,self.event,a.commit(self.state,self.event))
        self.assertEqual(first['status'],'enqueued');self.assertEqual(first,repeated)
        self.assertEqual(len(first['receipts']),1)
        row=first['receipts'][0]
        self.assertEqual(json.loads(Path(row['path']).read_text()),row['receipt'])
        store=delivery.Delivery(self.pilot)
        self.assertEqual(store.ids(),row['receipt']['events'])
        self.assertEqual(store.event(store.ids()[0])['message'],'✅ اندمج PR #7 (1/1000)')

    def test_confirmed_archived_occurrence_replay_cannot_mint_another(self):
        first=notifications.emit(self.state,self.event,self.counted)
        store=delivery.Delivery(self.pilot);provider=Provider('telegram')
        self.assertTrue(store.deliver('telegram',provider));store.project()
        self.assertEqual(store.ids(),[])
        again=notifications.emit(self.state,self.event,a.commit(self.state,self.event))
        self.assertEqual(first['receipts'][0]['receipt'],again['receipts'][0]['receipt'])
        self.assertEqual(store.ids(),[]);self.assertEqual(len(provider.calls),1)
        eid=first['receipts'][0]['receipt']['events'][0]
        self.assertEqual(store.directory(eid).parent,store.root/'history')
        self.assertEqual(again['receipts'][0]['channels'][eid]['telegram']['status'],'confirmed')

    def test_reserved_unknown_channel_is_preserved_without_resend(self):
        first=notifications.emit(self.state,self.event,self.counted)
        store=delivery.Delivery(self.pilot);provider=Provider('telegram');eid=store.ids()[0]
        provider.outcomes[store.event(eid)['message']]='unknown'
        self.assertFalse(store.deliver('telegram',provider));before=store.channel(eid,'telegram')
        again=notifications.emit(self.state,self.event,a.commit(self.state,self.event))
        self.assertEqual(before,store.channel(eid,'telegram'))
        self.assertEqual(again['receipts'][0]['channels'][eid]['telegram']['status'],'reserved')
        self.assertFalse(store.deliver('telegram',provider));self.assertEqual(len(provider.calls),1)
        self.assertEqual(first['receipts'][0]['receipt'],again['receipts'][0]['receipt'])

    def test_crash_after_event_before_import_done_recovers_same_source(self):
        save=delivery.save
        def crash(path,value,**kwargs):
            if path.suffix=='.done':raise OSError('before stable source import receipt')
            return save(path,value,**kwargs)
        with patch.object(delivery,'save',side_effect=crash),self.assertRaises(OSError):
            notifications.emit(self.state,self.event,self.counted)
        store=delivery.Delivery(self.pilot)
        self.assertEqual(len(list((store.root/'events').iterdir())),1)
        replay=notifications.emit(self.state,self.event,a.commit(self.state,self.event))
        self.assertEqual(len(store.ids()),1)
        self.assertEqual(store.ids(),replay['receipts'][0]['receipt']['events'])

    def test_crash_after_import_done_before_caller_receipt_is_idempotent(self):
        with patch.object(notifications,'receipt',side_effect=OSError('caller interrupted')),self.assertRaises(OSError):
            notifications.emit(self.state,self.event,self.counted)
        replay=notifications.emit(self.state,self.event,a.commit(self.state,self.event))
        self.assertEqual(len(delivery.Delivery(self.pilot).ids()),1)
        self.assertEqual(len(replay['receipts'][0]['receipt']['events']),1)

    def test_message_count_freezes_before_import_and_later_count_changes(self):
        with patch.object(delivery.Delivery,'import_raw',side_effect=OSError('before journal import')),self.assertRaises(OSError):
            notifications.emit(self.state,self.event,self.counted)
        self.task['generation']='2'*32
        later,later_counted=self.merge(8,'c'*40,'d'*40)
        self.assertEqual(later_counted['count'],2)
        replay=notifications.emit(self.state,self.event,a.commit(self.state,self.event))
        store=delivery.Delivery(self.pilot);eid=replay['receipts'][0]['receipt']['events'][0]
        self.assertEqual(store.event(eid)['message'],'✅ اندمج PR #7 (1/1000)')
        self.assertEqual(notifications.emit(self.state,later,later_counted)['status'],'enqueued')

    def test_goal_uses_one_semantic_occurrence_across_physical_merges_and_replays(self):
        first=notifications.emit(self.state,self.event,self.counted,goal=1)
        self.task['generation']='2'*32
        later,counted=self.merge(8,'c'*40,'d'*40)
        second=notifications.emit(self.state,later,counted,goal=1)
        self.assertEqual(len(first['receipts']),2);self.assertEqual(len(second['receipts']),2)
        self.assertEqual(first['receipts'][1]['receipt'],second['receipts'][1]['receipt'])
        store=delivery.Delivery(self.pilot)
        self.assertEqual(len(store.ids()),3)
        messages=[store.event(eid)['message'] for eid in store.ids()]
        self.assertEqual(messages.count('🏁 اكتملت التجربة: 1 PRs اندمجت'),1)

    def test_terminal_helper_does_not_install_permanent_body_dedup(self):
        first=notifications.emit(self.state,self.event,self.counted)
        store=delivery.Delivery(self.pilot);eid=first['receipts'][0]['receipt']['events'][0]
        message=store.event(eid)['message'];provider=Provider('telegram')
        store.deliver('telegram',provider);store.project()
        # A genuine different existing producer source retains PR78 semantics.
        with delivery.locked(store.w/'.notification-source.lock'):
            later=store.import_raw('f'*64,encode_source([message]))
        self.assertNotEqual(later,[eid]);self.assertEqual(len(store.ids()),1)

    def test_unknown_held_or_noneligible_count_emits_nothing(self):
        for counted in (dict(status='accounting-reconciliation-required',count=None,physical_id=None),
                        dict(status='ok',count=None,physical_id=self.counted['physical_id']),
                        dict(status='ok',count=1,physical_id=None)):
            with self.subTest(counted=counted):
                self.assertEqual(notifications.emit(self.state,self.event,counted)['status'],'skipped')
        self.assertFalse((self.state/'watchdog').exists())
        self.assertFalse((self.state/'.task-close/notifications').exists())

    def test_forged_physical_or_count_cannot_enqueue(self):
        for changes in (dict(physical_id='f'*64),dict(count=9999)):
            counted=dict(self.counted,**changes)
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                notifications.emit(self.state,self.event,counted)
        self.assertFalse((self.state/'watchdog').exists())

    def test_canonical_event_change_is_refused_before_source_import(self):
        event=copy.deepcopy(self.event);event['identity']['pr']=8
        with self.assertRaises(ValueError):notifications.emit(self.state,event,self.counted)
        self.assertFalse((self.state/'watchdog').exists())

    def test_shadow_does_not_reserve_frozen_message_or_source(self):
        with patch.dict(os.environ,BALOOT2_SHADOW='1'):
            self.assertEqual(notifications.emit(self.state,self.event,self.counted)['status'],'shadow')
        self.assertFalse((self.state/'.task-close/notifications').exists())
        self.assertFalse((self.state/'watchdog').exists())

    def test_existing_pending_publication_recovered_before_terminal_import(self):
        from watchdog_parts import notification_publication as publication
        store=delivery.Delivery(self.pilot);save=publication.save
        def crash(path,value,**kwargs):
            if path.name=='state.json':raise OSError('publisher state interruption')
            return save(path,value,**kwargs)
        with patch.object(publication,'save',side_effect=crash),self.assertRaises(OSError):
            publication.commit_publication(store.w,['WARNING: existing producer'],{'existing':{'value':1}})
        self.assertTrue((store.w/'.notification-publication.json').exists())
        notifications.emit(self.state,self.event,self.counted)
        self.assertFalse((store.w/'.notification-publication.json').exists())
        self.assertEqual(json.loads((store.w/'state.json').read_text()),{'existing':{'value':1}})
        store.ingest()
        self.assertEqual(len(store.ids()),2)


if __name__=='__main__':unittest.main()
