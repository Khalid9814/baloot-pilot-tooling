"""All four sessions/runs must be distinct, using fully verified synthetic proofs."""
from pathlib import Path
import tempfile
import unittest
from scope_production import contract as c
from sup.tests.scope_contract_fixture import Provider
from sup.tests.scope_proof_records_fixture import record


class ScopeProofIndependence(unittest.TestCase):
    def setUp(self):
        from sup.tests.scope_git_test_support import install
        install(self)

    def fixture(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        return Provider(Path(temp.name))

    def identity(self,reply,key):
        return {key:reply['identity']['instance'] if key=='instance' else reply['isolation']['run_id']}

    def test_measurement_cannot_reuse_discovery_instance_or_run(self):
        for key in ('instance','run'):
            p=self.fixture()
            plan,row,value,_=record(p,measurement_identity=lambda discovered:self.identity(discovered,key))
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,'separate instances/runs'):
                c.validate_record(plan,row,value,p)

    def test_codex_review_cannot_reuse_discovery_instance_or_run(self):
        for key in ('instance','run'):
            p=self.fixture()
            def reuse(agent,discovered,measured,reviewed):
                return self.identity(discovered,key) if agent=='Codex' else {}
            plan,row,value,_=record(p,review_identity=reuse)
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,'independent isolation instances/runs'):
                c.validate_record(plan,row,value,p)

    def test_claude_review_cannot_reuse_measurement_instance_or_run(self):
        for key in ('instance','run'):
            p=self.fixture()
            def reuse(agent,discovered,measured,reviewed):
                return self.identity(measured,key) if agent=='Claude' else {}
            plan,row,value,_=record(p,review_identity=reuse)
            reason='two independent' if key=='instance' else 'independent isolation instances/runs'
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,reason):
                c.validate_record(plan,row,value,p)

    def test_second_review_cannot_reuse_first_review_instance_or_run(self):
        for key in ('instance','run'):
            p=self.fixture()
            def reuse(agent,discovered,measured,reviewed):
                return self.identity(reviewed['Codex'],key) if agent=='Claude' else {}
            plan,row,value,_=record(p,review_identity=reuse)
            reason='two independent' if key=='instance' else 'independent isolation instances/runs'
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,reason):
                c.validate_record(plan,row,value,p)


if __name__=='__main__':unittest.main()
