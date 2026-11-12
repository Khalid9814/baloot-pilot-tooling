"""All four approved staging branch choices, through Completion.done only."""
import json
import tempfile
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from plan_completion import Completion
from plan_owner import Owner
from plan_records import sha
from sup.tests import owner_fixture
from sup.tests.test_enforce_0c import Provider, rec, slice_

ACTIONS = {
    'OWN-LR062-STAGING-RUN': 'LR062-STAGING-RUN',
    'OWN-LR087-FCM-LIVE-CHECK-STAGING-AUTH': 'LR087-FCM-LIVE-CHECK',
    'OWN-LR164-EMAIL-STAGING-AUTH': 'LR164-EMAIL-STAGING-CHECK',
    'OWN-LR184-CAPACITY-QUAL-STAGING-AUTH': 'LR184-CAPACITY-QUAL',
}


class StagingBranches(unittest.TestCase):
    def engine(self, sid, answer, mutate=None, chain_root=None):
        owner = slice_(sid, kind='OWNER', question_en='Choose staging branch for '+sid+'?')
        executed = slice_(sid+'-EXECUTED', evidence_type='derived', depends_on=[sid])
        provider = Provider()
        owner_row = rec(sid, kind='OWNER', url='ledger:2026-11-12T01:00:00Z#L9')
        provider.owner.answers[sid] = dict(answer=answer)
        if chain_root is not None:
            block='- 2026-11-12T01:00:00Z OWNER chat '+sid+' Question: «'+owner['question_en']+'» Answer verbatim: «'+answer+'»'
            owner_fixture.write(chain_root,block)
            seeded=json.loads((chain_root/'plan.json').read_text())
            seeded['slices']=[owner,executed]
            provider.owner=Owner(seeded,(chain_root/'ledger').read_text,(chain_root/'chain.tsv').read_text)
            owner_row=rec(sid,kind='OWNER',url='ledger:2026-11-12T01:00:00Z',digest=sha(block.encode()))
        author = dict(agent='supervisor', model='owner-supplied', instance='owner-record')
        payload = dict(slice_id=executed['slice_id'], outcome='PASS', author=author,
                       action=ACTIONS[sid], target_sha='a'*40, run_utc='2026-11-12T01:00:00Z',
                       owner_evidence_url=owner_row['evidence_url'], owner_evidence_sha256=owner_row['evidence_sha256'], record='Sanitized dated owner run results',
                       review_url='review')
        if mutate: mutate(payload)
        ref = provider.save('run', payload)
        review = dict(slice_id=executed['slice_id'], outcome='PASS', sha256=ref['evidence_sha256'],
                      reviewer=dict(agent='Codex', model='independent', instance='reviewer'),
                      acceptance=executed['acceptance'])
        provider.save('review', review)
        records = [owner_row, rec(executed['slice_id'], **ref)]
        return Completion(dict(slices=[owner,executed]), records, provider)

    def test_G043_authorization_and_owner_run_both_complete_without_agent_access(self):
        for sid, action in ACTIONS.items():
            for branch in ('authorize', 'owner runs'):
                with self.subTest(sid=sid, branch=branch):
                    e = self.engine(sid, branch+' '+action+' at '+'a'*40)
                    self.assertTrue(e.done(sid), e.problems)
                    self.assertTrue(e.done(sid+'-EXECUTED'), e.problems)

    def test_G043_both_branches_bind_exact_action_and_full_target(self):
        for sid, action in ACTIONS.items():
            for branch in ('authorize', 'owner runs'):
                for answer in (branch+' WRONG at '+'a'*40, branch+' '+action, branch+' '+action+' at abc', 'نعم'):
                    with self.subTest(sid=sid, answer=answer):
                        e = self.engine(sid, answer)
                        self.assertFalse(e.done(sid)); self.assertFalse(e.done(sid+'-EXECUTED'))

    def test_G043_owner_run_requires_dated_hash_bound_independently_reviewed_record(self):
        changes = [lambda a:a.update(target_sha='b'*40), lambda a:a.update(action='OTHER'),
                   lambda a:a.update(owner_evidence_url='unrelated'), lambda a:a.update(record=''),
                   lambda a:a.update(run_utc='undated'), lambda a:a.update(outcome='FAIL')]
        for sid, action in ACTIONS.items():
            for change in changes:
                with self.subTest(sid=sid, change=change):
                    e = self.engine(sid, 'owner runs '+action+' at '+'a'*40, change)
                    self.assertTrue(e.done(sid))
                    self.assertFalse(e.done(sid+'-EXECUTED'))
            e = self.engine(sid, 'owner runs '+action+' at '+'a'*40)
            e.provider.raw.pop('run')
            self.assertFalse(e.done(sid+'-EXECUTED'))
            e = self.engine(sid, 'owner runs '+action+' at '+'a'*40)
            e.provider.raw['review'] = e.provider.raw['review'].replace(b'"Codex"', b'"supervisor"')
            self.assertFalse(e.done(sid+'-EXECUTED'))
            e = self.engine(sid, 'owner runs '+action+' at '+'a'*40)
            e.provider.raw['run'] += b' '
            self.assertFalse(e.done(sid+'-EXECUTED'))

    def test_G043_real_chained_branch_choice_flows_through_completion(self):
        for sid, action in ACTIONS.items():
            for branch in ('authorize','owner runs'):
                with self.subTest(sid=sid,branch=branch), tempfile.TemporaryDirectory() as tmp:
                    e=self.engine(sid,branch+' '+action+' at '+'a'*40,chain_root=Path(tmp))
                    self.assertTrue(e.done(sid),e.problems)
                    self.assertTrue(e.done(sid+'-EXECUTED'),e.problems)

    def test_G043_authorize_needs_no_run_evidence_before_execution(self):
        for sid, action in ACTIONS.items():
            e = self.engine(sid, 'authorize '+action+' at '+'a'*40)
            e.provider.raw.clear()
            self.assertTrue(e.done(sid+'-EXECUTED'), e.problems)


if __name__ == '__main__': unittest.main()
