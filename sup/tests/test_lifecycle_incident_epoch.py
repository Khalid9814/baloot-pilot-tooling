"""F06: a new stopped epoch must not retain the previous incident identity."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pr_lifecycle import transact


class IncidentEpoch(unittest.TestCase):
    def test_second_stop_binds_new_evidence_and_retains_prior_identity(self):
        with tempfile.TemporaryDirectory() as td:
            state=Path(td);incident=state/'ESCALATE-7'
            incident.write_text('7 nochange-owner first incident\n')
            first=transact(state,7,'stop')
            first=transact(state,7,'state')
            old=first['incident_sha256']
            continued=transact(state,7,'continue',grant='a'*64)
            self.assertEqual(continued['incident_sha256'],old)
            incident.write_text('7 nochange-owner second incident\n')
            transact(state,7,'nochange');transact(state,7,'nochange')
            second=transact(state,7,'state')
            new=hashlib.sha256(hashlib.sha256(incident.read_bytes()).hexdigest().encode()).hexdigest()
            self.assertEqual(second['incident_sha256'],new)
            self.assertNotEqual(new,old)
            self.assertEqual(second['epoch'],1)
            self.assertEqual(second['incident_history'],[dict(epoch=0,incident_sha256=old)])

    def test_repeated_grant_does_not_archive_or_reset_twice(self):
        with tempfile.TemporaryDirectory() as td:
            state=Path(td);(state/'ESCALATE-7').write_text('7 nochange-owner one\n')
            transact(state,7,'stop');transact(state,7,'continue',grant='a'*64)
            first=transact(state,7,'state')
            second=transact(state,7,'continue',grant='a'*64)
            self.assertEqual(second,first)


if __name__=='__main__':unittest.main()
