"""Opt-in owner asks use the Bridge receipt as delivery authority.""";import hashlib, json, subprocess, time, threading, psutil, os;from contextlib import contextmanager;from types import SimpleNamespace;from unittest.mock import patch, Mock;from sup.tests import test_p0_28_owner_delivery as delivery_fixtures;from sup.tests.test_enforce_0d import row;from owner_requests import Requests, deliver_questions, publish_question
class FakeProcess:
    def __init__(self,stdout=b'',returncode=0,error=None):self.pid=os.getpid();self.stdout=stdout;self.returncode=returncode;self.error=error
    def communicate(self,timeout=None):
        if self.error:error,self.error=self.error,None;raise error
        return self.stdout,b''
    def kill(self):pass
class OwnerAsk(delivery_fixtures.OwnerDeliveryBoundary):
    def setUp(self):
        super().setUp();self.state.mkdir(parents=True,exist_ok=True);self.ask_script=self.state/'owner-ask-stub.sh';self.ask_script.write_text('#!/bin/bash\nexit 1\n');self.ask_script.chmod(0o700);self.script_patch=patch('owner_delivery.ask.script_path',return_value=self.ask_script);self.script_patch.start();self.addCleanup(self.script_patch.stop);self.launch_patch=patch('owner_delivery.ask._launch',side_effect=self.spawn);self.launch_patch.start();self.addCleanup(self.launch_patch.stop)
    def spawn(self,command,env=None):
        runner=subprocess.run
        if isinstance(runner,Mock):
            try:result=runner(command,env=env,check=False,capture_output=True,timeout=30)
            except subprocess.TimeoutExpired as error:return FakeProcess(error=error)
            return FakeProcess(result.stdout,result.returncode)
        return subprocess.Popen(command,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    @contextmanager
    def fresh_case(self):
        case=type(self)('test_opt_in_merge_ask_uses_exact_cli_and_bridge_receipt');case.setUp()
        try: yield case
        finally: case.doCleanups()
    def publish(self, kind='MERGE-APPROVAL', enabled=True, **row_fields):
        request=row(7,owner_merge=True,**row_fields)
        if kind=='GITHUB-APPROVAL':request=row(7,github=True,diff='d'*64,**row_fields)
        if kind=='OWN-RULESET-PRE':request=row(7,task_code='CI-READY-2-P1B3B',**row_fields)
        self.r=request;self.q._reserve(request,kind,[request])
        if enabled:(self.state/'owner-ask.enabled').touch()
        with delivery_fixtures.__dict__.get('defer_delivery',_defer)():publish_question(self.root/'outbox','Question','base-key',['fixture-wake'],state=self.state)
        return request
    def delivered(self, command, result=0, state='sent', stdout=True, **kwargs):
        self.probe_locks();key,question=command[2:4];qid=hashlib.sha256(key.encode()).hexdigest();qhash=hashlib.sha256(question.encode()).hexdigest()
        if state:
            (self.state/'owner-telegram-state.json').write_text(json.dumps({'questions':{
                qid:dict(id=qid,key=key,question=question,question_sha256=qhash,
                         status=state,message_id=91)}}))
        payload=json.dumps(dict(question_id=qid,message_id=91)).encode() if stdout else b'';return SimpleNamespace(returncode=result,stdout=payload)
    def watchdog(self):
        with patch('merge_slot.collect',return_value=[self.r]), \
             patch('merge_slot.ruleset_execution',return_value=None):
            return deliver_questions(self.state,self.q.now)
    def test_opt_in_merge_ask_uses_exact_cli_and_bridge_receipt(self):
        self.publish();marker=self.state/'ask.marker'
        with self.q.transaction():data=self.q.load();data['active']['delivery']['marker']=str(marker);self.q.save(data)
        (self.state/'enforcement-question-alert.json').write_text('stale alert')
        def child(command,**kwargs):
            self.assertEqual(command,['bash',str(self.ask_script),
                f'MERGE-APPROVAL pr=#7 head={"a"*40}','تدمج #7 head=aaaaaaaaaaaa؟'])
            self.assertEqual(kwargs['env']['OWNER_APPROVAL_STATE'],str(self.state));return self.delivered(command,**kwargs)
        with patch('owner_requests.subprocess.run',side_effect=child) as run:self.assertEqual(self.watchdog(),0)
        run.assert_called_once();delivery=self.q.load()['active']['delivery'];self.assertEqual(delivery['channel'],'ask');self.assertTrue(delivery['woken']);self.assertNotIn('completion',delivery);self.assertEqual(delivery['ask']['status'],'sent');self.assertEqual(delivery['ask']['receipt']['message_id'],91);self.assertTrue(marker.exists());self.assertFalse((self.root/'outbox').exists());self.assertFalse((self.state/'enforcement-question-alert.json').exists())
    def test_reserve_publication_delivers_after_releasing_merge_lock(self):
        request=row(7,owner_merge=True);self.r=request;self.state.mkdir(parents=True,exist_ok=True);(self.state/'owner-ask.enabled').touch()
        def publish(_):publish_question(self.root/'outbox','Question','base-key',['fixture-wake'],state=self.state)
        def child(command,**kwargs):
            self.assertEqual(kwargs['env']['OWNER_APPROVAL_STATE'],str(self.state));return self.delivered(command,**kwargs)
        with patch('owner_requests.subprocess.run',side_effect=child) as run:self.q.reserve(request,'MERGE-APPROVAL',[request],publish=publish)
        run.assert_called_once();self.assertEqual(self.q.load()['active']['delivery']['ask']['status'],'sent')
    def test_github_ask_binds_full_diff_and_exact_arabic_question(self):
        self.publish('GITHUB-APPROVAL')
        def child(command,**kwargs):
            self.assertEqual(command[2],f'GITHUB-APPROVAL pr=#7 head={"a"*40} diff={"d"*64}');self.assertEqual(command[3],'توافق على تعديل .github في #7 head=aaaaaaaaaaaa diff=dddddddddddd؟');return self.delivered(command,**kwargs)
        with patch('owner_requests.subprocess.run',side_effect=child):self.assertEqual(self.watchdog(),0)
    def test_ruleset_pre_pins_legacy_wake_even_with_marker(self):
        self.publish('OWN-RULESET-PRE')
        with patch('owner_requests.subprocess.run',side_effect=self.completed_wake) as wake:self.assertEqual(self.watchdog(),0)
        wake.assert_called_once();delivery=self.q.load()['active']['delivery'];self.assertEqual(delivery['channel'],'wake');self.assertNotIn('ask',delivery)
    def test_missing_marker_keeps_legacy_wake(self):
        self.publish(enabled=False);marker=self.state/'legacy.marker'
        with self.q.transaction():data=self.q.load();data['active']['delivery']['marker']=str(marker);self.q.save(data)
        with patch('owner_requests.subprocess.run',side_effect=self.completed_wake) as wake:self.assertEqual(self.watchdog(),0)
        wake.assert_called_once();self.assertTrue(marker.exists());self.assertEqual(self.q.load()['active']['delivery']['channel'],'wake')
    def test_preexisting_wake_attempt_stays_on_wake_after_opt_in(self):
        self.publish(enabled=False)
        with self.q.transaction():
            data=self.q.load();delivery=data['active']['delivery'];delivery.pop('channel',None);delivery['attempts']=1;delivery['inflight']=dict(attempt='a'*32,
                receipt=str(self.state/'owner-delivery-receipts'/('a'*32+'.json')),deadline=self.q.now+30)
            (self.state/'owner-ask.enabled').touch();self.q.save(data)
        with patch('owner_requests.subprocess.run') as run:self.assertEqual(self.watchdog(),0)
        run.assert_not_called();delivery=self.q.load()['active']['delivery'];self.assertEqual(delivery['channel'],'wake');self.assertNotIn('ask',delivery)
    def test_zero_exit_without_bridge_receipt_is_terminal_uncertain(self):
        self.publish()
        with patch('owner_requests.subprocess.run',side_effect=lambda command,**kw: self.delivered(command,state=None)) as run:self.assertEqual(self.watchdog(),1)
        run.assert_called_once();delivery=self.q.load()['active']['delivery'];self.assertEqual(delivery['ask']['status'],'owner-ask delivery uncertain; reconciliation required');self.assertFalse(delivery['woken'])
        self.assertIn('owner-ask delivery uncertain; reconciliation required',
                      (self.state/'enforcement-question-alert.json').read_text())
    def test_nonzero_no_row_retries_on_later_ticks_and_exhausts_at_three(self):
        self.publish();calls=[]
        def child(command,**kwargs):
            calls.append(command);return SimpleNamespace(returncode=1,stdout=b'')
        with patch('owner_requests.subprocess.run',side_effect=child):
            for _ in range(3):self.assertEqual(self.watchdog(),1)
        self.assertEqual(len(calls),3);delivery=self.q.load()['active']['delivery'];self.assertEqual(delivery['ask']['attempts'],3);self.assertEqual(delivery['ask']['status'],'owner-ask delivery failed');self.assertFalse(delivery['woken']);self.assertEqual((delivery['attempts'],delivery['next_retry']),(0,0))
    def test_unlaunchable_child_counts_toward_three_attempt_limit(self):
        self.publish()
        with patch('owner_requests.subprocess.run',side_effect=OSError('no bash')) as run:
            for _ in range(3):self.assertEqual(self.watchdog(),1)
        self.assertEqual(run.call_count,3);ask=self.q.load()['active']['delivery']['ask'];self.assertEqual((ask['attempts'],ask['status']),(3,'owner-ask delivery failed'));self.assertIn('owner-ask delivery failed',(self.state/'enforcement-question-alert.json').read_text())
    def test_marker_flip_cannot_change_pinned_ask_channel(self):
        self.publish();calls=[]
        def child(command,**kwargs):
            calls.append(command)
            if len(calls)==1:return SimpleNamespace(returncode=1,stdout=b'')
            return self.delivered(command,**kwargs)
        with patch('owner_requests.subprocess.run',side_effect=child):
            self.assertEqual(self.watchdog(),1);(self.state/'owner-ask.enabled').unlink();self.assertEqual(self.watchdog(),0)
        self.assertEqual(len(calls),2);self.assertTrue(all(c[0]=='bash' for c in calls))
    def test_inflight_bridge_sending_is_terminal_and_never_retried(self):
        self.publish()
        with patch('owner_requests.subprocess.run',side_effect=lambda c,**kw:
            self.delivered(c,state='sending')) as run:
            self.assertEqual(self.watchdog(),1);self.assertEqual(self.watchdog(),1)
        run.assert_called_once()
        self.assertEqual(self.q.load()['active']['delivery']['ask']['status'],
            'owner-ask delivery uncertain; reconciliation required')
    def test_timeout_is_terminal_without_a_second_child(self):
        self.publish()
        with patch('owner_requests.subprocess.run',side_effect=subprocess.TimeoutExpired('owner-ask',30)) as run:
            self.assertEqual(self.watchdog(),1);self.assertEqual(self.watchdog(),1)
        run.assert_called_once();self.assertEqual(run.call_args.kwargs['timeout'],30);self.assertFalse(self.q.load()['active']['delivery']['woken'])
    def test_each_bridge_receipt_field_is_independently_required(self):
        for bad in ('stdout-qid','stdout-mid','zero-mid','bool-mid','key','question','hash','status','id'):
            with self.subTest(field=bad):
                with self.fresh_case() as case:
                    case.publish()
                    def child(command,**kwargs):
                        result=case.delivered(command,**kwargs);path=case.state/'owner-telegram-state.json';state=json.loads(path.read_text());qid=hashlib.sha256(command[2].encode()).hexdigest();row=state['questions'][qid]
                        if bad=='stdout-qid':result.stdout=json.dumps(dict(question_id='0'*64,message_id=91)).encode()
                        elif bad=='stdout-mid':result.stdout=json.dumps(dict(question_id=qid,message_id=92)).encode()
                        else:
                            row[{'zero-mid':'message_id','bool-mid':'message_id','key':'key','question':'question',
                            'hash':'question_sha256','status':'status','id':'id'}[bad]]={'zero-mid':0,'bool-mid':True,
                            'key':'wrong','question':'wrong','hash':'0'*64,'status':'failed','id':'wrong'}[bad]
                        if bad in ('zero-mid','bool-mid'):result.stdout=json.dumps(dict(question_id=qid,message_id=row['message_id'])).encode()
                        path.write_text(json.dumps(state));return result
                    with patch('owner_requests.subprocess.run',side_effect=child) as run:self.assertEqual(case.watchdog(),1)
                    run.assert_called_once();ask=case.q.load()['active']['delivery']['ask']
                    self.assertEqual((ask['status'],ask['detail']),
                        ('owner-ask delivery uncertain; reconciliation required','owner-ask receipt missing or mismatched'))
    def test_persisted_sent_receipt_rejects_each_invalid_field(self):
        valid=dict(question_id='a'*64,message_id=1,question_sha256='b'*64)
        bad_receipts=(('receipt key set',dict(valid,extra=1)),('question_id type',dict(valid,question_id=1)),
            ('question_id length',dict(valid,question_id='a'*63)),('question_id hex',dict(valid,question_id='g'*64)),
            ('message_id type',dict(valid,message_id=True)),('message_id positive',dict(valid,message_id=0)),
            ('question_sha256 type',dict(valid,question_sha256=1)),
            ('question_sha256 length',dict(valid,question_sha256='b'*63)),
            ('question_sha256 hex',dict(valid,question_sha256='g'*64)),
            ('non-sent receipt',dict(valid,status='failed')),('attempts maximum',dict(valid,attempts=4)),
            ('attempts type',dict(valid,attempts=True)),('attempts zero',dict(valid,attempts=0)),('channel',dict(valid,channel='x')),
            ('bogus status',dict(valid,status='bogus')),('detail type',dict(valid,detail=1)),
            ('inflight receipt',dict(valid,status='inflight')),('uncertain receipt',dict(valid,status='uncertain')),
            ('FAILED receipt',dict(valid,status='owner-ask delivery failed')),
            ('UNCERTAIN receipt',dict(valid,status='owner-ask delivery uncertain; reconciliation required')),
            ('non-dict ask',None))
        for name,bad in bad_receipts:
            with self.subTest(field=name):
                with self.fresh_case() as case:
                    case.publish()
                    with case.q.transaction():
                        data=case.q.load();delivery=data['active']['delivery']
                        delivery.update(channel='ask',woken=True,ask=dict(channel='ask',attempts=1,
                            status='sent',receipt=dict(valid)));case.q.save(data)
                    with case.q.transaction():
                        data=case.q.load();ask=data['active']['delivery']['ask']
                        if name=='non-dict ask':data['active']['delivery']['ask']=[]
                        elif name in ('channel','detail type'):ask[name if name=='channel' else 'detail']=bad[name if name=='channel' else 'detail']
                        elif name in ('non-sent receipt','bogus status','inflight receipt','uncertain receipt','FAILED receipt','UNCERTAIN receipt'):ask['status']=bad['status']; ask.pop('receipt',None) if name=='bogus status' else None
                        elif name.startswith('attempts'):ask['attempts']=bad['attempts']
                        else:ask['receipt']=bad
                        case.q.save(data)
                    with self.assertRaisesRegex(ValueError,'^invalid delivery receipt$'):case.q.load()
    def test_alert_clears_after_reconcile_and_expire(self):
        from owner_delivery.ask import canonical;from owner_requests import TTL
        for outcome in ('reconcile success','reconcile sent','expire'):
            with self.subTest(outcome=outcome):
                with self.fresh_case() as case:
                    case.publish();alert=case.state/'enforcement-question-alert.json';alert.write_text('stale alert')
                    if outcome.startswith('reconcile'):
                        data=case.q.load();delivery=data['active']['delivery'];key,question=canonical(data['active'])
                        delivery.update(channel='ask',key=key,ask_question=question,
                            ask=dict(channel='ask',attempts=1,status='inflight'))
                        case.q.save(data);case.delivered(['bash','stub',key,question])
                        if outcome=='reconcile sent':
                            ask=delivery['ask'];ask.update(status='sent',receipt=dict(question_id=hashlib.sha256(key.encode()).hexdigest(),message_id=91,question_sha256=hashlib.sha256(question.encode()).hexdigest()));delivery['woken']=False;case.q.save(data)
                    else:case.q.now+=TTL
                    with patch('merge_slot.collect',return_value=[case.r]), \
                         patch('merge_slot.ruleset_execution',return_value=None), \
                         patch('owner_requests.subprocess.run') as run:
                        self.assertEqual(case.watchdog(),0)
                    run.assert_not_called();self.assertFalse(alert.exists())
                    if outcome.startswith('reconcile'):self.assertTrue(case.q.load()['active']['delivery']['woken'])
    def test_reconcile_wakes_only_after_verified_success(self):
        from owner_delivery.ask import canonical
        for outcome in ('success','missing','uncertain'):
            success=outcome=='success'
            with self.subTest(outcome=outcome):
                with self.fresh_case() as case:
                    case.publish();data=case.q.load();delivery=data['active']['delivery'];key,question=canonical(data['active'])
                    delivery.update(channel='ask',key=key,ask_question=question,
                        ask=dict(channel='ask',attempts=1,status='inflight'))
                    case.q.save(data)
                    if outcome!='missing':case.delivered(['bash','stub',key,question],state='sent' if success else 'sending')
                    self.assertEqual(case.watchdog(),0 if success else 1);self.assertEqual(case.q.load()['active']['delivery']['woken'],success)
    def test_legacy_migration_preserves_sent_ask_and_skips_wake(self):
        self.publish()
        with self.q.transaction():
            data=self.q.load();d=data['active']['delivery'];d.update(woken=True,channel='ask',
                ask=dict(channel='ask',attempts=1,status='sent',receipt=dict(question_id='a'*64,message_id=1,
                question_sha256='b'*64)));self.q.save(data)
        with patch('owner_requests.subprocess.run') as run:self.assertEqual(self.watchdog(),0)
        run.assert_not_called();d=self.q.load()['active']['delivery'];self.assertTrue(d['woken']);self.assertEqual(d['ask']['status'],'sent');self.assertNotIn('completion',d)
    def test_bridge_mismatch_is_fail_closed_with_named_refusal(self):
        self.publish()
        def mismatch(command,**kwargs):
            qid=hashlib.sha256(command[2].encode()).hexdigest()
            (self.state/'owner-telegram-state.json').write_text(json.dumps({'questions':{
                qid:dict(id=qid,key=command[2],question='different',question_sha256='0'*64,
                         status='sent',message_id=91)}}))
            return SimpleNamespace(returncode=0,stdout=b'{"question_id":"wrong","message_id":91}')
        with patch('owner_requests.subprocess.run',side_effect=mismatch):self.assertEqual(self.watchdog(),1)
        ask=self.q.load()['active']['delivery']['ask'];self.assertEqual(ask['detail'],'owner-ask receipt missing or mismatched');self.assertEqual(ask['status'],'owner-ask delivery uncertain; reconciliation required')
    def test_malformed_ask_subdict_fails_load_closed(self):
        self.publish()
        with self.q.transaction():
            data=self.q.load();data['active']['delivery']['ask']=dict(channel='wake',attempts=-1,status='sent');self.q.save(data)
        with self.assertRaisesRegex(ValueError,'invalid delivery receipt'):self.q.load()
    def test_github_without_full_diff_refuses_before_child(self):
        request=row(7,github=True,diff='');self.q._reserve(request,'GITHUB-APPROVAL',[request]);(self.state/'owner-ask.enabled').touch()
        with delivery_fixtures.__dict__.get('defer_delivery',_defer)():publish_question(self.root/'outbox','Question','base-key',['fixture-wake'],state=self.state)
        with patch('owner_requests.subprocess.run') as run:self.assertEqual(self.watchdog(),1)
        run.assert_not_called()
        self.assertIn('github approval requires exact diff',
                      (self.state/'enforcement-question-alert.json').read_text())
    def test_sent_bridge_row_succeeds_when_child_output_is_unavailable(self):
        self.publish()
        with patch('owner_requests.subprocess.run',side_effect=lambda c,**kw: self.delivered(c,stdout=False)):self.assertEqual(self.watchdog(),0)
        delivery=self.q.load()['active']['delivery'];self.assertEqual(delivery['ask']['status'],'sent')
        self.assertEqual(delivery['ask']['receipt']['question_sha256'],
                         hashlib.sha256('تدمج #7 head=aaaaaaaaaaaa؟'.encode()).hexdigest())
    def test_recording_and_answered_bridge_rows_are_success_receipts(self):
        for bridge_status in ('recording','answered'):
            with self.subTest(status=bridge_status):
                with self.fresh_case() as case:
                    case.publish()
                    with patch('owner_requests.subprocess.run',side_effect=lambda c,**kw:
                               case.delivered(c,state=bridge_status)):
                        self.assertEqual(case.watchdog(),0)
                    self.assertEqual(case.q.load()['active']['delivery']['ask']['status'],'sent')
    def test_crash_inflight_without_bridge_row_waits_for_next_tick_to_retry(self):
        self.publish();from owner_delivery.ask import canonical;key,question=canonical(self.q.load()['active'])
        with self.q.transaction():
            data=self.q.load();delivery=data['active']['delivery']
            delivery.update(channel='ask',key=key,ask_question=question,
                ask=dict(channel='ask',attempts=1,status='inflight'))
            self.q.save(data)
        with patch('owner_requests.subprocess.run') as run:
            self.assertEqual(self.watchdog(),1);run.assert_not_called()
        self.assertEqual(self.q.load()['active']['delivery']['ask']['status'],'failed')
        with patch('owner_requests.subprocess.run',side_effect=lambda c,**kw:self.delivered(c)) as run:self.assertEqual(self.watchdog(),0)
        run.assert_called_once()
    def test_symlinked_oversized_and_nonregular_bridge_state_are_uncertain(self):
        for mode in ('symlink','oversized','directory','malformed','nondict','missing-questions'):
            with self.subTest(mode=mode):
                with self.fresh_case() as case:
                    case.publish();path=case.state/'owner-telegram-state.json'
                    if mode=='symlink':target=case.state/'target.json';target.write_text('{}');path.symlink_to(target)
                    elif mode=='oversized':path.write_text(' '*1_048_577)
                    elif mode=='directory':path.mkdir()
                    elif mode=='malformed':path.write_text('{')
                    elif mode=='missing-questions':path.write_text('{}')
                    else:path.write_text('null')
                    with patch('owner_requests.subprocess.run',return_value=SimpleNamespace(returncode=1,stdout=b'')) as run:self.assertEqual(case.watchdog(),1)
                    run.assert_called_once()
                    self.assertEqual(case.q.load()['active']['delivery']['ask']['status'],
                        'owner-ask delivery uncertain; reconciliation required')
    def test_valid_json_bridge_object_over_one_mib_is_uncertain(self):
        self.publish();d=self.q.load()['active']['delivery'];from owner_delivery.ask import canonical;key,question=canonical(self.q.load()['active']);qid=hashlib.sha256(key.encode()).hexdigest()
        payload=json.dumps({'questions':{qid:dict(id=qid,key=key,question=question,
            question_sha256=hashlib.sha256(question.encode()).hexdigest(),status='sent',message_id=91)},
            'padding':'x'*1_048_600}).encode()
        path=self.state/'owner-telegram-state.json';path.write_text('placeholder')
        class Stream:
            def __init__(self,fd):self.fd=fd
            def __enter__(self):return self
            def __exit__(self,*args):__import__('os').close(self.fd)
            def fileno(self):return self.fd
            def read(self,_):return payload
        import os;original_fdopen=os.fdopen
        def fdopen(fd,mode='r',*args,**kwargs):
            return Stream(fd) if mode=='rb' else original_fdopen(fd,mode,*args,**kwargs)
        with patch('owner_delivery.ask.os.fdopen',side_effect=fdopen), \
             patch('owner_requests.subprocess.run',return_value=SimpleNamespace(returncode=1,stdout=b'')):
            self.assertEqual(self.watchdog(),1)
        self.assertEqual(self.q.load()['active']['delivery']['ask']['status'],
            'owner-ask delivery uncertain; reconciliation required')
    def test_nonregular_bridge_state_is_rejected_before_reading(self):
        self.publish();__import__('os').mkfifo(self.state/'owner-telegram-state.json')
        with patch('owner_delivery.ask.stat.S_ISREG',return_value=False) as regular, \
             patch('owner_requests.subprocess.run',return_value=SimpleNamespace(returncode=1,stdout=b'')):
            self.assertEqual(self.watchdog(),1)
        regular.assert_called_once();ask=self.q.load()['active']['delivery']['ask'];self.assertEqual(ask['status'],'owner-ask delivery uncertain; reconciliation required')
    def test_replaced_reservation_drops_outcome_and_uses_refreshed_clock(self):
        self.publish();initial=self.q.now;original_load=Requests.load
        def replace(command,**kwargs):
            result=self.delivered(command,**kwargs)
            with self.q.transaction():
                data=original_load(self.q);data['active']['head']='b'*40;self.q.save(data)
            return result
        with patch('owner_requests.time.time',return_value=initial+10), \
             patch('owner_requests.subprocess.run',side_effect=replace) as run:
            from owner_requests import _deliver;self.assertEqual(_deliver(self.q,revalidate=False),1)
        run.assert_called_once();active=original_load(self.q)['active'];self.assertEqual(active['head'],'b'*40);self.assertEqual(active['delivery']['ask']['status'],'inflight');self.assertEqual(self.q.now,initial+10)
    def test_retired_reservation_discards_ask_outcome(self):
        self.publish();initial=self.q.now
        def retire(command,**kwargs):
            result=self.delivered(command,**kwargs);Requests(self.state,initial+1).decision([row(7,head='b'*40,owner_merge=True)]);return result
        with patch('owner_requests.time.time',return_value=initial+10), \
             patch('owner_requests.subprocess.run',side_effect=retire) as run:
            from owner_requests import _deliver;self.assertEqual(_deliver(self.q,revalidate=False),1)
        run.assert_called_once();data=self.q.load();self.assertIsNone(data['active']);self.assertEqual(data['retired'][-1]['delivery']['ask']['status'],'inflight')
    def test_concurrent_ask_waits_for_live_child_before_reconciliation(self):
        self.publish();entered=self.state/'child-entered';release=self.state/'child-release';self.ask_script.write_text(f'#!/bin/bash\ntouch "{entered}"\nwhile [ ! -e "{release}" ]; do sleep 0.02; done\nexit 1\n');self.launch_patch.stop();result=[];worker=threading.Thread(target=lambda:result.append(__import__('owner_requests')._deliver(self.q,revalidate=False)));worker.start()
        try:
            deadline=time.monotonic()+5
            while not entered.exists() and time.monotonic()<deadline:time.sleep(.01)
            self.assertTrue(entered.exists(),'real ask child did not start');pending=self.q.load()['active']['delivery']['ask'];self.assertEqual(pending['status'],'inflight');self.assertTrue(psutil.Process(pending['child']['pid']).is_running());self.assertEqual(__import__('owner_requests')._deliver(self.q,revalidate=False),0);self.assertEqual(self.q.load()['active']['delivery']['ask']['status'],'inflight')
        finally:release.touch();worker.join(5)
        self.assertFalse(worker.is_alive());self.assertEqual(result,[1]);self.assertEqual(self.q.load()['active']['delivery']['ask']['status'],'failed')
def _defer(): from owner_delivery.defer import defer_delivery;return defer_delivery()
if __name__=='__main__':
    import unittest;unittest.main()
