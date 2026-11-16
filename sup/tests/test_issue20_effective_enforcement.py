"""Effective policy agrees with real completion gates; no live observations."""
from contextlib import redirect_stderr
import io
import itertools
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
import health_invariants as health
import merge_enforcement as gate
import merge_independent as independent
from health_parts.merge_mode import effective_enforcement_mode, plan_state, health_alert


class EffectiveEnforcement(unittest.TestCase):
    def setup_case(self, root, lifecycle, marker, activated):
        state=root/'state';state.mkdir();plan=root/'plan.json'
        if lifecycle=='installed':plan.write_text(json.dumps(dict(slices=[],execution_policy={})))
        if lifecycle=='lost':(state/'enforcement-plan-installed').write_text(str(plan))
        if lifecycle=='unavailable':plan.write_text('[]')
        target=state/'enforce-merge-record'
        if marker=='symlink':target.symlink_to(state/'absent-target')
        elif marker=='directory':target.mkdir()
        elif marker=='fifo':
            import os
            os.mkfifo(target)
        elif marker!='absent':target.write_text(marker)
        if activated=='invalid':(state/'merge-record-activated').symlink_to(state/'absent-history')
        elif activated:(state/'merge-record-activated').touch()
        return state,plan

    def test_plan_marker_and_activation_matrix_matches_health_and_independent_gate(self):
        for lifecycle,marker,activated in itertools.product(
                ('installed','missing','lost','unavailable'),('absent','staged','enforce','invalid'),(False,True)):
            with self.subTest(plan=lifecycle,marker=marker,activated=activated), tempfile.TemporaryDirectory() as tmp:
                state,plan=self.setup_case(Path(tmp),lifecycle,marker,activated)
                policy=effective_enforcement_mode(state,plan_state(plan,state))
                self.assertEqual(policy['plan'],lifecycle)
                # No row in this bare-marker matrix has a current Owner
                # declaration. Actual declared staging is covered separately.
                expected_block=(lifecycle in ('lost','unavailable') or
                                lifecycle=='missing' and marker!='enforce')
                expected_required=not expected_block and (lifecycle=='installed' or marker=='enforce')
                self.assertEqual(policy['refused'],expected_block)
                self.assertEqual(policy['required'],expected_required)
                alert=health.plan_alerts(state,plan).get('enforcement-merge-record')
                self.assertEqual(alert,health_alert(policy))
                if lifecycle=='installed':
                    self.assertNotIn('UNENFORCED',str(alert))
                    self.assertNotIn('merges refused',str(alert))
                if lifecycle=='missing':
                    with redirect_stderr(io.StringIO()):
                        if expected_block:
                            with self.assertRaises(ValueError):independent.completion_enforced(state)
                        else:self.assertEqual(independent.completion_enforced(state),expected_required)
                    self.assertEqual((state/'merge-record-activated').exists(),activated or expected_required)

    def test_installed_gate_calls_full_completion_for_every_fallback_marker_and_history(self):
        for marker,activated in itertools.product(('absent','staged','enforce','invalid','symlink','directory','fifo'),(False,True,'invalid')):
            with self.subTest(marker=marker,activated=activated), tempfile.TemporaryDirectory() as tmp:
                state,plan=self.setup_case(Path(tmp),'installed',marker,activated)
                completion=SimpleNamespace(identity_for=Mock(return_value='S1'),merge_ready=Mock(return_value=False),
                    freeze_exception=Mock(return_value=None),done=set(),problems={'S1':'missing exact-head receipt'})
                env=SimpleNamespace(completion=completion,started={},round3_failed=[])
                source=json.loads(plan.read_text())
                with patch.object(gate,'plan_environment',return_value=env), \
                     patch.object(gate,'effective_policy_plan',return_value=source), \
                     patch.object(gate,'candidate') as candidate,patch.object(gate,'policy_gate') as policy, \
                     redirect_stderr(io.StringIO()):
                    self.assertEqual(gate.main(['merge','--state',str(state),'--plan',str(plan),'--pr','7']),1)
                    completion.merge_ready.assert_called_once_with(7)
                    candidate.assert_called_once();policy.assert_called_once()
                    completion.merge_ready.return_value=True
                    self.assertEqual(gate.main(['merge','--state',str(state),'--plan',str(plan),'--pr','7']),0)
                    self.assertEqual(completion.merge_ready.call_count,2)

    def test_lost_or_invalid_plan_never_falls_back_to_independent_staging(self):
        for lifecycle in ('lost','unavailable'):
            with self.subTest(lifecycle=lifecycle),tempfile.TemporaryDirectory() as tmp:
                state,plan=self.setup_case(Path(tmp),lifecycle,'staged',False)
                with patch.object(independent,'merge') as fallback,redirect_stderr(io.StringIO()):
                    self.assertEqual(gate.main(['merge','--state',str(state),'--plan',str(plan),'--pr','7']),1)
                    fallback.assert_not_called()

    def test_health_is_read_only_and_never_claims_probe_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            state,plan=self.setup_case(Path(tmp),'installed','enforce',False)
            before={p.name:p.read_bytes() for p in state.iterdir()}
            policy=effective_enforcement_mode(state,plan_state(plan,state))
            self.assertTrue(policy['required']);self.assertEqual(health_alert(policy)[0],'WARN')
            self.assertIn('reviewed activation',health_alert(policy)[1])
            health.plan_alerts(state,plan)
            self.assertEqual(before,{p.name:p.read_bytes() for p in state.iterdir()})
            (state/'enforce-merge-record').unlink()
            alert=health.plan_alerts(state,plan)['enforcement-merge-record']
            self.assertEqual(alert[0],'WARN');self.assertIn('not established',alert[1])
            self.assertFalse((state/'merge-record-activated').exists())

    def test_invalid_history_and_nonregular_markers_refuse_only_independent_fallback(self):
        for name in ('enforce-merge-record','merge-record-activated'):
            for kind in ('symlink','directory','fifo'):
                with self.subTest(name=name,kind=kind),tempfile.TemporaryDirectory() as tmp:
                    state,plan=self.setup_case(Path(tmp),'installed','absent',False)
                    target=state/name
                    if kind=='symlink':target.symlink_to(state/'absent-target')
                    elif kind=='directory':target.mkdir()
                    else:
                        import os
                        os.mkfifo(target)
                    self.assertTrue(effective_enforcement_mode(state)['refused'])
                    with self.assertRaises(ValueError):independent.completion_enforced(state)
                    self.assertTrue(effective_enforcement_mode(state,'installed')['required'])
                    self.assertEqual(health.plan_alerts(state,plan)['enforcement-merge-record'][0],'WARN')

    def test_real_independent_merge_and_probe_force_keep_full_completion(self):
        for marker,activated,forced in itertools.product(('absent','staged','enforce','invalid'),(False,True),(False,True)):
            with self.subTest(marker=marker,activated=activated,forced=forced),tempfile.TemporaryDirectory() as tmp:
                state,plan=self.setup_case(Path(tmp),'missing',marker,activated)
                p=Mock();p.pr.return_value={'head':{'sha':'a'*40}}
                p.queue_tasks.return_value={'S1':{}};p.up_to_date.return_value=True
                completion=Mock();completion.merge_ready.return_value=False;completion.problems={'S1':'receipt missing'}
                with patch.object(independent,'candidate') as candidate,patch.object(independent,'identity',return_value='S1'), \
                     patch('plan_evidence.Provider',return_value=p),patch('plan_completion.Completion',return_value=completion), \
                     redirect_stderr(io.StringIO()):
                    policy=effective_enforcement_mode(state,require_completion=forced)
                    if policy['refused'] or policy['required']:
                        with self.assertRaises(ValueError):independent.merge('repo',state,7,forced)
                    else:independent.merge('repo',state,7,forced)
                    candidate.assert_called_once()
                    if policy['required']:completion.merge_ready.assert_called_once_with(7)
                    else:completion.merge_ready.assert_not_called()

    def test_probe_state_omissions_do_not_downgrade_explicit_completion(self):
        from merge_probe import copy_state
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'source';source.mkdir();target=root/'probe'
            (source/'enforce-merge-record').write_text('invalid')
            (source/'merge-record-activated').touch()
            copy_state(source,target)
            self.assertFalse((target/'enforce-merge-record').exists())
            self.assertFalse((target/'merge-record-activated').exists())
            for state in (source,target):
                policy=effective_enforcement_mode(state,require_completion=True)
                self.assertTrue(policy['required']);self.assertFalse(policy['refused'])
            (source/'enforcement-plan-installed').touch()
            copy_state(source,target)
            self.assertEqual(plan_state(root/'missing-plan',target),'lost')
            self.assertTrue(effective_enforcement_mode(target,'lost',True)['refused'])

    def test_explicit_required_probe_cannot_be_downgraded_by_staged_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            state,plan=self.setup_case(Path(tmp),'missing','staged',False)
            self.assertFalse(effective_enforcement_mode(state)['required'])
            self.assertTrue(effective_enforcement_mode(state)['refused'])
            policy=effective_enforcement_mode(state,require_completion=True)
            self.assertTrue(policy['required']);self.assertFalse(policy['refused'])
            self.assertTrue(effective_enforcement_mode(state,'lost',True)['refused'])


if __name__=='__main__':unittest.main()
