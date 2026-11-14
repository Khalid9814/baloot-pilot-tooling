"""F11: only later continuation authority supersedes a continuation grant."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from sup.tests import owner_fixture
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from owner_continuation import verify_grant,question


class ContinuationSupersession(unittest.TestCase):
    def verify(self,later):
        with tempfile.TemporaryDirectory() as td:
            state=Path(td);(state/'fixcount-7').write_text('5')
            incident='a'*64;repo='Khalid9814/baloot-platform'
            text='- 2026-11-12T00:00:00Z OWNER chat CONTINUE-7 Question: «'+question(repo,7,5,2,incident)+'» Answer verbatim: «نعم»\n'
            text+='- 2026-11-12T01:00:00Z OWNER chat OTHER Question: «'+later+'» Answer verbatim: «لا»\n'
            env=owner_fixture.write(state,text);env['BALOOT_OWNER_LEDGER']=env['LEDGER']
            grant=dict(operation='continue',repo=repo,pr=7,checkpoint=5,allowance=2,incident_sha256=incident,evidence_url='ledger:2026-11-12T00:00:00Z')
            (state/'owner-continue-7').write_text(json.dumps(grant))
            with patch.dict(os.environ,env):return verify_grant(state,7,5,5,incident)

    def test_unrelated_workflow_or_scope_decision_does_not_revoke_continuation(self):
        for later in ('Approve .github changes for Khalid9814/baloot-platform #7?',
                      'Add to EXPECTED_FILES for Khalid9814/baloot-platform #7: ["docs/a.md"]?'):
            with self.subTest(later=later):self.assertEqual(self.verify(later)[1],7)

    def test_other_repository_or_pr_continuation_does_not_revoke(self):
        for later in (question('KhalidWorks/Aqar',7,5,2,'a'*64),question('Khalid9814/baloot-platform',70,5,2,'a'*64)):
            with self.subTest(later=later):self.assertEqual(self.verify(later)[1],7)

    def test_later_same_continuation_refusal_revokes(self):
        with self.assertRaisesRegex(ValueError,'superseded'):
            self.verify(question('Khalid9814/baloot-platform',7,5,2,'a'*64))

    def test_replacement_budget_checkpoint_or_incident_supersedes_old_grant(self):
        for checkpoint,allowance,incident in ((5,1,'a'*64),(6,2,'a'*64),(5,2,'b'*64)):
            with self.subTest(checkpoint=checkpoint,allowance=allowance,incident=incident),self.assertRaisesRegex(ValueError,'superseded'):
                self.verify(question('Khalid9814/baloot-platform',7,checkpoint,allowance,incident))


if __name__=='__main__':unittest.main()
