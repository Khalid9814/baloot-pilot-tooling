"""Actual tg/wake source paths against private fake provider binaries only."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
from watchdog_parts.notification_delivery import Delivery,append_outbox
from watchdog_parts.notification_transport import Adapter
from sup.tests.notification_fixture import configure_channels,late_wake_success


class Transports(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.pilot=Path(temporary.name)/'pilot';(self.pilot/'sup').mkdir(parents=True)
        self.log=self.pilot/'calls';self.failure=self.pilot/'fail';configure_channels(self.pilot,self.log,self.failure)
        self.store=Delivery(self.pilot)
        self.env=patch.dict(os.environ,dict(PATH=str(self.pilot/'bin')+':'+os.environ['PATH'],BALOOT_NOTIFY='1',WAKE_TIMEOUT='1'))
        self.env.start();self.addCleanup(self.env.stop)
    def submit(self,message='CRITICAL: private notification'):
        append_outbox(self.store.w,[message]);self.store.ingest();return self.store.ids()[0]
    def calls(self,name):return self.log.read_text().splitlines().count(name) if self.log.exists() else 0
    def test_actual_sender_response_identity_confirms_each_channel_once(self):
        eid=self.submit()
        self.assertTrue(self.store.deliver('telegram',Adapter(self.pilot,'telegram')))
        self.assertTrue(self.store.deliver('wake',Adapter(self.pilot,'wake')))
        self.assertEqual((self.calls('notify'),self.calls('wake')),(1,1))
        self.assertTrue(Delivery(self.pilot).deliver('telegram',Adapter(self.pilot,'telegram')))
        self.assertTrue(Delivery(self.pilot).deliver('wake',Adapter(self.pilot,'wake')))
        self.assertEqual((self.calls('notify'),self.calls('wake')),(1,1))
        row=self.store.channel(eid,'telegram');receipt=json.loads((self.store.directory(eid)/row['attempt']/'terminal.json').read_text())
        self.assertEqual((receipt['message_id'],receipt['chat_id']),(10,-100))
    def test_optional_disabled_telegram_has_no_reservation_or_sender_read(self):
        eid=self.submit('WARNING: optional')
        with patch.dict(os.environ,{'BALOOT_NOTIFY':'0'}),patch('watchdog_parts.notification_transport.read',side_effect=AssertionError('disabled must not read sender/config')):
            self.assertTrue(self.store.deliver('telegram',Adapter(self.pilot,'telegram')))
        row=self.store.channel(eid,'telegram');self.assertEqual(row['status'],'disabled');self.assertNotIn('attempt',row)
        self.assertEqual(self.calls('notify'),0)
    def test_missing_optional_configuration_preserves_original_disabled_policy(self):
        self.submit('WARNING: unconfigured');(self.pilot/'telegram.env').unlink()
        self.assertTrue(self.store.deliver('telegram',Adapter(self.pilot,'telegram')))
        self.assertEqual(self.calls('notify'),0)
    def test_rejection_response_retries_after_receipt_backoff_without_replaying_wake(self):
        eid=self.submit();self.failure.touch()
        self.assertFalse(self.store.deliver('telegram',Adapter(self.pilot,'telegram')))
        self.assertTrue(self.store.deliver('wake',Adapter(self.pilot,'wake')))
        row=self.store.channel(eid,'telegram');self.assertEqual(row['status'],'rejected');self.assertEqual(row['http_status'],429)
        self.assertGreaterEqual(row['retry_at'],row['started']+60)
        self.assertFalse(self.store.deliver('telegram',Adapter(self.pilot,'telegram')));self.assertEqual(self.calls('notify'),1)
        self.failure.unlink()
        from sup.tests.notification_fixture import make_retry_due
        make_retry_due(self.pilot)
        self.assertTrue(self.store.deliver('telegram',Adapter(self.pilot,'telegram')))
        self.assertTrue(self.store.deliver('wake',Adapter(self.pilot,'wake')))
        self.assertEqual((self.calls('notify'),self.calls('wake')),(2,1))
        self.assertFalse(list((self.store.root/'escalations').glob('*.json')))
    def test_long_provider_retry_after_is_never_shortened_to_local_fifteen_minutes(self):
        curl=self.pilot/'bin/curl';curl.write_text(curl.read_text().replace('retry_after=1','retry_after=3600'))
        eid=self.submit('WARNING: long provider backoff');self.failure.touch();adapter=Adapter(self.pilot,'telegram')
        self.assertFalse(self.store.deliver('telegram',adapter));row=self.store.channel(eid,'telegram')
        self.assertEqual(row['retry_at'],row['response_received_at']+3600)
        self.failure.unlink()
        for elapsed in (901,3599):
            with self.subTest(elapsed=elapsed),patch('watchdog_parts.notification_delivery.time.time',return_value=row['response_received_at']+elapsed):
                self.assertFalse(self.store.deliver('telegram',adapter));self.assertEqual(self.calls('notify'),1)
        with patch('watchdog_parts.notification_delivery.time.time',return_value=row['retry_at']+1):
            self.assertTrue(self.store.deliver('telegram',adapter))
        self.assertEqual(self.calls('notify'),2)
    def test_reobserving_same_rejection_cannot_extend_its_receipt_based_retry_clock(self):
        eid=self.submit('WARNING: limited');self.failure.touch();adapter=Adapter(self.pilot,'telegram')
        self.assertFalse(self.store.deliver('telegram',adapter));first=self.store.channel(eid,'telegram')
        with patch('watchdog_parts.notification_delivery.time.time',return_value=first['retry_at']-1):
            self.assertFalse(self.store.deliver('telegram',adapter))
        self.assertEqual(self.store.channel(eid,'telegram')['retry_at'],first['retry_at'])
        self.failure.unlink()
        with patch('watchdog_parts.notification_delivery.time.time',return_value=first['retry_at']+1):
            self.assertTrue(self.store.deliver('telegram',adapter))
        self.assertEqual(self.calls('notify'),2)
    def test_missing_wake_session_is_not_started_and_invalid_budget_has_no_reservation(self):
        eid=self.submit();session=self.pilot/'baloot-state/supervisor-session';session.unlink()
        self.assertFalse(self.store.deliver('wake',Adapter(self.pilot,'wake')));self.assertIsNone(self.store.channel(eid,'wake'))
        session.write_text('fixture-session')
        with patch.dict(os.environ,{'WAKE_TIMEOUT':'999'}):
            self.assertFalse(self.store.deliver('wake',Adapter(self.pilot,'wake')));self.assertIsNone(self.store.channel(eid,'wake'))
        self.assertEqual(self.calls('wake'),0)
    def test_client_nonzero_after_possible_acceptance_never_resends_then_late_receipt_recovers(self):
        self.submit();client=self.pilot/'bin/claude'
        client.write_text('#!/bin/bash\necho wake >> '+str(self.log)+'\nexit 7\n');client.chmod(0o755)
        self.assertFalse(self.store.deliver('wake',Adapter(self.pilot,'wake')))
        client.write_text('#!/bin/bash\necho wake >> '+str(self.log)+'\nexit 0\n')
        self.assertFalse(Delivery(self.pilot).deliver('wake',Adapter(self.pilot,'wake')));self.assertEqual(self.calls('wake'),1)
        late_wake_success(self.pilot)
        self.assertTrue(self.store.deliver('wake',Adapter(self.pilot,'wake')));self.assertEqual(self.calls('wake'),1)
    def test_wrong_api_text_or_destination_cannot_confirm_even_with_success_exit(self):
        eid=self.submit('WARNING: wrong response');adapter=Adapter(self.pilot,'telegram')
        self.assertTrue(self.store.deliver('telegram',adapter));row=self.store.channel(eid,'telegram')
        directory=self.store.directory(eid)/row['attempt'];response=directory/'response'
        for change in (dict(text='different'),dict(chat=dict(id=-999))):
            result=dict(message_id=10,text='Baloot: WARNING: wrong response',chat=dict(id=-100));result.update(change)
            response.write_text(json.dumps(dict(ok=True,result=result))+'\n200')
            self.assertIsNone(adapter.reconcile(self.store.event(eid),row,directory.parent))
    def test_five_xx_and_truncated_response_are_unknown_not_rejection(self):
        eid=self.submit('WARNING: server ambiguous');adapter=Adapter(self.pilot,'telegram')
        self.assertTrue(self.store.deliver('telegram',adapter));row=self.store.channel(eid,'telegram');directory=self.store.directory(eid)/row['attempt']
        for raw in (json.dumps(dict(ok=False,error_code=503))+'\n503','{"ok":true','x'*65537):
            (directory/'response').write_text(raw)
            self.assertIsNone(adapter.reconcile(self.store.event(eid),row,directory.parent))
    def test_inherited_curl_guard_is_not_bypassed_by_capture(self):
        self.submit('WARNING: guarded');adapter=Adapter(self.pilot,'telegram')
        guard='() { printf \'{ "ok": false }\\n200\'; }'
        with patch.dict(os.environ,{'BASH_FUNC_curl%%':guard}):
            self.assertFalse(self.store.deliver('telegram',adapter))
        self.assertEqual(self.calls('notify'),0)


if __name__=='__main__':unittest.main()
