"""Actual watchdog ticks, with isolated state and bounded external observers."""
import datetime as dt
import json
import os
from pathlib import Path
import time
from unittest.mock import patch
from sup.tests.test_polish3_b3_watchdog import Observations


def stamp(minutes=0):
    return (dt.datetime.now(dt.timezone.utc)-dt.timedelta(minutes=minutes)).strftime('%Y-%m-%dT%H:%M:%SZ')


class Watchdog(Observations):
    def test_G117_one_bad_event_is_quarantined_without_losing_other_prs(self):
        self.prs=[dict(number=n,headRefOid='a'*40,labels=[dict(name='autopilot'),dict(name='autopilot:needs-fix')]) for n in (7,8)]
        saved=dict(observed_since=stamp(300),prs={'7':dict(progress=stamp(300),event='yesterday'),'8':dict(progress=stamp(300),identity=['a'*40,['autopilot','autopilot:needs-fix']])})
        path=self.state/'watchdog/progress.json';path.write_text(json.dumps(saved))
        (self.root/'baloot-log.txt').write_text(stamp(200)+' [prep1] fixing PR #7\n')
        scope=self.run_watchdog()
        self.assertIn('watchdog-progress-state',scope['alerts'])
        self.assertNotIn('watchdog-detector-12',scope['alerts'])
        self.assertIn('stalled-8',scope['alerts'])
        self.assertEqual(json.loads(path.read_text())['prs']['8']['progress'],saved['prs']['8']['progress'])
        scope=self.run_watchdog()
        self.assertNotIn('watchdog-detector-12',scope['alerts'])
        self.assertNotIn('watchdog-progress-state',scope['alerts'])

    def test_G117_all_consumed_progress_fields_are_checked(self):
        for changed in [dict(event='2999-01-01T00:00:00Z'),dict(event=7),dict(identity=[]),dict(progress='bad')]:
            path=self.state/'watchdog/progress.json'
            path.write_text(json.dumps(dict(prs={'7':dict(dict(progress=stamp(),event=stamp(),identity=['a'*40,['autopilot','autopilot:needs-fix']]),**changed)})))
            self.assertIn('watchdog-progress-state',self.run_watchdog()['alerts'])
            self.assertNotIn('7',json.loads(path.read_text())['prs'])

    def test_G045_old_warn_ack_does_not_suppress_split_or_new_round(self):
        (self.root/'baloot-log.txt').write_text(''.join(stamp(i+20)+' [prep1] fixing PR #7\n' for i in range(4)))
        (self.state/'fixcount-7').write_text('3')
        self.run_watchdog()
        out=self.state/'watchdog/outbox.txt';out.write_text('')
        (self.state/'ALERTS.ack').write_text(f'cycling-7 {int(time.time()+7200)} investigating rounds=3\n')
        self.run_watchdog()
        self.assertNotIn('PR #7:',out.read_text())
        (self.state/'ESCALATE-7').write_text('7 split-checkpoint\n')
        self.run_watchdog()
        self.assertIn('SPLIT',out.read_text())
        out.write_text('');(self.state/'fixcount-7').write_text('4')
        self.run_watchdog(); self.assertIn('SPLIT',out.read_text())

    def test_G045_ack_does_not_refresh_delivery_time_or_hide_severity_change(self):
        scope=self.run_watchdog();scope['alerts'].clear()
        scope['alerts']['cycling-7']=('WARN','PR #7: rounds 3/5 since last owner decision; 3 fix rounds in 24h')
        scope['publish'](final=True)
        path=self.state/'watchdog/state.json';saved=json.loads(path.read_text());saved['cycling-7']['sent']=stamp(200);path.write_text(json.dumps(saved))
        (self.state/'ALERTS.ack').write_text(f'cycling-7 {int(time.time()+7200)} investigating rounds=3\n')
        scope['publish'](final=True)
        self.assertEqual(json.loads(path.read_text())['cycling-7']['sent'],saved['cycling-7']['sent'])
        (self.state/'ALERTS.ack').write_text('')
        out=self.state/'watchdog/outbox.txt';out.write_text('')
        scope['publish'](final=True);self.assertIn('PR #7:',out.read_text())


    def test_G045_malformed_saved_binding_recovers_on_the_next_tick(self):
        path=self.state/'watchdog/state.json'
        path.write_text(json.dumps({'cycling-7':dict(sev='WARN',msg='old cycling',sent=stamp(),ack_binding=7)}))
        self.assertIn('watchdog-state',self.run_watchdog()['alerts'])
        self.assertNotIn('watchdog-state',self.run_watchdog()['alerts'])
