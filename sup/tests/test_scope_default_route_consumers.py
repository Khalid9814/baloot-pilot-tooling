"""Hosted downstream Providers retain real measured-scope authority after loading."""
import hashlib
import json
import os
from unittest.mock import patch
from sup.tests import test_scope_default_routes as fixture
from sup.tests.scope_authority_fixture import AuthorityFixture
from plan_evidence import Provider
from plan_overlays import load_effective,bind_sources
from agreement_producer_parts.source_routes import KEY
from plan_scope import effective_expected_files
import plan_agreement


class ScopeDefaultConsumers(AuthorityFixture):
    setup_measured=fixture.ScopeDefaultRoutes.setup_measured
    capture=fixture.ScopeDefaultRoutes.capture

    def agreement_fixture(self):
        self.setup_measured();row,_,_,built=self.build(self.selected)
        self.packet=self.state/'plan-packets/CHILD.md';self.packet.parent.mkdir(exist_ok=True)
        self.packet.write_text('MEASURED_BASE: '+self.f.base+'\n\nOBJECTIVE: Exact retained packet bytes\n')
        self.agreements=self.state/'agreements';directory=self.agreements/'CHILD';directory.mkdir(parents=True)
        scope=effective_expected_files(row,self.e.owner)
        # Full typed primary/Owner inputs are genuine. Deliberately stop the real
        # packet verifier at the next, unrelated agreement SHA check, after it
        # has consumed every primary reference through VerifiedPrimary.
        values={'inputs.md':built,'comparison.md':dict(debate_sha256='a'*64),
                'agreement.md':dict(slice_id='CHILD',inputs_sha256='0'*64,
                    packet_sha256=hashlib.sha256(self.packet.read_bytes()).hexdigest(),plan_scope=scope)}
        for name,value in values.items():(directory/name).write_text('```json\n'+json.dumps(value)+'\n```\n')
        def api(provider,path,*args,**kwargs):return self.fixture_api(provider,path,*args,**kwargs)
        transport=patch.object(Provider,'api',api)
        transport.start();self.addCleanup(transport.stop)
        return row

    def fixture_api(self,provider,path,*args,**kwargs):
        if path=='pulls?state=open&per_page=100':return []
        if path.startswith('issues/comments/'):
            number=path.removeprefix('issues/comments/')
            url='https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-'+number
            if number.isdigit() and url in self.e.artifacts:
                # Reuse the fixture's actual retained bytes and exact envelope.
                provider.read(url)
                return json.loads(provider.inputs['github:'+path])
        raise AssertionError('unexpected external transport '+path)

    def consumed_scope(self,p):
        routes=json.loads(p.inputs[KEY]);self.assertEqual(routes['plan'],str(self.plan_path))
        self.assertTrue(any('/plan-scope-proof-files/' in key for key in p.inputs))
        self.assertEqual(p.inputs[str(self.state/'plan-scopes/CHILD.json')],(self.state/'plan-scopes/CHILD.json').read_bytes())

    def test_real_agreement_check_consumes_full_scope_proofs_with_default_routes(self):
        row=self.agreement_fixture();plan=load_effective(self.plan_path,self.state,self.f.root,self.completion_path)
        p=Provider(plan,self.state,self.f.root,merged=[],open_prs=[]);p.agreements=self.agreements
        self.assertTrue(bind_sources(p,self.plan_path,self.completion_path))
        with self.assertRaisesRegex(ValueError,'agreement inputs/slice differs'):
            plan_agreement.check(p,row,self.packet,self.f.base)
        self.consumed_scope(p)

    def test_actual_integration_consumer_reaches_real_agreement_primary_checks(self):
        self.agreement_fixture();import integration_scope
        captured=[];original=plan_agreement.check
        def check(p,*args):captured.append(p);return original(p,*args)
        with patch.dict(os.environ,PILOT_PLAN=str(self.plan_path)),patch.object(Provider,'pr',return_value=dict(body='TASK_CODE: CHILD',title='')),\
                patch.object(Provider,'agreement_directory',return_value=self.agreements),patch.object(Provider,'queue_inventory',return_value=[]),\
                patch.object(plan_agreement,'check',side_effect=check),self.assertRaisesRegex(ValueError,'agreement inputs/slice differs'):
            integration_scope.scope(self.state,self.f.root,7)
        self.assertEqual(len(captured),1);self.consumed_scope(captured[0])

    def test_actual_custody_consumer_reaches_real_agreement_primary_checks(self):
        self.agreement_fixture();import task_custody,agreement_producer
        self.plan_path=self.f.root/'master-plan.json';self.plan_path.write_bytes(self.f.raw)
        packet=self.f.root/'.autopilot/task-packet.md';packet.parent.mkdir(exist_ok=True);packet.write_bytes(self.packet.read_bytes())
        chooser=agreement_producer.chooser();captured=[];original=plan_agreement.check
        def check(p,*args):captured.append(p);return original(p,*args)
        def api(p,path,*args,**kwargs):
            return self.fixture_api(p,path,*args,**kwargs)
        # The enforcement receipt is outside this source-routing unit; only its
        # readiness result is supplied. Owner/Completion and scope checks run.
        with patch.object(agreement_producer,'chooser',return_value=chooser),patch.object(chooser,'executable_problems',return_value=[]),\
                patch.object(Provider,'all_merged',return_value=[]),patch.object(Provider,'api',api),\
                patch.object(Provider,'agreement_directory',return_value=self.agreements),\
                patch.object(plan_agreement,'check',side_effect=check),self.assertRaisesRegex(ValueError,'agreement inputs/slice differs'):
            task_custody.initial_authority(self.state,self.f.root,dict(task_code='CHILD'))
        self.assertEqual(len(captured),1);self.consumed_scope(captured[0])
        self.assertEqual(packet.read_bytes(),self.packet.read_bytes())

    def test_loaded_measured_authority_can_use_real_locks_without_losing_unrelated_rows(self):
        self.setup_measured();plan=load_effective(self.plan_path,self.state,self.f.root,self.completion_path)
        p=Provider(plan,self.state,self.f.root,merged=[],open_prs=[]);bind_sources(p,self.plan_path,self.completion_path)
        from agreement_producer_parts.task_context import verified_row
        from plan_locks import Locks
        row=verified_row(p,'CHILD',self.f.base)
        self.assertTrue(self.engine(plan,p).generated(row))
        self.assertIn(self.unrelated,{s['slice_id'] for s in plan['slices']})
        locks=Locks(self.f.root/'locks',1000,[],lambda pr:'OPEN',lambda sid:True)
        with locks.transaction():locks.acquire('CHILD',row['expected_files'])
        records=locks.records();self.assertEqual({v['path'] for _,v in records},set(row['expected_files']))
        before={str(path):path.read_bytes() for path,_ in records}
        self.e.seal(later='no')
        with self.assertRaises(ValueError):verified_row(p,'CHILD',self.f.base)
        self.assertEqual({str(path):path.read_bytes() for path,_ in locks.records()},before)
