"""Actual chooser publication -> watchdog consumer -> delivery cooldown/resolve."""
import ast
import copy
import datetime as dt
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
from sup.plan_next_parts import publication as chooser
from sup.watchdog_parts import publication as watchdog


class AlertJourney(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source=SUP.parent/'watchdog.py';tree=ast.parse(source.read_text())
        matches=[n for n in ast.walk(tree) if isinstance(n,ast.Try) and any(
            isinstance(s,ast.Assign) and any(isinstance(p,ast.Constant) and p.value=='plan-next-action.json'
                                             for p in ast.walk(s)) for s in n.body)]
        if len(matches)!=1:raise AssertionError('one actual action consumer required')
        cls.consumer=compile(ast.fix_missing_locations(ast.Module(body=matches,type_ignores=[])),str(source),'exec')

    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name);self.state=self.root/'baloot-state';self.state.mkdir()
        self.watch=self.state/'watchdog';self.watch.mkdir()
        self.now=dt.datetime(2026,11,15,12,tzinfo=dt.timezone.utc)
        self.plan={'_source_sha256':'a'*64}
        self.report=dict(result='ERROR',stage='agreement',packet_requests=[dict(slice_id='S1',request='AGREEMENT',
            reason_code='AGREEMENT_INVALID',source_artifact='S1/inputs.md',why='missing /tmp/agreement-replay-first/inputs.md')])

    def publish(self, report, minute=0, identity='first observation'):
        chooser.publish_action(dict(Path=Path,json=json,tempfile=tempfile,os=os),self.state,self.plan,report,identity)
        now=self.now+dt.timedelta(minutes=minute)
        context=dict(Path=Path,S=str(self.state),W=str(self.watch),A=str(self.root),json=json,os=os,re=re,
            alerts={},outcomes={'watchdog-plan-action':'healthy'},current_source='watchdog-plan-action',
            source_start={},sources={},incidents={},inhibited_keys=set(),now=now,
            parse=lambda value:dt.datetime.fromisoformat(value.replace('Z','+00:00')),
            mins=lambda value:(now-value).total_seconds()/60)
        context['capture_source']=lambda:watchdog.capture_source(context)
        exec(self.consumer,context)
        watchdog.publish(context,True)
        return json.loads((self.watch/'state.json').read_text())

    def outbox(self):
        path=self.watch/'outbox.txt'
        return path.read_text().splitlines() if path.exists() else []

    def test_temp_paths_and_observation_age_do_not_renotify_or_resolve_same_failure(self):
        first=self.publish(self.report)
        changed=copy.deepcopy(self.report)
        changed['packet_requests'][0]['why']='missing /tmp/agreement-replay-next/inputs.md'
        second=self.publish(changed,10,'new observation after ten minutes')
        self.assertEqual(set(first),set(second));self.assertEqual(len(first),1)
        self.assertEqual(len(self.outbox()),1)
        self.assertNotIn('RESOLVED',(self.state/'ALERTS.log').read_text())
        self.assertEqual(len((self.state/'ALERTS.open').read_text().splitlines()),1)
        retained=json.loads((self.state/'plan-next-action.json').read_text())
        # The alert keeps a bounded summary; the full report is a digest-named artifact.
        self.assertEqual(retained['details']['packet_requests'],1)
        full=json.loads((self.state/retained['result_path']).read_text())
        self.assertEqual(full,changed)
        self.assertIn('/tmp/agreement-replay-next',full['packet_requests'][0]['why'])
        self.publish(changed,61)
        self.assertEqual(len(self.outbox()),2,'real cooldown expiry remains effective')
        self.assertEqual(self.publish({'result':'NONE'},62),{})
        self.assertIn('RESOLVED '+next(iter(first)),(self.state/'ALERTS.log').read_text())

    def test_new_task_head_or_reason_creates_a_new_incident(self):
        previous=self.publish(self.report)
        changed=copy.deepcopy(self.report);changed['packet_requests'][0]['slice_id']='S2'
        current=self.publish(changed,1);self.assertNotEqual(set(previous),set(current))
        self.assertEqual(len(self.outbox()),2)
        previous=current
        changed['packet_requests'][0]['why']='PR #7 head '+('b'*40)+' exact receipt missing'
        current=self.publish(changed,2);self.assertNotEqual(set(previous),set(current))
        previous=current
        changed['packet_requests'][0]['why']='PR #7 head '+('c'*40)+' exact receipt missing'
        current=self.publish(changed,3);self.assertNotEqual(set(previous),set(current))
        previous=current;changed['packet_requests'][0]['reason_code']='AGREEMENT_UNAVAILABLE'
        current=self.publish(changed,4);self.assertNotEqual(set(previous),set(current))
        self.assertEqual(len(self.outbox()),5)
        self.assertEqual((self.state/'ALERTS.log').read_text().count('RESOLVED'),4)


if __name__=='__main__':unittest.main()
