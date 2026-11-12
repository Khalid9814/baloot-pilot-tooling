"""Bounded independent production detectors and observable read failures."""
import json
from pathlib import Path
import subprocess
import time
from unittest.mock import patch
from sup.tests import test_audit8_b3_p1 as fixture

class Observations(fixture.WatchdogFixture):
    def setUp(self):
        super().setUp()
        (self.root/'commands').mkdir()
        (self.root/'autoreview').mkdir()
        (self.root/'autoreview/autoreview.log').touch()
        self.status_rc=0; self.status_text='OK'

    def command(self, cmd, **kw):
        if isinstance(cmd,list) and any(str(x).endswith('/gh-status.sh') for x in cmd):
            self.commands.append((cmd,kw))
            return subprocess.CompletedProcess(cmd,self.status_rc,self.status_text,'observer failure')
        if isinstance(cmd,str) and 'gh pr view' in cmd and '--json state' in cmd:
            return subprocess.CompletedProcess(cmd,0,'OPEN','')
        return super().command(cmd,**kw)

    def test_G147_empty_sources_are_observed_and_unavailable_sources_alert(self):
        scope=self.run_watchdog()
        self.assertNotIn('watchdog-detector-6',scope['alerts'])
        self.assertNotIn('watchdog-detector-7',scope['alerts'])
        (self.root/'commands').rmdir(); (self.root/'autoreview/autoreview.log').unlink()
        scope=self.run_watchdog()
        self.assertIn('watchdog-detector-6',scope['alerts'])
        self.assertIn('watchdog-detector-7',scope['alerts'])
        self.assertIn('unavailable',(self.state/'ALERTS.open').read_text())
        (self.root/'commands').mkdir(); (self.root/'autoreview/autoreview.log').touch()
        scope=self.run_watchdog()
        self.assertNotIn('watchdog-detector-6',scope['alerts'])
        self.assertNotIn('watchdog-detector-7',scope['alerts'])

    def test_G147_unreadable_source_does_not_erase_other_findings(self):
        import builtins
        original=builtins.open
        def deny(path,*args,**kw):
            if Path(path) == self.root/'autoreview/autoreview.log':raise PermissionError('fixture read denied')
            return original(path,*args,**kw)
        (self.state/'current').write_text('7\n')
        import os
        os.utime(self.state/'current',(time.time()-7200,)*2)
        with patch('builtins.open',side_effect=deny):scope=self.run_watchdog()
        self.assertIn('watchdog-detector-7',scope['alerts'])
        self.assertIn('slot-held',scope['alerts'])

    def test_G150_gh_status_documented_exits_and_transport_failure(self):
        for rc,text in ((0,'OUTAGE maintenance'),(1,'OK'),(1,'UNKNOWN unavailable'),(2,'')):
            with self.subTest(rc=rc,text=text):
                self.status_rc=rc; self.status_text=text
                scope=self.run_watchdog()
                self.assertEqual('watchdog-detector-9' in scope['alerts'],rc==2)
                self.assertEqual('github-outage' in scope['alerts'],text.startswith('OUTAGE'))

    def test_G150_row_shape_and_limit_refuse_observation_without_mutation(self):
        valid={'number':7,'labels':[]}
        scope=self.run_watchdog(); rows=scope['gh_rows']
        for value in ([valid],[],{},[{'number':'7','labels':[]}],[{'number':7,'labels':['x']}],[valid]*200):
            self.prs=value
            with patch('subprocess.run',side_effect=self.command):
                if value in ([],[valid]):self.assertEqual(rows('gh pr list',200),value)
                else:
                    with self.assertRaises(ValueError):rows('gh pr list',200)
        self.assertFalse(any('gh pr edit' in str(c) for c,_ in self.commands))

    def test_G150_future_saved_state_and_progress_recover_on_next_tick(self):
        future='2999-01-01T00:00:00Z'
        (self.state/'watchdog/state.json').write_text(json.dumps({'saved':{'sev':'WARN','msg':'valid message','sent':future}}))
        (self.state/'watchdog/progress.json').write_text(json.dumps({'observed_since':future,'prs':{}}))
        scope=self.run_watchdog()
        self.assertIn('watchdog-state',scope['alerts']); self.assertIn('watchdog-progress-state',scope['alerts'])
        scope=self.run_watchdog()
        self.assertNotIn('watchdog-state',scope['alerts']); self.assertNotIn('watchdog-progress-state',scope['alerts'])
