"""Hosted accumulated real publisher checkpoints and stable bounded handoff."""
import datetime as dt
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from sup.tests import test_notification_backlog as backlog_fixture
from sup.tests.test_notification_journal import Provider
from sup.tests.test_notification_publication import context
from watchdog_parts import notification_batches as batching,notification_delivery as n
from watchdog_parts.publication import publish
from watchdog_parts.notification_source import decode_source,encode_source


class Batches(unittest.TestCase):
    setUp=backlog_fixture.Backlog.setUp
    cli=backlog_fixture.Backlog.cli
    wrapper=backlog_fixture.Backlog.wrapper
    import_lines=backlog_fixture.Backlog.import_lines

    def test_six_hundred_real_publisher_checkpoint_messages_import_deliver_and_keep_cooldown(self):
        scope=context(self.pilot);scope['alerts']={};scope['sources']={}
        messages=['checkpoint-'+str(i)+('\n\ncomplete diagnostic' if i%7==0 else '') for i in range(600)]
        for checkpoint in range(3):
            for index in range(checkpoint*200,(checkpoint+1)*200):
                key='incident-'+str(index);scope['alerts'][key]=('CRIT',messages[index]);scope['sources'][key]='fixture-detector'
            publish(scope,False)
        publish(scope,True)
        raw=(self.store.w/'outbox.txt').read_bytes();expected=['CRITICAL: '+m for m in messages]
        self.assertLess(len(raw),n.MAX_BYTES);self.assertEqual(decode_source(raw,limit=None),expected)
        with self.assertRaises(ValueError):decode_source(raw)
        imported=self.cli('import',self.pilot);self.assertEqual(imported.returncode,0,imported.stderr)
        ids=self.store.ids();self.assertEqual(len(ids),600)
        self.assertEqual({self.store.event(e)['message'] for e in ids},set(expected))
        parents=list((self.store.root/'imports').glob('*.batches'));self.assertEqual(len(parents),1)
        parent=json.loads(parents[0].read_text())
        self.assertTrue(parent['complete']);self.assertEqual((parent['records'],parent['unique_records'],parent['batches']),(600,600,3))
        self.assertLess(parents[0].stat().st_size,1024)
        receipts=list((self.store.root/'imports').glob('*.done'));self.assertEqual(len(receipts),3)
        self.assertTrue(all(len(json.loads(p.read_text())['events'])<=256 and p.stat().st_size<n.MAX_BYTES for p in receipts))
        self.assertFalse(list((self.store.root/'queue').iterdir()))
        tg=Provider('telegram');wake=Provider('wake');tg.outcomes={expected[0]:'unknown',expected[599]:'unknown'}
        self.assertFalse(self.store.deliver('telegram',tg));self.assertTrue(self.store.deliver('wake',wake))
        self.assertEqual((len(tg.calls),len(wake.calls)),(600,600))
        first=self.wrapper();self.assertNotEqual(first.returncode,0)
        self.assertFalse(self.log.exists(),'confirmed channels and unknown effects cannot resend')
        unknown=self.store.ids();self.assertEqual(len(unknown),2)
        for index,eid in enumerate(unknown):
            record=self.store.channel(eid,'telegram');attempt=self.store.directory(eid)/record['attempt'];attempt.mkdir(exist_ok=True)
            (attempt/'chat').write_text('-100')
            (attempt/'response').write_text(json.dumps(dict(ok=True,result=dict(message_id=index+1,
                text='Baloot: '+self.store.event(eid)['message'],chat=dict(id=-100))))+'\n200')
        second=self.wrapper();self.assertEqual(second.returncode,0,second.stderr)
        self.assertEqual(self.store.ids(),[]);history=list((self.store.root/'history').iterdir());self.assertEqual(len(history),600)
        for directory in history:
            self.assertEqual(json.loads((directory/'telegram.json').read_text())['status'],'confirmed')
            self.assertEqual(json.loads((directory/'wake.json').read_text())['status'],'confirmed')
        self.assertFalse(self.log.exists());self.assertEqual((len(tg.calls),len(wake.calls)),(600,600))
        frozen_parent={p.name:p.read_bytes() for p in parents}
        scope['now']+=dt.timedelta(minutes=5);publish(scope,True)
        self.assertFalse((self.store.w/'outbox.txt').exists())
        result=self.cli('import',self.pilot);self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(self.store.ids(),[]);self.assertEqual(len(json.loads((self.store.w/'state.json').read_text())),600)
        self.assertEqual(frozen_parent,{p.name:p.read_bytes() for p in (self.store.root/'imports').glob('*.batches')})

    def test_crashes_between_child_receipts_and_parent_completion_restart_without_replay(self):
        for boundary in ('child-receipt','before-parent-complete','after-parent-complete','queue-unlink'):
            with self.subTest(boundary=boundary):
                # A distinct private root for each crash boundary.
                temporary=self.pilot/boundary;store=n.Delivery(temporary)
                lines=['CRITICAL: '+str(i) for i in range(257)]+['CRITICAL: 0']
                n.append_outbox(store.w,lines);raw=(store.w/'outbox.txt').read_bytes()
                original=store.import_raw;save=batching.save;unlink=Path.unlink;fired=[]
                def child(source,payload):
                    result=original(source,payload)
                    if boundary=='child-receipt' and not fired:fired.append(True);raise OSError('after child receipt')
                    return result
                def journal(path,value,**kwargs):
                    if path.suffix=='.batches' and value['complete'] and not fired and boundary in ('before-parent-complete','after-parent-complete'):
                        fired.append(True)
                        if boundary=='after-parent-complete':save(path,value,**kwargs)
                        raise OSError(boundary)
                    return save(path,value,**kwargs)
                def remove(path,*args,**kwargs):
                    if boundary=='queue-unlink' and path.parent==store.root/'queue' and not fired:
                        fired.append(True);raise OSError('before queue unlink')
                    return unlink(path,*args,**kwargs)
                with patch.object(store,'import_raw',side_effect=child),patch.object(batching,'save',side_effect=journal),patch.object(Path,'unlink',new=remove),self.assertRaises(OSError):
                    store.ingest()
                self.assertTrue(fired);queued=list((store.root/'queue').glob('*.txt'));self.assertEqual(len(queued),1)
                self.assertEqual(queued[0].read_bytes(),raw)
                tg=Provider('telegram');wake=Provider('wake')
                self.assertTrue(store.deliver('telegram',tg));self.assertTrue(store.deliver('wake',wake));store.project()
                # Earlier child events may be fully archived before replaying the
                # source. Their exact child receipts still prevent a new send.
                resumed=n.Delivery(temporary);resumed.ingest()
                self.assertTrue(resumed.deliver('telegram',tg));self.assertTrue(resumed.deliver('wake',wake));resumed.project()
                self.assertEqual(resumed.ids(),[]);self.assertEqual(len(list((resumed.root/'history').iterdir())),257)
                self.assertEqual((len(tg.calls),len(wake.calls)),(257,257))
                parent=list((resumed.root/'imports').glob('*.batches'));self.assertEqual(len(parent),1)
                self.assertTrue(json.loads(parent[0].read_text())['complete']);self.assertLess(parent[0].stat().st_size,1024)
                self.assertEqual(list((resumed.root/'queue').iterdir()),[])
                # Independent later publication of identical text remains a new
                # occurrence; coalescence is bounded to this immutable source.
                n.append_outbox(resumed.w,['CRITICAL: 0']);resumed.ingest();self.assertEqual(len(resumed.ids()),1)
                self.assertTrue(resumed.deliver('telegram',tg));self.assertTrue(resumed.deliver('wake',wake))
                self.assertEqual((len(tg.calls),len(wake.calls)),(258,258))

    def test_batch_manifest_refuses_changed_source_bytes_before_any_new_child(self):
        lines=['WARNING: stable-'+str(i) for i in range(257)];n.append_outbox(self.store.w,lines)
        original=self.store.import_raw;calls=[]
        def crash(source,raw):
            result=original(source,raw);calls.append(source);raise OSError('after first child')
        with patch.object(self.store,'import_raw',side_effect=crash),self.assertRaises(OSError):self.store.ingest()
        queued=next((self.store.root/'queue').glob('*.txt'));raw=queued.read_bytes()
        manifests={p.name:p.read_bytes() for p in (self.store.root/'imports').glob('*.batches')}
        receipts={p.name:p.read_bytes() for p in (self.store.root/'imports').glob('*.done')}
        queued.write_bytes(raw+encode_source(['WARNING: changed source']))
        with self.assertRaisesRegex(ValueError,'manifest identity'):self.store.ingest()
        self.assertEqual(len(self.store.ids()),256);self.assertEqual(len(calls),1)
        self.assertEqual({p.name:p.read_bytes() for p in (self.store.root/'imports').glob('*.batches')},manifests)
        self.assertEqual({p.name:p.read_bytes() for p in (self.store.root/'imports').glob('*.done')},receipts)
        queued.write_bytes(raw);self.store.ingest();self.assertEqual(len(self.store.ids()),257)
        self.assertEqual(list((self.store.root/'queue').iterdir()),[])

    def test_unframed_or_malformed_large_sources_stay_retained_without_blocking_other_journal(self):
        self.import_lines(['WARNING: independent journal'])
        legacy=b''.join(('WARNING: legacy-'+str(i)+'\n').encode() for i in range(257))
        malformed=encode_source(['WARNING: framed-'+str(i) for i in range(256)])+b'@baloot-notification-v1 {}\n'
        for index,raw in enumerate((legacy,malformed)):
            path=self.store.root/'queue'/((str(index+1)*32)+'.txt');path.write_bytes(raw)
        result=self.wrapper();self.assertNotEqual(result.returncode,0)
        self.assertEqual(self.log.read_text().splitlines(),['notify'])
        self.assertEqual(len(list((self.store.root/'history').iterdir())),1)
        self.assertEqual(self.store.ids(),[])
        self.assertEqual(sorted(p.read_bytes() for p in (self.store.root/'queue').glob('*.txt')),sorted((legacy,malformed)))
        self.assertEqual(list((self.store.root/'imports').glob('*.batches')),[])
        self.assertTrue(list((self.store.root/'escalations').glob('source-*.json')))


if __name__=='__main__':unittest.main()
