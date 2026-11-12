"""Health findings use the same filtered incident set and complete inventories."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
import health_invariants as h

ALL='python3-psutil present\npython3 present\nstrace present\nsocat present\nbwrap present\nnode present\ncodex present\ngh present\nflutter present\n'


class Health(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.now=datetime(2026,11,12,12,tzinfo=timezone.utc)
        self.marker=self.root/'nochange-owner-since';self.marker.touch()
        os.utime(self.marker,(self.now.timestamp()-3600,)*2)
        self.log=self.root/'pilot.log';self.log.write_text('')
        from pr_lifecycle import transact
        transact(self.root,7,'nochange',signature='first');transact(self.root,7,'nochange',signature='second')

    def events(self,pr=7,minute='30'):
        return ''.join(f'2026-11-12T11:{minute}:0{i}Z [prep1] NOCHANGE class=stale pr={pr} round={i}\n' for i in (1,2))

    def alerts(self, opened=(7,)):
        with patch.object(h.subprocess,'run',return_value=types.SimpleNamespace(stdout=json.dumps([{'number':n} for n in opened]),returncode=0)):
            return h.nochange_alerts([self.log],self.now,self.root)

    def test_F240_handled_marker_cannot_resume_central_owner_stop(self):
        self.log.write_text(self.events())
        handled=self.root/'ESCALATE-7.handled-owner-continue';handled.write_text('7 nochange-owner\n')
        os.utime(handled,(self.now.timestamp()-1200,)*2)
        self.assertIn('nochange-owner',self.alerts())
        self.assertTrue((self.root/'ESCALATE-7').exists())
        with self.log.open('a') as f:f.write(self.events(minute='50'))
        self.assertIn('nochange-owner',self.alerts())
        self.assertTrue((self.root/'ESCALATE-7').exists())

    def test_F241_closed_and_pre_rule_prs_are_never_actionable_owner_alerts(self):
        self.log.write_text(self.events(7)+self.events(8).replace('11:30','10:30'))
        self.assertNotIn('nochange-owner',self.alerts(opened=(8,)))
        self.assertFalse((self.root/'ESCALATE-7').exists())
        self.assertFalse((self.root/'ESCALATE-8').exists())

    def test_F242_missing_or_future_marker_has_visible_durable_observation_failure(self):
        self.marker.unlink()
        alerts=self.alerts();self.assertIn('nochange-owner-observation',alerts)
        self.assertTrue((self.root/'nochange-owner-observation.json').is_file())
        self.marker.touch();os.utime(self.marker,(self.now.timestamp()+60,)*2)
        self.assertIn('nochange-owner-observation',self.alerts())

    def test_F242_open_read_failure_is_visible_without_false_escalation(self):
        self.log.write_text(self.events())
        with patch.object(h.subprocess,'run',side_effect=OSError('gh failed')):
            alerts=h.nochange_alerts([self.log],self.now,self.root)
        self.assertIn('nochange-owner-observation',alerts)
        self.assertNotIn('nochange-owner',alerts)
        self.assertFalse((self.root/'ESCALATE-7').exists())

    def test_F242_observation_uses_injected_clock_and_recovers_alert(self):
        self.log.write_text(self.events())
        with patch.object(h.time,'time',return_value=0):
            self.assertIn('nochange-owner',self.alerts())
        (self.root/'nochange-owner-observation.json').write_text('old alert')
        self.alerts();self.assertFalse((self.root/'nochange-owner-observation.json').exists())

    def test_health_preserves_specific_existing_escalation(self):
        self.log.write_text(self.events());dest=self.root/'ESCALATE-7';dest.write_text('specific cause and evidence')
        self.alerts();self.assertEqual(dest.read_text(),'specific cause and evidence')

    def test_F245_partial_identical_inventories_are_not_healthy(self):
        self.assertEqual(h.deps_alerts('node present\n','node present\n',0)['host-deps'][0],'CRIT')

    def test_F245_local_missing_is_not_hidden_by_missing_remote(self):
        alert=h.deps_alerts(ALL.replace('node present','node missing'),'',None)['host-deps']
        self.assertEqual(alert[0],'CRIT');self.assertIn('node',alert[1])

    def test_F245_failed_local_producer_cannot_pass_using_partial_stdout(self):
        with patch.object(h.subprocess,'run',return_value=types.SimpleNamespace(returncode=1,stdout=ALL)), \
             patch.object(h,'lessons_alerts',return_value={}),patch.object(h,'ledger_alerts',return_value={}), \
             patch.object(h,'plan_alerts',return_value={}),patch.object(h,'results_alerts',return_value={}), \
             patch.object(h,'nochange_alerts',return_value={}):
            self.assertEqual(h.check(self.now.timestamp())['host-deps'][0],'CRIT')

    def test_complete_inventory_remains_healthy(self):self.assertEqual(h.deps_alerts(ALL,ALL,0),{})


if __name__=='__main__':unittest.main()
