"""Hosted installed synthetic plan through the actual sealed executable path."""
import json
import unittest
from sup.tests import merge_probe_installed_fixture as fixtures


class InstalledJourney(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.Fixture();self.addCleanup(self.f.close)

    def test_actual_executable_real_env_full_completion_and_fresh_main_get(self):
        result,directory=self.f.invoke()
        self.assertEqual(result['status'],'completed')
        receipt=json.loads((directory/'receipt.json').read_bytes())
        plan=json.loads((self.f.base.tasks/'master-plan.json').read_bytes())
        self.assertIn(self.f.base.task_code,plan['ext_sources'])
        self.assertEqual(plan,self.f.plan)
        qualification=json.loads((self.f.base.tasks/'plan-enforcement-receipt.md').read_bytes())
        self.assertTrue({str(path) for path in self.f.required_files}<=set(qualification['files']))
        self.assertIn(str(self.f.base.generation/'baloot-autopilot3/sup/tests/test_plan_enforcement.py'),qualification['files'])
        self.assertIn(str(self.f.base.generation/'baloot-autopilot3/sup/tests/test_packet_agreement.py'),qualification['files'])
        self.assertEqual(receipt['before'],receipt['after'])
        self.assertEqual(receipt['inputs']['tasks']['master-plan.json']['sha256'],self.f.digest)
        events=json.loads((directory/'execution.json').read_bytes())['events']
        self.assertTrue(any(e['kind']=='installed-executable' and e['accepted'] is True
                            and e['plan_sha256']==self.f.digest for e in events))
        self.assertTrue(any(e['kind']=='installed-environment' and e['has_completion'] is True for e in events))
        self.assertTrue(any(e['kind']=='completion' and e.get('accepted') is True for e in events))
        self.assertTrue(any(e['kind']=='merge-entry' and e['rc']==0 for e in events))
        transport=[json.loads(line) for line in (directory/'transport.jsonl').read_text().splitlines()]
        self.assertTrue(any(e['kind']=='REST-main-read' for e in transport))
        self.assertFalse(any(e['kind'].startswith('refused') for e in transport))
        self.assertFalse((self.f.base.state/'merge-record-activated').exists())

    def test_missing_real_roadmap_stays_refused_without_reapproving_or_activating(self):
        (self.f.base.tasks/'roadmap-current.json').unlink()
        result,directory=self.f.invoke()
        self.assertEqual(result['status'],'refused')
        self.assertFalse((self.f.base.state/'merge-record-activated').exists())
        execution=json.loads((directory/'execution.json').read_bytes())
        self.assertEqual(execution['status'],'refused')
        self.assertFalse(any(e['kind']=='completion' and e.get('accepted') is True for e in execution['events']))

    def test_changed_plan_bytes_cannot_reuse_fixed_approved_source(self):
        path=self.f.base.tasks/'master-plan.json';value=json.loads(path.read_bytes())
        value['enforcement_status']='PENDING_PILOT_CHANGE';path.write_text(json.dumps(value))
        result,_=self.f.invoke()
        self.assertEqual(result['status'],'refused')
        self.assertFalse((self.f.base.state/'merge-record-activated').exists())
