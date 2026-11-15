"""Hosted bounded projection with real CLI/wrapper and a larger durable journal."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
from watchdog_parts import notification_delivery as n
from sup.tests.notification_fixture import configure_channels
from sup.tests.test_notification_journal import Provider
from watchdog_parts.notification_source import decode_source,decode_projection


class Backlog(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.pilot=Path(temporary.name)/'pilot';(self.pilot/'sup').mkdir(parents=True)
        self.log=self.pilot/'calls';configure_channels(self.pilot,self.log)
        self.script=self.pilot/'watchdog.sh';self.script.write_text((SUP.parent/'watchdog.sh').read_text().replace('/home/khalid/work/baloot-autopilot3',str(self.pilot)))
        self.entry=self.pilot/'sup/watchdog_parts/notification_delivery.py';self.store=n.Delivery(self.pilot)
        self.env=dict(os.environ,PATH=str(self.pilot/'bin')+':'+os.environ['PATH'],BALOOT_NOTIFY='1',WAKE_TIMEOUT='1')

    def cli(self,*args):
        return subprocess.run([sys.executable,'-B',str(self.entry),*map(str,args)],cwd=self.pilot,
            env=self.env,capture_output=True,text=True,timeout=30)

    def wrapper(self):
        return subprocess.run(['bash',str(self.script),'--deliver',str(self.store.w/'pending.txt')],
            cwd=self.pilot,env=self.env,capture_output=True,text=True,timeout=70)

    def import_lines(self,lines):
        n.append_outbox(self.store.w,lines);result=self.cli('import',self.pilot)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_four_hundred_partial_events_remain_deliverable_beyond_projection_and_late_append_survives(self):
        messages=[(f'CRITICAL: backlog-{i:04d} '+'x'*1400)[:1400] for i in range(400)]
        tg=Provider('telegram');wake=Provider('wake');tg.outcomes={line:'unknown' for line in messages}
        for batch in (messages[:200],messages[200:]):
            self.import_lines(batch)
            # Existing attempts model a partial send/crash: wake has exact
            # terminal receipts; Telegram has a durable unconfirmed reservation.
            self.assertFalse(self.store.deliver('telegram',tg));self.assertTrue(self.store.deliver('wake',wake))
        self.assertGreater(len(('\n'.join(messages)+'\n').encode()),n.MAX_BYTES)
        pending=self.store.w/'pending.txt';raw=pending.read_bytes()
        self.assertLessEqual(len(raw),n.MAX_BYTES);self.assertTrue(raw.endswith(b'\n'))
        self.assertEqual(len(raw.decode().splitlines()[1:]),256)
        self.assertEqual(len(self.store.ids()),400)
        first=self.wrapper();self.assertNotEqual(first.returncode,0,first.stderr)
        self.assertEqual(len(self.store.ids()),400);self.assertFalse(self.log.exists())
        # Complete provider responses arrive late for every exact old attempt,
        # including the144 events absent from the compatibility projection.
        for index,eid in enumerate(self.store.ids()):
            event=self.store.event(eid);record=self.store.channel(eid,'telegram');attempt=self.store.directory(eid)/record['attempt']
            attempt.mkdir(exist_ok=True)
            (attempt/'chat').write_text('-100')
            (attempt/'response').write_text(json.dumps(dict(ok=True,result=dict(message_id=index+1,text='Baloot: '+event['message'],chat=dict(id=-100))))+'\n200')
        late='CRITICAL: producer append after recovered channel drain'
        trigger=self.pilot/'append-at-project';trigger.touch()
        # A private interpreter handoff inserts a real publisher append just
        # before the actual final project CLI, then execs the unchanged helper.
        shim=self.pilot/'bin/python3'
        shim.write_text('#!'+sys.executable+'\n'+'''import os,sys
from pathlib import Path
pilot=Path('''+repr(str(self.pilot))+''');trigger=pilot/'append-at-project'
if len(sys.argv)==5 and sys.argv[3]=='project' and trigger.exists():
 sys.path.insert(0,str(pilot/'sup'))
 from watchdog_parts.notification_delivery import append_outbox
 append_outbox(pilot/'baloot-state/watchdog',['''+repr(late)+'''])
 trigger.unlink()
os.execv(sys.executable,[sys.executable,*sys.argv[1:]])
''');shim.chmod(0o755)
        second=self.wrapper();self.assertEqual(second.returncode,0,second.stderr)
        self.assertFalse(trigger.exists());self.assertFalse(pending.exists());self.assertFalse(self.store.ids())
        self.assertEqual(len(list((self.store.root/'history').iterdir())),400)
        self.assertFalse(self.log.exists(),'neither confirmed wake nor late-positive Telegram may resend')
        self.assertEqual((len(tg.calls),len(wake.calls)),(400,400))
        self.assertEqual(decode_source((self.store.w/'outbox.txt').read_bytes()),[late])
        result=self.cli('import',self.pilot);self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual([self.store.event(e)['message'] for e in self.store.ids()],[late])
        self.assertEqual(len(list((self.store.root/'history').iterdir())),400)

    def test_byte_cap_keeps_whole_lines_and_all_authoritative_events_across_cli_restart(self):
        messages=[(f'WARNING: wide-{i:04d} '+'x'*16384)[:16384] for i in range(40)]
        self.import_lines(messages[:20]);self.import_lines(messages[20:])
        raw=(self.store.w/'pending.txt').read_bytes()
        self.assertLessEqual(len(raw),n.MAX_BYTES);self.assertTrue(raw.endswith(b'\n'))
        projected=[r['message'] for r in decode_projection(raw[len(n.HEADER.encode()):])]
        self.assertGreater(len(projected),0);self.assertLess(len(projected),len(messages))
        self.assertTrue(all(line in messages for line in projected))
        restarted=self.cli('import',self.pilot);self.assertEqual(restarted.returncode,0,restarted.stderr)
        self.assertEqual({self.store.event(e)['message'] for e in self.store.ids()},set(messages))

    def test_oversized_legacy_pending_is_retained_with_diagnostic_and_never_erased(self):
        pending=self.store.w/'pending.txt';raw=b'WARNING: legacy retained '+b'x'*(n.MAX_BYTES+1)+b'\n';pending.write_bytes(raw)
        for result in (self.cli('import',self.pilot),self.wrapper()):
            self.assertNotEqual(result.returncode,0)
            self.assertIn('notification delivery retained: ValueError',result.stderr)
            self.assertEqual(pending.read_bytes(),raw);self.assertEqual(self.store.ids(),[])
        self.assertFalse(list((self.store.root/'history').iterdir()))


if __name__=='__main__':unittest.main()
