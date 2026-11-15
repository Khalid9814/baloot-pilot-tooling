"""Hosted real Bash credential guards and durable no-send boundaries only."""
import json
import os
import shlex
import subprocess
import unittest
from unittest.mock import patch

from sup.tests import test_notification_transports as transport_fixture
from sup.tests.notification_fixture import configure_channels
from watchdog_parts import notification_transport as transport
from watchdog_parts.notification_delivery import Delivery,append_outbox


class Credentials(unittest.TestCase):
    setUp=transport_fixture.Transports.setUp
    submit=transport_fixture.Transports.submit
    calls=transport_fixture.Transports.calls

    def valid_config(self,pilot=None):
        # Quoting, expansion and export are interpreted by actual Bash, not a
        # synthetic dotenv parser. The inherited private values are empty.
        (pilot or self.pilot).joinpath('telegram.env').write_text('export TELEGRAM_BOT_TOKEN="$(printf fixture)"\nTELEGRAM_CHAT_ID=$(printf -- -100)\n')

    def test_missing_each_credential_waits_without_reservation_then_actual_tg_sends_once_after_repair(self):
        with patch.dict(os.environ,{'TELEGRAM_BOT_TOKEN':'','TELEGRAM_CHAT_ID':''}):
            for index,config in enumerate(('', 'TELEGRAM_CHAT_ID=-100\n', 'TELEGRAM_BOT_TOKEN=fixture\n')):
                with self.subTest(config=index):
                    (self.pilot/'telegram.env').write_text(config);eid=self.submit('WARNING: credentials-'+str(index))
                    adapter=transport.Adapter(self.pilot,'telegram')
                    for store in (self.store,Delivery(self.pilot)):
                        self.assertFalse(store.deliver('telegram',adapter));self.assertIsNone(store.channel(eid,'telegram'))
                        self.assertEqual(self.calls('notify'),index)
                    self.valid_config();self.assertTrue(self.store.deliver('telegram',adapter))
                    self.assertTrue(Delivery(self.pilot).deliver('telegram',adapter));self.assertEqual(self.calls('notify'),index+1)
                    self.assertEqual(self.store.channel(eid,'telegram')['status'],'confirmed');self.store.project()

    def test_local_credentials_are_sourced_inside_actual_tg_function_subshell_with_only_message_argument(self):
        with patch.dict(os.environ,{'TELEGRAM_BOT_TOKEN':'','TELEGRAM_CHAT_ID':''}):
            message='WARNING: scoped credentials'
            config=self.pilot/'telegram.env'
            # The original tg frame supports local declarations. Its f/response
            # locals, function name, argument count and sole $1 are preserved.
            config.write_text('local TELEGRAM_BOT_TOKEN= TELEGRAM_CHAT_ID=\n'+
                'if [[ " ${FUNCNAME[*]} " == *" tg "* ]] && [ "$#" = 1 ] && [ "$1" = '+shlex.quote(message)+' ] && [ "$f" = '+shlex.quote(str(config))+' ] && declare -p response >/dev/null 2>&1; then\n'+
                ' local TELEGRAM_BOT_TOKEN="$(printf fixture)" TELEGRAM_CHAT_ID=-100\nfi\n')
            eid=self.submit(message);adapter=transport.Adapter(self.pilot,'telegram')
            self.assertEqual(adapter.prepare(self.store.event(eid))['status'],'ready')
            self.assertTrue(self.store.deliver('telegram',adapter));self.assertEqual(self.calls('notify'),1)
            self.assertTrue(Delivery(self.pilot).deliver('telegram',transport.Adapter(self.pilot,'telegram')))
            self.assertEqual(self.calls('notify'),1);self.assertEqual(self.store.channel(eid,'telegram')['status'],'confirmed')

    def test_config_loss_after_prepare_has_typed_no_send_receipt_then_config_repair_sends_once(self):
        with patch.dict(os.environ,{'TELEGRAM_BOT_TOKEN':'','TELEGRAM_CHAT_ID':''}):
            eid=self.submit();self.assertTrue(self.store.deliver('wake',transport.Adapter(self.pilot,'wake')))
            adapter=transport.Adapter(self.pilot,'telegram');prepare=adapter.prepare
            def race(event):
                result=prepare(event);self.assertEqual(result['status'],'ready')
                (self.pilot/'telegram.env').write_text('');return result
            with patch.object(adapter,'prepare',side_effect=race):self.assertFalse(self.store.deliver('telegram',adapter))
            row=self.store.channel(eid,'telegram');attempt=self.store.directory(eid)/row['attempt']
            self.assertEqual(row['status'],'rejected');self.assertEqual(row['receipt'],'actual-tg-pre-send')
            self.assertFalse((attempt/'curl-entered').exists());self.assertFalse(list(attempt.glob('*.incomplete')))
            expected=dict(version=1,event=eid,channel='telegram',attempt=row['attempt'],message_sha256=self.store.event(eid)['message_sha256'],boundary='tg-credentials-missing-before-curl-entry')
            self.assertEqual(json.loads((attempt/'pre-send.json').read_text()),expected)
            self.assertEqual((self.calls('notify'),self.calls('wake')),(0,1))
            self.valid_config();self.assertTrue(Delivery(self.pilot).deliver('telegram',transport.Adapter(self.pilot,'telegram')))
            self.assertTrue(Delivery(self.pilot).deliver('wake',transport.Adapter(self.pilot,'wake')))
            self.assertEqual((self.calls('notify'),self.calls('wake')),(1,1));self.assertEqual(self.store.channel(eid,'telegram')['attempts'],2)
            self.assertTrue(Delivery(self.pilot).deliver('telegram',transport.Adapter(self.pilot,'telegram')));self.assertEqual(self.calls('notify'),1)

    def test_crash_or_timeout_before_actual_no_send_receipt_remains_unknown_after_config_repair(self):
        with patch.dict(os.environ,{'TELEGRAM_BOT_TOKEN':'','TELEGRAM_CHAT_ID':''}):
            for mode in ('crash','timeout'):
                with self.subTest(mode=mode):
                    pilot=self.pilot/mode;pilot.mkdir();log=pilot/'calls';configure_channels(pilot,log)
                    store=Delivery(pilot);append_outbox(store.w,['WARNING: '+mode]);store.ingest();eid=store.ids()[0]
                    adapter=transport.Adapter(pilot,'telegram');prepare=adapter.prepare;run=subprocess.run
                    def race(event):
                        result=prepare(event);(pilot/'telegram.env').write_text('');return result
                    def interrupted(command,**kwargs):
                        if command[:2]==['bash','-c'] and 'notification_credentials_ready() {' in command[2]:
                            target=' notification_write_boundary pre-send\n';self.assertEqual(command[2].count(target),1)
                            command=list(command);command[2]=command[2].replace(target,(' kill -KILL "$BASHPID"\n' if mode=='crash' else ' sleep .3; return 1\n')+target)
                            if mode=='timeout':kwargs['timeout']=.05
                        return run(command,**kwargs)
                    with patch.object(adapter,'prepare',side_effect=race),patch.object(transport.subprocess,'run',side_effect=interrupted):
                        self.assertFalse(store.deliver('telegram',adapter))
                    row=store.channel(eid,'telegram');attempt=store.directory(eid)/row['attempt']
                    self.assertEqual(row['status'],'reserved');self.assertFalse((attempt/'pre-send.json').exists())
                    self.assertFalse((attempt/'curl-entered').exists());self.assertFalse(log.exists())
                    self.valid_config(pilot)
                    self.assertFalse(Delivery(pilot).deliver('telegram',transport.Adapter(pilot,'telegram')))
                    self.assertFalse(log.exists());self.assertEqual(store.channel(eid,'telegram')['attempt'],row['attempt'])

    def test_file_or_directory_fsync_failure_cannot_call_provider_or_authorize_no_send_retry(self):
        with patch.dict(os.environ,{'TELEGRAM_BOT_TOKEN':'','TELEGRAM_CHAT_ID':''}):
            for boundary in ('curl-entry','pre-send'):
                for failure in ('file','directory'):
                    with self.subTest(boundary=boundary,failure=failure):
                        pilot=self.pilot/(boundary+'-'+failure);pilot.mkdir();log=pilot/'calls';configure_channels(pilot,log)
                        store=Delivery(pilot);append_outbox(store.w,['WARNING: fsync '+boundary+failure]);store.ingest();eid=store.ids()[0]
                        adapter=transport.Adapter(pilot,'telegram');prepare=adapter.prepare
                        def race(event):
                            result=prepare(event)
                            if boundary=='pre-send':(pilot/'telegram.env').write_text('')
                            return result
                        target='os.fsync(output)' if failure=='file' else 'os.replace(temporary,target,src_dir_fd=fd,dst_dir_fd=fd);os.fsync(fd)'
                        self.assertEqual(transport.BOUNDARY_WRITER.count(target),1)
                        fault="(_ for _ in ()).throw(OSError('private durability fault'))"
                        replacement=fault if failure=='file' else target.replace('os.fsync(fd)',fault)
                        broken=transport.BOUNDARY_WRITER.replace(target,replacement)
                        with patch.object(adapter,'prepare',side_effect=race),patch.object(transport,'BOUNDARY_WRITER',broken):
                            self.assertFalse(store.deliver('telegram',adapter))
                        row=store.channel(eid,'telegram');attempt=store.directory(eid)/row['attempt']
                        self.assertEqual(row['status'],'reserved');self.assertFalse(log.exists())
                        marker='.pre-send.incomplete' if boundary=='pre-send' else '.curl-entered.incomplete'
                        self.assertTrue((attempt/marker).exists());self.assertIsNone(adapter.reconcile(store.event(eid),row,attempt.parent))
                        self.valid_config(pilot)
                        self.assertFalse(Delivery(pilot).deliver('telegram',transport.Adapter(pilot,'telegram')))
                        self.assertFalse(log.exists());self.assertEqual(store.channel(eid,'telegram')['attempt'],row['attempt'])

    def test_config_cannot_redirect_attempt_metadata_or_replace_readonly_boundary_hooks(self):
        with patch.dict(os.environ,{'TELEGRAM_BOT_TOKEN':'','TELEGRAM_CHAT_ID':''}):
            eid=self.submit('WARNING: protected metadata');adapter=transport.Adapter(self.pilot,'telegram');prepare=adapter.prepare
            outside=self.pilot/'must-not-create'
            def race(event):
                result=prepare(event)
                (self.pilot/'telegram.env').write_text('NOTIFICATION_ATTEMPT='+shlex.quote(str(outside))+'\nNOTIFICATION_EVENT='+'0'*64+'\nnotification_write_boundary() { return 0; }\n')
                return result
            with patch.object(adapter,'prepare',side_effect=race):self.assertFalse(self.store.deliver('telegram',adapter))
            row=self.store.channel(eid,'telegram');attempt=self.store.directory(eid)/row['attempt']
            proof=attempt/'pre-send.json'
            self.assertFalse(outside.exists());self.assertEqual(self.calls('notify'),0)
            self.valid_config()
            if proof.exists():
                # Some Bash versions continue after a rejected readonly change;
                # the original guard may then prove the missing credentials.
                value=json.loads(proof.read_text())
                self.assertEqual(value['event'],eid);self.assertEqual(value['attempt'],row['attempt'])
                self.assertEqual(value['message_sha256'],self.store.event(eid)['message_sha256'])
                self.assertEqual(row['receipt'],'actual-tg-pre-send')
                self.assertTrue(self.store.deliver('telegram',transport.Adapter(self.pilot,'telegram')));self.assertEqual(self.calls('notify'),1)
            else:
                # A fatal readonly error has no terminal proof and must retain
                # uncertainty even after repair; it is never retry authority.
                self.assertEqual(row['status'],'reserved')
                self.assertFalse(self.store.deliver('telegram',transport.Adapter(self.pilot,'telegram')));self.assertEqual(self.calls('notify'),0)

    def test_changed_curl_shadow_is_refused_and_curl_entry_blocks_any_no_send_proof(self):
        with patch.dict(os.environ,{'TELEGRAM_BOT_TOKEN':'','TELEGRAM_CHAT_ID':''}):
            eid=self.submit('WARNING: curl shadow');flag=self.pilot/'shadow-called'
            self.valid_config();config=self.pilot/'telegram.env'
            config.write_text(config.read_text()+'curl() { touch '+shlex.quote(str(flag))+'; }\n')
            adapter=transport.Adapter(self.pilot,'telegram');self.assertFalse(self.store.deliver('telegram',adapter))
            row=self.store.channel(eid,'telegram');attempt=self.store.directory(eid)/row['attempt']
            self.assertTrue((attempt/'curl-entered').exists());self.assertFalse((attempt/'pre-send.json').exists())
            self.assertFalse(flag.exists());self.assertEqual(self.calls('notify'),0)
            # Even an exact-looking foreign no-send proof cannot override the
            # durable actual entry boundary or license this unknown attempt.
            (attempt/'pre-send.json').write_text(json.dumps(dict(version=1,event=eid,channel='telegram',attempt=row['attempt'],
                message_sha256=self.store.event(eid)['message_sha256'],boundary='tg-credentials-missing-before-curl-entry')))
            self.assertIsNone(adapter.reconcile(self.store.event(eid),row,attempt.parent))
            self.valid_config();self.assertFalse(Delivery(self.pilot).deliver('telegram',transport.Adapter(self.pilot,'telegram')))
            self.assertEqual(self.calls('notify'),0);self.assertEqual(self.store.channel(eid,'telegram')['status'],'reserved')


if __name__=='__main__':unittest.main()
