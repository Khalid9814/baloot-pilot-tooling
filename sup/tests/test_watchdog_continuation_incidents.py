"""F10/F20: checkpoint observations and ACKs keep exact incident identity."""
import json
from pathlib import Path
import sys
import time
import unittest
from sup.tests import test_polish3_b3_watchdog as fixture
from sup.tests.test_polish4_b2_watchdog import stamp
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from continuation_record import checkpoint


class WatchdogContinuationIncidents(unittest.TestCase):
    def setUp(self):
        self.fixture=fixture.Observations();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.state=self.fixture.state;self.root=self.fixture.root

    def test_json_checkpoint_is_reported_in_actual_detector(self):
        (self.root/'baloot-log.txt').write_text(''.join(stamp(i+20)+' [prep1] fixing PR #7\n' for i in range(4)))
        (self.state/'fixcount-7').write_text('11')
        (self.state/'owner-continue-7').write_text(json.dumps(dict(operation='continue',repo='Khalid9814/baloot-platform',pr=7,checkpoint=9,allowance=3)))
        scope=self.fixture.run_watchdog()
        self.assertEqual(scope['incidents']['cycling-7']['owner_continue'],9)
        self.assertIn('rounds 2/',scope['alerts']['cycling-7'][1])

    def test_malformed_checkpoint_is_visible_not_reported_as_zero(self):
        (self.root/'baloot-log.txt').write_text(''.join(stamp(i+20)+' [prep1] fixing PR #7\n' for i in range(4)))
        (self.state/'fixcount-7').write_text('11')
        (self.state/'owner-continue-7').write_text('{bad')
        scope=self.fixture.run_watchdog()
        self.assertIn('watchdog-detector-4',scope['alerts'])
        self.assertNotIn('cycling-7',scope['alerts'])

    def test_absent_record_is_zero_but_malformed_identity_or_types_refuse(self):
        self.assertEqual(checkpoint(self.state,7),0)
        base=dict(operation='continue',repo='Khalid9814/baloot-platform',pr=7,checkpoint=9,allowance=3)
        for edit in ({'pr':8},{'repo':'other/repo'},{'checkpoint':True},{'checkpoint':-1},{'allowance':0},{'operation':'scope'}):
            (self.state/'owner-continue-7').write_text(json.dumps(dict(base,**edit)))
            with self.subTest(edit=edit),self.assertRaises(ValueError):checkpoint(self.state,7)

    def test_noncycling_ack_cannot_hide_replacement_incident_at_same_severity(self):
        scope=self.fixture.run_watchdog();scope['alerts'].clear()
        key='resource-incident';scope['alerts'][key]=('WARN','incident one')
        scope['incidents'][key]={'identity':'one'};scope['publish'](final=True)
        out=self.state/'watchdog/outbox.txt';out.write_text('')
        (self.state/'ALERTS.ack').write_text(f'{key} {int(time.time()+7200)} investigating\n')
        scope['publish'](final=True);self.assertEqual(out.read_text(),'')
        scope['incidents'][key]={'identity':'two'};scope['alerts'][key]=('WARN','incident two')
        scope['publish'](final=True)
        self.assertIn('incident two',out.read_text())
        saved=json.loads((self.state/'watchdog/state.json').read_text())
        self.assertEqual(saved[key]['incident'],{'identity':'two'})
        self.assertNotIn('[ACK',saved[key]['msg'])


if __name__=='__main__':unittest.main()
