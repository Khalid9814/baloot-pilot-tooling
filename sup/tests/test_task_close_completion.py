"""Refusal boundaries only; positive close/Completion/NEXT lives in one E2E.

These focused cases reuse the existing offline Provider stand-in. They never
qualify merge evidence, publish PASS, or substitute a Completion verdict.
"""
import copy
import json
import unittest
from sup.tests.task_close_fixture import CompletionRefusalFixture


class TaskCloseCompletion(CompletionRefusalFixture,unittest.TestCase):
    def refused(self,detail=None):
        engine=self.engine()
        self.assertFalse(engine.done('S1'))
        if detail:self.assertIn(detail,str(engine.problems))
        out=self.next_choice(engine)
        self.assertNotEqual(out.get('slice_id'),'NEXT')
        self.assertNotEqual(out.get('slice',{}).get('slice_id'),'NEXT')
        self.assertFalse(any(row.get('slice_id')=='NEXT'
                             for row in out.get('packet_requests',[])))
        return engine

    def test_closed_unmerged_does_not_complete_or_release_next(self):
        self.pr.update(state='closed',merged_at=None,merge_commit_sha=None)
        self.refused('merged')

    def test_missing_merge_record_does_not_complete_after_physical_close(self):
        self.pr['body']='(S1)\n'
        self.refused('merge_record')

    def test_wrong_head_record_does_not_complete(self):
        self.record['head']='f'*40
        self.core.publish(self.pr,self.record)
        self.refused('merge_record')

    def test_reverted_merge_has_no_cached_completion_in_fresh_engine(self):
        self.core.p.reverts.add(self.pr['number'])
        self.refused()

    def test_ambiguous_provider_inventory_blocks_completion_and_next(self):
        duplicate=copy.deepcopy(self.pr);duplicate['number']=2
        self.core.p.prs[2]=duplicate;self.core.p.merged.append(duplicate)
        self.refused('ambiguous merged PRs')

    def test_unreadable_external_pr_keeps_completion_and_next_unresolved(self):
        def unreadable(_):raise ValueError('GitHub evidence unreadable: injected transport failure')
        self.core.p.pr=unreadable
        self.refused('GitHub evidence unreadable')

    def test_changed_scope_is_checked_again_after_terminal_observation(self):
        self.slice['expected_files']=['docs/other.md']
        self.refused('expected_files')

    def test_changed_owner_prerequisite_is_checked_again(self):
        owner=self.existing.slice_('OWNER-PENDING',kind='OWNER',order=3)
        self.plan['slices'].append(owner)
        self.slice.update(owner_gate=True,owner_gate_stage='admission',
                          owner_gate_item=owner['slice_id'])
        self.refused('owner_gate_item')

    def test_terminal_receipt_cannot_supply_missing_completion_evidence(self):
        self.core.p.state=self.state
        root=self.state/'.task-close/events';root.mkdir(parents=True)
        (root/'old-event.json').write_text(json.dumps(dict(status='closed',
            terminal='merged',completion=dict(done=True),generation='old')))
        self.pr['body']='(S1)\n'
        self.refused('merge_record')

    def test_new_generation_does_not_turn_old_terminal_receipt_into_pass(self):
        self.core.p.state=self.state
        root=self.state/'task-leases';root.mkdir()
        (root/'S1.json').write_text(json.dumps(dict(task_code='S1',generation='new',
            phase='reserved',terminal_event='old-event')))
        self.pr['body']='(S1)\n'
        self.refused('merge_record')


if __name__=='__main__':unittest.main()
