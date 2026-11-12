"""F180: the final audit is a dependency, not merely an earlier order."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from plan_audit_orders import after_loop, audit_loop


class AuditDependencies(unittest.TestCase):
    def test_successor_rounds_retarget_release_edges_only(self):
        plan = dict(slices=[
            dict(slice_id='LR130-REAUDIT', order=1),
            dict(slice_id='LR130-EVIDENCE', order=2,
                 depends_on=['LR130-REAUDIT'], depends_on_resolved=['LR130-REAUDIT']),
            dict(slice_id='LR106-GO-PACKET', order=3,
                 depends_on=['OTHER', 'LR130-REAUDIT', 'LR130-EVIDENCE']),
            dict(slice_id='POST-GO', order=4, depends_on=['LR130-REAUDIT']),
        ])
        original = copy.deepcopy(plan)
        for round_ in (2, 3):
            previous = 'LR130-REAUDIT' if round_ == 2 else 'LR130-REAUDIT-2'
            current = 'LR130-REAUDIT-' + str(round_)
            plan = after_loop(plan, audit_loop(plan, round_, [dict(slice_id='FIX-'+str(round_))]))
            slices = {s['slice_id']: s for s in plan['slices']}
            self.assertEqual(slices['LR130-EVIDENCE']['depends_on'], [current])
            self.assertEqual(slices['LR130-EVIDENCE']['depends_on_resolved'], [current])
            self.assertEqual(slices['LR106-GO-PACKET']['depends_on'], ['OTHER', current, 'LR130-EVIDENCE'])
            self.assertEqual(slices['POST-GO']['depends_on'], [current])
            self.assertNotIn(previous, slices['LR106-GO-PACKET']['depends_on'])
            # Audit history itself remains immutable and auditable.
            self.assertIn(previous, slices)
        self.assertEqual(original['slices'][1]['depends_on'], ['LR130-REAUDIT'])

    def test_round_cap_escalation_does_not_manufacture_a_clean_audit(self):
        plan = dict(slices=[dict(slice_id='LR130-REAUDIT-3', order=1),
                            dict(slice_id='LR106-GO-PACKET', order=2, depends_on=['LR130-REAUDIT-3'])])
        result = after_loop(plan, audit_loop(plan, 4, []))
        self.assertEqual(result['slices'][1]['depends_on'], ['LR130-REAUDIT-3'])


if __name__ == '__main__':
    unittest.main()
