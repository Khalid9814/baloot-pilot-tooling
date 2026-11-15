"""Hosted actual producer framing and retained bad-source delivery isolation."""
import json
import subprocess
import time
from types import SimpleNamespace
import unittest

from sup.tests import test_notification_backlog as backlog_fixture
from sup.tests.test_notification_journal import Provider
from sup.tests.test_notification_publication import context
from watchdog_parts import observations,deadlines,publication
from watchdog_parts.notification_source import MAGIC,decode_source


class Framing(unittest.TestCase):
    setUp=backlog_fixture.Backlog.setUp
    cli=backlog_fixture.Backlog.cli
    wrapper=backlog_fixture.Backlog.wrapper
    import_lines=backlog_fixture.Backlog.import_lines

    def late_api_response(self,eid):
        event=self.store.event(eid);record=self.store.channel(eid,'telegram');attempt=self.store.directory(eid)/record['attempt']
        attempt.mkdir(exist_ok=True);(attempt/'chat').write_text('-100')
        (attempt/'response').write_text(json.dumps(dict(ok=True,result=dict(message_id=99,text='Baloot: '+event['message'],chat=dict(id=-100))))+'\n200')

    def test_actual_observation_deadline_publisher_preserves_blank_lines_as_one_message(self):
        scope=context(self.pilot);scope['alerts']={};diagnostic='first error\n\nadditional diagnostic'
        adapter=SimpleNamespace(run=lambda *a,**k:subprocess.CompletedProcess(a,7,'',diagnostic))
        with self.assertRaises(RuntimeError) as raised:
            observations.sh(dict(external_deadline=time.monotonic()+10,time=time,subprocess=adapter),'fixture command')
        scope.update(signal=SimpleNamespace(ITIMER_REAL=0,setitimer=lambda *_:None),detector_started=None,
            history=SimpleNamespace(finish=lambda *_:None))
        deadlines.detector_failed(scope,'fixture-detector',raised.exception)
        expected='CRITICAL: '+scope['alerts']['fixture-detector'][1]
        self.assertIn(diagnostic,expected);publication.publish(scope,True)
        raw=(self.store.w/'outbox.txt').read_bytes()
        self.assertTrue(raw.startswith(MAGIC.encode()));self.assertEqual(len(raw.splitlines()),1)
        self.assertEqual(decode_source(raw),[expected])
        result=self.cli('import',self.pilot);self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(len(self.store.ids()),1);eid=self.store.ids()[0]
        self.assertEqual(self.store.event(eid)['message'],expected)
        result=self.wrapper();self.assertEqual(result.returncode,0,result.stderr)
        event=json.loads((self.store.root/'history'/eid/'event.json').read_text())
        self.assertEqual(event['message'],expected)
        self.assertEqual(self.log.read_text().splitlines().count('notify'),1)
        self.assertEqual(self.log.read_text().splitlines().count('wake'),1)
        self.assertFalse(list((self.store.root/'queue').iterdir()))

    def test_actual_shell_spool_frames_multiline_message_before_import(self):
        message='CRITICAL: shell first\n\nshell additional diagnostic'
        source=self.script.read_text();start=source.index('spool_alert() {');end=source.index('\n}',start)+2
        code='A="$PILOT"; delivery="$A/sup/watchdog_parts/notification_delivery.py"; spool="$A/baloot-state/watchdog/spool"\nmkdir -p "$spool"\n'+source[start:end]+'\nspool_alert "$MESSAGE"\n'
        result=subprocess.run(['bash','-c',code],env=dict(self.env,PILOT=str(self.pilot),MESSAGE=message),capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        files=list((self.store.w/'spool').glob('*.txt'));self.assertEqual(len(files),1)
        self.assertEqual(decode_source(files[0].read_bytes()),[message])
        result=self.cli('import',self.pilot);self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual([self.store.event(e)['message'] for e in self.store.ids()],[message])
        result=self.wrapper();self.assertEqual(result.returncode,0,result.stderr)
        history=list((self.store.root/'history').iterdir());self.assertEqual(len(history),1)
        self.assertEqual(json.loads((history[0]/'event.json').read_text())['message'],message)

    def test_bad_legacy_queue_is_retained_while_unrelated_journal_and_new_sources_deliver(self):
        old='CRITICAL: retained previous unknown';self.import_lines([old]);eid=self.store.ids()[0]
        tg=Provider('telegram');tg.outcomes[old]='unknown'
        self.assertFalse(self.store.deliver('telegram',tg));self.assertTrue(self.store.deliver('wake',Provider('wake')))
        bad=self.store.root/'queue'/('f'*32+'.txt');raw=b'WARNING: legacy first\n\nWARNING: legacy second\n';bad.write_bytes(raw)
        from watchdog_parts.notification_delivery import append_outbox
        append_outbox(self.store.w,['WARNING: unrelated healthy source'])
        result=self.wrapper();self.assertNotEqual(result.returncode,0)
        self.assertIn('retained',result.stderr);self.assertEqual(bad.read_bytes(),raw)
        self.assertEqual(len(list((self.store.root/'history').iterdir())),1)
        self.assertEqual(self.store.channel(eid,'telegram')['status'],'reserved')
        self.assertEqual(self.log.read_text().splitlines(),['notify'])
        tickets=list((self.store.root/'escalations').glob('source-*.json'));self.assertTrue(tickets)
        first={p.name:p.read_bytes() for p in tickets}
        self.late_api_response(eid);result=self.wrapper();self.assertNotEqual(result.returncode,0)
        self.assertEqual(bad.read_bytes(),raw);self.assertEqual(len(list((self.store.root/'history').iterdir())),2)
        self.assertEqual(self.store.ids(),[]);self.assertEqual(self.log.read_text().splitlines(),['notify'])
        self.assertEqual({p.name:p.read_bytes() for p in tickets},first)
        self.assertEqual(len(tg.calls),1)

    def test_dangling_pending_link_is_retained_with_empty_and_deliverable_journals(self):
        pending=self.store.w/'pending.txt';outside=self.pilot/'missing-outside';pending.symlink_to(outside)
        from sup.tests.health_fixture import install_health
        install_health(self.pilot)
        (self.pilot/'watchdog.py').write_text('pass\n')
        manager=self.pilot/'bin/systemd-run';manager.write_text('#!/bin/sh\nexit 0\n');manager.chmod(0o755)
        def tick():
            result=subprocess.run(['bash',str(self.script)],cwd=self.pilot,env=self.env,capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr)
            return result
        for result in (self.cli('import',self.pilot),self.wrapper()):
            self.assertNotEqual(result.returncode,0);self.assertTrue(pending.is_symlink())
            self.assertEqual(pending.readlink(),outside);self.assertFalse(outside.exists())
            self.assertEqual(self.store.ids(),[]);self.assertFalse(self.log.exists())
        tick();self.assertTrue(pending.is_symlink());self.assertFalse(self.log.exists())
        self.assertTrue(list((self.store.root/'escalations').glob('source-*.json')))
        # An explicit private repair removes the broken link; a real new input
        # creates an authoritative event before another malformed projection.
        pending.unlink();self.import_lines(['WARNING: independent valid journal']);eid=self.store.ids()[0]
        pending.unlink();pending.symlink_to(outside)
        for _ in range(2):
            tick()
            self.assertTrue(pending.is_symlink());self.assertEqual(pending.readlink(),outside)
            self.assertFalse(outside.exists());self.assertEqual(self.store.channel(eid,'telegram')['status'],'confirmed')
        self.assertEqual(self.log.read_text().splitlines(),['notify'])
        self.assertIn('delivery pending; retained for retry',(self.pilot/'baloot-log.txt').read_text())

    def test_empty_symlinked_spool_is_not_invented_as_complete_absence(self):
        self.import_lines(['WARNING: independent journal'])
        outside=self.pilot/'outside';outside.mkdir();(self.store.w/'spool').symlink_to(outside)
        result=self.wrapper();self.assertNotEqual(result.returncode,0)
        self.assertEqual(list(outside.iterdir()),[])
        self.assertEqual(self.log.read_text().splitlines(),['notify'])
        self.assertTrue(list((self.store.root/'escalations').glob('source-*.json')))

    def test_oversized_legacy_pending_cannot_prevent_valid_journal_channel_receipts(self):
        message='CRITICAL: valid existing journal';self.import_lines([message]);eid=self.store.ids()[0]
        pending=self.store.w/'pending.txt';raw=b'WARNING: oversized legacy '+b'x'*(600*1024)+b'\n';pending.write_bytes(raw)
        for _ in range(2):
            result=self.wrapper();self.assertNotEqual(result.returncode,0)
            self.assertEqual(pending.read_bytes(),raw)
            self.assertEqual(self.store.channel(eid,'telegram')['status'],'confirmed')
            self.assertEqual(self.store.channel(eid,'wake')['status'],'confirmed')
        self.assertEqual(self.log.read_text().splitlines().count('notify'),1)
        self.assertEqual(self.log.read_text().splitlines().count('wake'),1)
        self.assertTrue(list((self.store.root/'escalations').glob('source-*.json')))


if __name__=='__main__':unittest.main()
