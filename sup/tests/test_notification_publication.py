"""Actual publisher crash transaction retains one transition across delivery."""
import datetime as dt
import json
import os
from pathlib import Path
import re
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
from watchdog_parts import notification_delivery as n,notification_publication as transaction
from watchdog_parts.publication import publish
from sup.tests.test_notification_journal import Provider
from watchdog_parts.notification_source import decode_source,decode_projection


def context(pilot):
    state=pilot/'baloot-state';directory=state/'watchdog';directory.mkdir(parents=True,exist_ok=True)
    scope=dict(A=str(pilot),S=str(state),W=str(directory),Path=Path,json=json,os=os,re=re,
        now=dt.datetime(2026,11,15,tzinfo=dt.timezone.utc),alerts={'incident':('CRIT','same transition')},
        sources={'incident':'fixture-detector'},outcomes={'fixture-detector':'healthy'},inhibited_keys=set(),incidents={})
    scope['capture_source']=lambda:None
    scope['parse']=lambda value:dt.datetime.strptime(value,'%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=dt.timezone.utc)
    scope['mins']=lambda value:(scope['now']-value).total_seconds()/60
    return scope


class Publication(unittest.TestCase):
    def test_actual_publisher_crash_before_or_after_state_commit_cannot_republish_delivered_transition(self):
        with tempfile.TemporaryDirectory() as temporary:
            for boundary in ('before-state','after-state'):
                with self.subTest(boundary=boundary):
                    pilot=Path(temporary)/boundary;scope=context(pilot);store=n.Delivery(pilot)
                    tg=Provider('telegram');wake=Provider('wake');save=transaction.save
                    def crashing(path,value,**kwargs):
                        if path.name=='state.json':
                            if boundary=='after-state':save(path,value,**kwargs)
                            raise OSError('publisher crash '+boundary)
                        return save(path,value,**kwargs)
                    with patch.object(transaction,'save',side_effect=crashing),self.assertRaises(OSError):publish(scope,True)
                    self.assertEqual(decode_source((store.w/'outbox.txt').read_bytes()),['CRITICAL: same transition'])
                    self.assertTrue((store.w/'.notification-publication.json').exists())
                    # The next real handoff recovers publisher state before it
                    # can import, send and archive the transition.
                    store.ingest();self.assertEqual(len(store.ids()),1);first=store.ids()[0]
                    self.assertFalse((store.w/'.notification-publication.json').exists())
                    self.assertTrue(store.deliver('telegram',tg));self.assertTrue(store.deliver('wake',wake));store.project()
                    scope['now']+=dt.timedelta(minutes=5);publish(scope,True);store.ingest()
                    self.assertEqual(store.ids(),[]);self.assertFalse((store.w/'outbox.txt').exists())
                    self.assertEqual((len(tg.calls),len(wake.calls)),(1,1))
                    # This is not permanent text dedup: a legitimate later
                    # cooldown occurrence with identical text must be new.
                    scope['now']+=dt.timedelta(minutes=60);publish(scope,True);store.ingest()
                    self.assertEqual(len(store.ids()),1);self.assertNotEqual(store.ids()[0],first)
                    self.assertTrue(store.deliver('telegram',tg));self.assertTrue(store.deliver('wake',wake))
                    self.assertEqual((len(tg.calls),len(wake.calls)),(2,2))
    def test_direct_file_cli_recovers_pending_publication_before_source_import(self):
        with tempfile.TemporaryDirectory() as temporary:
            pilot=Path(temporary)/'pilot';scope=context(pilot)
            from sup.tests.notification_fixture import install_helpers
            install_helpers(pilot);save=transaction.save
            def crashing(path,value,**kwargs):
                if path.name=='state.json':raise OSError('before publisher state')
                return save(path,value,**kwargs)
            with patch.object(transaction,'save',side_effect=crashing),self.assertRaises(OSError):publish(scope,True)
            delivery=pilot/'sup/watchdog_parts/notification_delivery.py'
            # Exact production launch shape: a file path, not python -m or a
            # package import; only the copied qualified helper tree is needed.
            result=subprocess.run([sys.executable,'-B',str(delivery),'import',str(pilot)],
                cwd=temporary,env=dict(os.environ,PYTHONPATH=''),capture_output=True,text=True,timeout=10)
            self.assertEqual(result.returncode,0,result.stderr)
            store=n.Delivery(pilot);self.assertEqual(len(store.ids()),1)
            self.assertTrue((store.w/'pending.txt').read_bytes().startswith(n.HEADER.encode()))
            self.assertEqual([r['message'] for r in decode_projection((store.w/'pending.txt').read_bytes()[len(n.HEADER.encode()):])],['CRITICAL: same transition'])
            self.assertEqual(decode_projection((store.w/'pending.txt').read_bytes()[len(n.HEADER.encode()):])[0]['events'],store.ids())
            self.assertFalse((store.w/'.notification-publication.json').exists())
            row=json.loads((store.w/'state.json').read_text())
            self.assertEqual(row['incident']['msg'],'same transition')
    def test_actual_publisher_recovers_before_reading_dedup_state_when_no_handoff_precedes_restart(self):
        with tempfile.TemporaryDirectory() as temporary:
            pilot=Path(temporary)/'pilot';scope=context(pilot);save=transaction.save
            def crashing(path,value,**kwargs):
                if path.name=='state.json':raise OSError('before publisher state')
                return save(path,value,**kwargs)
            with patch.object(transaction,'save',side_effect=crashing),self.assertRaises(OSError):publish(scope,True)
            scope['now']+=dt.timedelta(minutes=5);publish(scope,True)
            self.assertEqual(decode_source((pilot/'baloot-state/watchdog/outbox.txt').read_bytes()),['CRITICAL: same transition'])
            store=n.Delivery(pilot);store.ingest();self.assertEqual(len(store.ids()),1)


if __name__=='__main__':unittest.main()
