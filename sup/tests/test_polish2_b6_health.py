"""Focused health regressions. The existing enforcement selftest discovers this file."""
import json; from sup.checks.baloot_source import read_baloot
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
import health_invariants as health


class Health(unittest.TestCase):
    def test_G159_actual_observe_failure_producer_reaches_health_and_recovers(self):
        source=read_baloot(SUP.parent/'baloot.sh')
        producer=source[source.index('if ! python3 "$D/sup/merge_enforcement.py" observe'):]
        producer=producer[:producer.index('\n\n')]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'sup').mkdir();state=root/'state';state.mkdir()
            script=root/'sup/merge_enforcement.py';script.write_text('raise SystemExit(1)\n')
            command='D=$1; S=$1/state; log() { :; }; '+producer+'\necho continued'
            result=subprocess.run(['bash','-c',command,'_',tmp],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertIn('continued',result.stdout)
            alerts=health.plan_alerts(state,root/'absent-plan')
            self.assertEqual(alerts['enforcement-observe-failed'][0],'CRIT')
            self.assertTrue((state/'enforcement-observe-failed').exists(),'observer consumption must not clear the marker')
            script.write_text('raise SystemExit(0)\n')
            subprocess.run(['bash','-c',command,'_',tmp],check=True,capture_output=True)
            self.assertNotIn('enforcement-observe-failed',health.plan_alerts(state,root/'absent-plan'))

    def test_G164_malformed_persisted_alert_cannot_poison_other_alerts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'enforcement-outside-merges.json').write_text('outside #7')
            for bad in [dict(severity='CRITICAL',reason='broken'),dict(severity='WARN',reason=42),
                        dict(severity=[],reason='x'),dict(severity='CRIT',reason=''),[]]:
                for filename in ['enforcement-question-alert.json','enforcement-plan-alert.json']:
                    with self.subTest(record=bad,file=filename):
                        (root/filename).write_text(json.dumps(bad))
                        alerts=health.plan_alerts(root,root/'absent-plan')
                        self.assertIn('enforcement-outside-merges',alerts)
                        for severity,message in alerts.values():
                            self.assertIn(severity,('WARN','CRIT'))
                            self.assertIsInstance(message,str)
                            self.assertTrue(message.strip())
                        key='enforcement-plan' if 'plan-' in filename else 'enforcement-question-delivery'
                        self.assertEqual(alerts[key][0],'CRIT')

    def test_G164_unavailable_schema_library_does_not_disable_other_health_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'enforcement-question-alert.json').write_text('{"severity":"WARN","reason":"pending"}')
            (root/'enforcement-observe-failed').write_text('failed')
            with patch.dict(sys.modules,{'jsonschema':None}):
                alerts=health.plan_alerts(root,root/'absent-plan')
            self.assertEqual(alerts['enforcement-question-delivery'][0],'CRIT')
            self.assertEqual(alerts['enforcement-observe-failed'][0],'CRIT')
