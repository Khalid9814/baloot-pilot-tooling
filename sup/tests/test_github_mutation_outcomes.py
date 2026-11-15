"""Hosted-only transport/journal regressions; no GitHub calls or model calls."""
import json
import subprocess
import unittest
from unittest.mock import Mock, patch
import sys
from pathlib import Path as _Path
sys.path.insert(0,str(_Path(__file__).resolve().parents[1]))
from plan_evidence_parts import github_mutations as m


def http(code, body=None, **headers):
    values={'X-GitHub-Request-Id':'fixture-request', **headers}
    return f'HTTP/2.0 {code} Fixture\r\n'+''.join(f'{k}: {v}\r\n' for k,v in values.items())+'\r\n'+('' if body is None else json.dumps(body))


class Outcomes(unittest.TestCase):
    def setUp(self):
        live=patch.dict('os.environ',BALOOT2_SHADOW='0');live.start();self.addCleanup(live.stop)

    def test_complete_429_is_retryable_but_all_5xx_are_uncertain(self):
        refusal=m.response(http(429,{'message':'rate limited'},**{'Retry-After':'120'}))
        self.assertEqual((refusal.kind,refusal.transient,refusal.retry_after),(m.REJECTED,True,120))
        for code in (500,502,503,504):
            with self.subTest(code=code):
                result=m.response(http(code,{'message':'rate limited'},**{'Retry-After':'60'}))
                self.assertEqual(result.kind,m.UNCERTAIN);self.assertFalse(result.transient)

    def test_only_complete_receipts_classify_rejection(self):
        for text in ('HTTP 429',http(429,{'message':'rate limited'}).replace('X-GitHub-Request-Id: fixture-request\r\n',''),
                     'command failed HTTP 429',http(429)+'not JSON'):
            with self.subTest(text=text):self.assertEqual(m.response(text).kind,m.UNCERTAIN)
        self.assertEqual(m.response(http(422,{'message':'invalid request'})).kind,m.REJECTED)
        self.assertFalse(m.response(http(422,{'message':'invalid request'})).transient)

    def test_graphql_partial_data_and_errors_never_prove_refusal(self):
        error=dict(type='RATE_LIMITED',message='rate limited')
        self.assertEqual(m.response(http(200,dict(data=None,errors=[error])),graphql=True).kind,m.UNCERTAIN)
        for data in ({'data':None,'errors':[dict(error,path=['markPullRequestReadyForReview','pullRequest'])]},
                     {'errors':[error]},
                     {'data':{'markPullRequestReadyForReview':{}},'errors':[error]},
                     {'errors':[dict(type='INTERNAL',message='unknown')]},{}):
            self.assertEqual(m.response(http(200,data),graphql=True).kind,m.UNCERTAIN)
            self.assertFalse(m.response(http(200,data),graphql=True).transient)

    def test_exit_status_alone_is_not_acceptance_or_rejection(self):
        argv=['gh','api','-X','POST','repos/r/p/actions/runs/1/rerun-failed-jobs']
        for rc in (0,1,75):
            with patch.object(m.subprocess,'run',return_value=subprocess.CompletedProcess(argv,rc,'','HTTP 429')):
                self.assertEqual(m.transport(argv,Mock()).kind,m.UNCERTAIN)
        with patch.object(m.subprocess,'run',return_value=subprocess.CompletedProcess(argv,1,http(429,{'message':'rate limit'}),'failure')):
            self.assertEqual(m.transport(argv,Mock()).kind,m.REJECTED)

    def test_ready_uses_server_node_id_and_same_typed_envelope(self):
        read=Mock(return_value=json.dumps({'node_id':'PR_fixture'}))
        with patch.object(m.subprocess,'run',return_value=subprocess.CompletedProcess([],0,http(200,{'data':{'markPullRequestReadyForReview':{'pullRequest':{'id':'PR_fixture','isDraft':False}}}}),'')) as run:
            result=m.transport(['gh','pr','ready','7','-R','r/p'],read)
        self.assertEqual(result.kind,m.CONFIRMED)
        self.assertIn('id=PR_fixture',run.call_args.args[0]);self.assertIn('--include',run.call_args.args[0])
        read.assert_called_once_with(['gh','api','repos/r/p/pulls/7'])

    def test_timeout_never_becomes_retryable(self):
        with patch.object(m.subprocess,'run',side_effect=subprocess.TimeoutExpired(['gh'],60)):
            result=m.transport(['gh','api','-X','POST','endpoint'],Mock())
        self.assertEqual(result.kind,m.UNCERTAIN);self.assertFalse(result.transient)


class Journal(unittest.TestCase):
    def setUp(self):
        self.record={};self.identity=dict(pr=7,head='a'*40,run=10,attempt=1,action='rerun-failed-jobs')
        self.saved=[]
    def persist(self):self.saved.append(json.loads(json.dumps(self.record)))
    def send(self,effect,now=100):return m.dispatch(self.record,self.identity,effect,self.persist,now=now)

    def test_reservation_is_durable_before_effect_and_crash_never_retries(self):
        def crash():
            self.assertEqual(self.saved[-1]['attempts'][-1]['kind'],m.UNCERTAIN)
            raise SystemExit('simulated process death before network')
        with self.assertRaises(SystemExit):self.send(crash)
        second=Mock()
        with self.assertRaisesRegex(ValueError,'observe only'):self.send(second,now=101)
        second.assert_not_called();self.assertEqual(len(self.record['attempts']),1)

    def test_crash_after_server_accepts_before_result_save_never_retries(self):
        accepted=[]
        def effect():accepted.append(True);raise SystemExit('lost result')
        with self.assertRaises(SystemExit):self.send(effect)
        with self.assertRaises(ValueError):self.send(effect,now=200)
        self.assertEqual(accepted,[True])
        m.confirm(self.record,dict(attempt=2),self.persist)
        self.assertEqual(self.record['confirmed'],dict(attempt=2))

    def test_generic_exception_and_untyped_success_are_observe_only(self):
        for result in (ValueError('HTTP 429'),'',None):
            self.record={}
            effect=Mock(side_effect=result) if isinstance(result,Exception) else Mock(return_value=result)
            self.send(effect)
            with self.assertRaises(ValueError):self.send(effect,now=200)
            self.assertEqual(effect.call_count,1)

    def test_transient_rejection_has_backoff_and_fixed_three_attempt_budget(self):
        effect=Mock(return_value=m.Outcome(m.REJECTED,'http-rate-limit',True,60))
        self.send(effect)
        with self.assertRaisesRegex(ValueError,'backoff'):self.send(effect,now=159)
        self.send(effect,now=160);self.send(effect,now=220)
        with self.assertRaisesRegex(ValueError,'budget exhausted'):self.send(effect,now=280)
        self.assertEqual(effect.call_count,3);self.assertTrue(self.record['escalated'])
        self.assertEqual(self.record['deadline'],1000)

    def test_deadline_escalates_without_spending_a_new_attempt_or_losing_observation(self):
        effect=Mock(return_value=m.Outcome(m.UNCERTAIN,'lost response'))
        self.send(effect)
        for now in (1000,2000):
            with self.assertRaisesRegex(ValueError,'supervisor reconciliation'):self.send(effect,now=now)
        self.assertEqual(effect.call_count,1);self.assertEqual(len(self.record['attempts']),1)
        m.confirm(self.record,dict(event_id='late-event'),self.persist)
        self.assertNotIn('escalated',self.record)

    def test_identity_change_and_definite_refusal_cannot_claim_external_effect(self):
        self.send(Mock(return_value=m.Outcome(m.REJECTED,'invalid')))
        with self.assertRaisesRegex(ValueError,'unowned'):m.confirm(self.record,dict(attempt=2),self.persist)
        with self.assertRaisesRegex(ValueError,'identity'):
            m.dispatch(self.record,dict(self.identity,head='b'*40),Mock(),self.persist,now=200)

    def test_legacy_requested_is_not_a_retry_token(self):
        self.record=m.legacy(self.identity,10);effect=Mock()
        with self.assertRaisesRegex(ValueError,'supervisor'):self.send(effect,now=1000)
        effect.assert_not_called();self.assertEqual(self.record['deadline'],910)

    def test_slow_refusal_backoff_starts_on_receipt_without_extending_deadline(self):
        effect=Mock(return_value=m.Outcome(m.REJECTED,'http-rate-limit',True,60))
        with patch.object(m.time,'time',side_effect=[100,150]):
            m.dispatch(self.record,self.identity,effect,self.persist)
        first=self.record['attempts'][0]
        self.assertEqual(first['at'],100);self.assertEqual(first['response_received_at'],150)
        self.assertEqual(first['retry_at'],210);self.assertEqual(self.record['deadline'],1000)
        for instant in (160,209):
            with patch.object(m.time,'time',return_value=instant),self.assertRaisesRegex(ValueError,'backoff'):
                m.dispatch(self.record,self.identity,effect,self.persist)
        self.assertEqual(effect.call_count,1)
        with patch.object(m.time,'time',side_effect=[210,260]):
            m.dispatch(self.record,self.identity,effect,self.persist)
        self.assertEqual(self.record['attempts'][-1]['retry_at'],320)
        self.assertEqual(self.record['deadline'],1000);self.assertEqual(effect.call_count,2)
        with patch.object(m.time,'time',return_value=1000),self.assertRaisesRegex(ValueError,'deadline'):
            m.dispatch(self.record,self.identity,effect,self.persist)
        self.assertEqual(effect.call_count,2)

    def test_frozen_now_fixture_clock_and_backward_default_clock_are_explicit(self):
        effect=Mock(return_value=m.Outcome(m.REJECTED,'http-rate-limit',True,60))
        with patch.object(m.time,'time',side_effect=AssertionError('explicit now must be frozen')):
            self.send(effect,now=100)
        self.assertEqual(self.record['attempts'][0]['response_received_at'],100)
        self.assertEqual(self.record['attempts'][0]['retry_at'],160)
        self.record={}
        with patch.object(m.time,'time',side_effect=[100,90]):
            m.dispatch(self.record,self.identity,effect,self.persist)
        self.assertEqual(self.record['attempts'][0]['response_received_at'],100)
        self.assertEqual(self.record['attempts'][0]['retry_at'],160)
        self.assertEqual(self.record['deadline'],1000)

    def test_transport_shadow_default_and_explicit_shadow_never_execute_or_read(self):
        import os
        for value in (None,'1'):
            with self.subTest(value=value),patch.dict(os.environ):
                if value is None:os.environ.pop('BALOOT2_SHADOW',None)
                else:os.environ['BALOOT2_SHADOW']=value
                for argv in (['gh','pr','ready','7','-R','r/p'],
                             ['gh','api','-X','POST','repos/r/p/actions/runs/1/rerun-failed-jobs']):
                    read=Mock()
                    with patch.object(m.subprocess,'run') as execute,self.assertRaisesRegex(ValueError,'shadow mode'):
                        m.transport(argv,read)
                    execute.assert_not_called();read.assert_not_called()
        with patch.dict(os.environ,BALOOT2_SHADOW='0'),patch.object(m.subprocess,'run',return_value=subprocess.CompletedProcess([],0,http(201),'')) as execute:
            self.assertEqual(m.transport(['gh','api','-X','POST','endpoint'],Mock()).kind,m.CONFIRMED)
        execute.assert_called_once()
