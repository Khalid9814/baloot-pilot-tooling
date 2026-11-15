"""Hosted parent renewal retains exact current pure-partition authority."""
import copy
import json
from sup.tests.scope_authority_fixture import AuthorityFixture
from sup.tests import test_scope_canonical_lineage as lineage_fixture
from sup.tests.scope_transaction_fixture import FixtureEffects
from agreement_producer_parts.task_context import measurement_source,verified_row
from scope_production import contract
from scope_production.producer import produce
from scope_production.partitions import reconcile


class SplitRenewal(AuthorityFixture):
    subdivision=lineage_fixture.CanonicalScope.subdivision

    def split_parent(self):
        plan=self.measure();parent=next(row for row in plan['slices'] if row['slice_id']=='CHILD')
        child=self.subdivision(parent,'PART',1.0011,81)
        plan=self.plan();provider=self.provider(plan)
        return plan,provider,parent,child

    def test_base_advance_renews_parent_but_old_partition_cannot_inherit_new_proof(self):
        plan,provider,parent,child=self.split_parent()
        self.assertTrue(self.engine(plan,provider).generated(child))
        self.assertFalse(self.engine(plan,provider).done('PART'))
        wrapper=self.state/'plan-scopes/CHILD.json';old=wrapper.read_bytes()
        newbase='c'*40;self.bases.add(newbase);self.f.base=newbase
        with self.assertRaisesRegex(ValueError,'parent first'):
            measurement_source(provider,'PART',newbase)
        source,effective,view,replacement=measurement_source(provider,'CHILD',newbase)
        self.assertEqual(source,self.e.child)
        self.assertNotIn('scope_measurement',source);self.assertNotIn('split_children',source)
        self.assertEqual(replacement,contract.sha(old))
        self.assertEqual(next(row for row in effective['slices'] if row['slice_id']=='CHILD')['split_children'],['PART'])
        self.assertEqual(view._scope_construction.source_rows['CHILD'],self.e.child)
        pending=produce(plan,source,provider,newbase,FixtureEffects(provider,self.model))
        self.assertEqual(pending['status'],'pending-partition')
        self.assertEqual(wrapper.read_bytes(),old)
        self.assertEqual(self.calls,['discover','measure','review-codex','review-claude']*2)
        with self.assertRaisesRegex(ValueError,'scope base differs'):
            verified_row(provider,'PART',newbase)
        # Pending proof cannot authorize a child. Only a real supervisor receipt
        # over its metadata can activate parent plus partition in one wrapper.
        staged=contract.record_artifact(provider,pending['pending'])
        record=contract.record_artifact(provider,staged['record'])
        payload,metadata=contract.validate_record(plan,source,record,provider)
        renewed=dict(source,expected_files=payload['expected_files'],scope_measurement=metadata)
        self.assertEqual(metadata['base'],newbase)
        self.assertNotEqual(metadata['evidence_sha256'],parent['scope_measurement']['evidence_sha256'])
        nextchild=dict(renewed,slice_id='PART',order=1.0011,title='Pure scope partition')
        oldpartition=contract.record_artifact(provider,staged['partitions'][0])
        receipt=dict(kind='PURE_SPLIT',author=dict(role='supervisor'),parent='CHILD',objective=source['objective'],
            children=[nextchild],replaces_partition_sha256=contract.sha(contract.encoded(oldpartition)),
            assents=[dict(agent=agent,assent='AGREE') for agent in ('Claude','Codex')])
        reference=self.e.save(82,receipt)
        result=reconcile(plan,source,provider,pending['pending'],[reference])
        self.assertEqual(result['status'],'installed')
        self.assertNotEqual(wrapper.read_bytes(),old)
        self.f.base=newbase
        self.assertFalse(self.provider(self.plan()).pure_split(child))
        actual=verified_row(provider,'PART',newbase)
        self.assertEqual(actual,nextchild)
        self.assertEqual(actual['scope_measurement'],metadata)
        with self.assertRaisesRegex(ValueError,'scope base differs'):
            verified_row(provider,'PART','a'*40)
        self.assertFalse((self.state/'plan-scopes/PART.json').exists())

    def test_partition_tamper_is_not_hidden_by_pre_split_source_reconstruction(self):
        plan,provider,parent,child=self.split_parent()
        path=self.state/'plan-splits/PART.json';record=json.loads(path.read_bytes())
        record['children'][0]['acceptance']='Unapproved replacement acceptance'
        path.write_text(json.dumps(record));wrapper=(self.state/'plan-scopes/CHILD.json').read_bytes()
        with self.assertRaisesRegex(ValueError,'pure split'):
            measurement_source(provider,'CHILD',self.f.base)
        self.assertEqual((self.state/'plan-scopes/CHILD.json').read_bytes(),wrapper)
        self.assertEqual(len(self.calls),4)

    def test_even_authenticated_partition_with_incomplete_union_blocks_renewal(self):
        plan,provider,parent,child=self.split_parent()
        child=copy.deepcopy(child);child['expected_files']=[parent['expected_files'][0]]
        receipt=dict(kind='PURE_SPLIT',author=dict(role='supervisor'),parent='CHILD',objective=parent['objective'],
            children=[child],assents=[dict(agent=agent,assent='AGREE') for agent in ('Claude','Codex')])
        reference=self.e.save(83,receipt)
        record=dict(parent='CHILD',objective=parent['objective'],children=[child],
            supervisor_receipt=dict(url=reference['evidence_url'],sha256=reference['evidence_sha256']))
        (self.state/'plan-splits/PART.json').write_text(json.dumps(record))
        with self.assertRaisesRegex(ValueError,'pure split'):
            measurement_source(provider,'CHILD',self.f.base)
        self.assertEqual(len(self.calls),4)

    def test_current_owner_revocation_invalidates_renewal_despite_retained_partition(self):
        plan,provider,parent,child=self.split_parent()
        wrapper=(self.state/'plan-scopes/CHILD.json').read_bytes()
        self.e.seal(later='no')
        with self.assertRaises(ValueError):measurement_source(provider,'CHILD',self.f.base)
        self.assertEqual((self.state/'plan-scopes/CHILD.json').read_bytes(),wrapper)
        self.assertEqual(len(self.calls),4)

    def test_caller_plan_cannot_supply_source_rows_or_erase_verified_parent_annotation(self):
        plan,provider,parent,child=self.split_parent()
        provider.plan=copy.deepcopy(plan)
        next(row for row in provider.plan['slices'] if row['slice_id']=='CHILD')['acceptance']='Caller mutation'
        provider._scope_construction={'source_rows':{'CHILD':dict(self.e.child,acceptance='Serialized grant')}}
        source,effective,view,replacement=measurement_source(provider,'CHILD',self.f.base)
        self.assertEqual(source,self.e.child)
        current=next(row for row in effective['slices'] if row['slice_id']=='CHILD')
        with self.assertRaisesRegex(ValueError,'canonical scope/amendment construction'):
            view._scope_construction.source(dict(current,split_children=[]))
        self.assertIsNotNone(replacement)
        self.assertEqual(len(self.calls),4)

    def test_replay_reconstructs_pre_split_source_from_captured_current_proofs(self):
        from unittest.mock import patch
        plan,provider,parent,child=self.split_parent()
        source,effective,view,replacement=measurement_source(provider,'CHILD',self.f.base)
        replay,_=self.replay(provider)
        with patch('agreement_sources.read_regular',side_effect=AssertionError('live source read')):
            replayed,again,checked,digest=measurement_source(replay,'CHILD',self.f.base)
        self.assertEqual(replayed,source)
        self.assertEqual(digest,replacement)
        self.assertEqual(checked._scope_construction.source_rows['CHILD'],self.e.child)
        self.assertEqual(next(row for row in again['slices'] if row['slice_id']=='CHILD')['split_children'],['PART'])
