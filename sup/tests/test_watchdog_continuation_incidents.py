"""F10/F20: checkpoint observations and ACKs keep exact incident identity."""
import json
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch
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
        with patch('owner_continuation.verify_grant',return_value=('a'*64,12)) as verify:
            scope=self.fixture.run_watchdog()
        verify.assert_called_once()
        self.assertEqual(scope['incidents']['cycling-7']['owner_continue'],9)
        self.assertEqual(scope['incidents']['cycling-7']['continuation_ceiling'],12)
        self.assertIn('rounds 2/3 since last owner decision',scope['alerts']['cycling-7'][1])

    def test_malformed_checkpoint_is_visible_not_reported_as_zero(self):
        (self.root/'baloot-log.txt').write_text(''.join(stamp(i+20)+' [prep1] fixing PR #7\n' for i in range(4)))
        (self.state/'fixcount-7').write_text('11')
        (self.state/'owner-continue-7').write_text('{bad')
        scope=self.fixture.run_watchdog()
        self.assertEqual(scope['alerts']['cycling-7'][0],'CRIT')
        self.assertIn('continuation grant invalid',scope['alerts']['cycling-7'][1])

    def test_current_grant_uses_authoritative_allowance_at_checkpoint_counts(self):
        (self.root/'baloot-log.txt').write_text(''.join(stamp(i+20)+' [prep1] fixing PR #7\n' for i in range(4)))
        (self.state/'owner-continue-7').write_text(json.dumps(dict(operation='continue',
            repo='Khalid9814/baloot-platform',pr=7,checkpoint=10,allowance=5)))
        expected={10:(0,'WARN'),11:(1,'WARN'),15:(5,'CRIT')}
        for current,(spent,severity) in expected.items():
            with self.subTest(current=current):
                (self.state/'fixcount-7').write_text(str(current))
                with patch('owner_continuation.verify_grant',return_value=('a'*64,15)):
                    scope=self.fixture.run_watchdog()
                incident=scope['incidents']['cycling-7']
                self.assertEqual(incident['spent'],spent)
                self.assertEqual(incident['allowance'],5)
                self.assertEqual(incident['continuation_ceiling'],15)
                self.assertEqual(scope['alerts']['cycling-7'][0],severity)
        (self.state/'fixcount-7').write_text('16')
        with patch('owner_continuation.verify_grant',side_effect=ValueError('continuation allowance exhausted')):
            scope=self.fixture.run_watchdog()
        self.assertEqual(scope['alerts']['cycling-7'][0],'CRIT')
        self.assertIn('allowance exhausted',scope['alerts']['cycling-7'][1])

    def test_superseded_grant_stays_visible_and_legacy_record_needs_verified_chain(self):
        (self.root/'baloot-log.txt').write_text(''.join(stamp(i+20)+' [prep1] fixing PR #7\n' for i in range(4)))
        (self.state/'fixcount-7').write_text('11')
        # A structurally valid legacy JSON grant does not gain authority from its file alone.
        legacy=dict(operation='continue',repo='Khalid9814/baloot-platform',pr=7,checkpoint=10,allowance=5)
        (self.state/'owner-continue-7').write_text(json.dumps(legacy))
        with patch('owner_continuation.verify_grant',side_effect=ValueError('continuation superseded')):
            scope=self.fixture.run_watchdog()
        self.assertEqual(scope['alerts']['cycling-7'][0],'CRIT')
        self.assertIn('superseded',scope['alerts']['cycling-7'][1])
        with patch('owner_continuation.verify_grant',return_value=('b'*64,15)) as verify:
            scope=self.fixture.run_watchdog()
        verify.assert_called_once()
        self.assertTrue(scope['incidents']['cycling-7']['continuation_valid'])
        self.assertEqual(scope['incidents']['cycling-7']['spent'],1)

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
