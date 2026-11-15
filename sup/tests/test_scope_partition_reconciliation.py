"""Hosted actual producer -> pending -> signed nested reconciliation -> Replay."""
import copy
import json
from unittest.mock import patch
from sup.tests.scope_authority_fixture import AuthorityFixture
from sup.tests import test_scope_split_renewal as fixture
from sup.tests.scope_transaction_fixture import FixtureEffects
from agreement_producer_parts.task_context import measurement_source,verified_row
from scope_production import contract,partitions
from scope_production.producer import produce


class PartitionReconciliation(AuthorityFixture):
    subdivision=fixture.SplitRenewal.subdivision
    split_parent=fixture.SplitRenewal.split_parent

    def pending(self,nested=False):
        plan,p,parent,child=self.split_parent()
        if nested:self.subdivision(child,'LEAF',1.0012,84);plan=self.plan();p=self.provider(plan)
        oldfiles={str(x):x.read_bytes() for x in (self.state/'plan-splits').glob('*.json')}
        path=self.state/'plan-scopes/CHILD.json';old=path.read_bytes()
        previous_base=contract.record_artifact(p,json.loads(old)['proposal'])['base']
        base='c'*40;self.bases.add(base);self.f.base=base
        source,_,_,_=measurement_source(p,'CHILD',base)
        outcome=produce(plan,source,p,base,FixtureEffects(p,self.model))
        self.assertEqual(outcome['status'],'pending-partition');self.assertEqual(path.read_bytes(),old)
        self.assertEqual(len(self.calls),8)
        pending=contract.record_artifact(p,outcome['pending']);record=contract.record_artifact(p,pending['record'])
        self.assertEqual(pending['previous_sha256'],contract.sha(old))
        self.assertEqual(contract.read_artifact(p,pending['previous']['evidence_url']),old)
        payload,metadata=contract.validate_record(plan,source,record,p)
        parents={'CHILD':dict(source,expected_files=payload['expected_files'],scope_measurement=metadata)}
        oldpartitions=[contract.record_artifact(p,ref) for ref in pending['partitions']]
        refs=[];receipts=[]
        while oldpartitions:
            ready=[v for v in oldpartitions if v['parent'] in parents]
            self.assertTrue(ready)
            for oldpartition in ready:
                parent=parents[oldpartition['parent']]
                children=[dict(parent,slice_id=c['slice_id'],order=c['order'],title=c['title']) for c in oldpartition['children']]
                receipt=dict(kind='PURE_SPLIT',author=dict(role='supervisor'),parent=parent['slice_id'],objective=parent['objective'],
                    children=children,replaces_partition_sha256=contract.sha(contract.encoded(oldpartition)),
                    assents=[dict(agent=a,assent='AGREE') for a in ('Claude','Codex')])
                refs.append(self.e.save(90+len(refs),receipt));receipts.append(receipt)
                parents.update({c['slice_id']:c for c in children});oldpartitions.remove(oldpartition)
        return dict(plan=plan,p=p,source=source,outcome=outcome,refs=refs,receipts=receipts,parents=parents,
                    path=path,old=old,oldfiles=oldfiles,base=base,previous_base=previous_base)

    def activate(self,f,refs=None):
        return partitions.reconcile(f['plan'],f['source'],f['p'],f['outcome']['pending'],f['refs'] if refs is None else refs)

    def intact(self,f):
        self.assertEqual(f['path'].read_bytes(),f['old'])
        for name,raw in f['oldfiles'].items():
            from pathlib import Path
            self.assertEqual(Path(name).read_bytes(),raw)
        self.assertEqual(len(self.calls),8)

    def test_nested_single_wrapper_activation_full_consumer_replay_and_idempotence(self):
        f=self.pending(nested=True);self.assertEqual(len(f['refs']),2)
        with self.assertRaisesRegex(ValueError,'scope base differs'):verified_row(f['p'],'LEAF',f['base'])
        self.assertEqual(self.activate(f,list(reversed(f['refs'])))['status'],'installed')
        active=f['path'].read_bytes();self.assertNotEqual(active,f['old'])
        self.f.base=f['base'];f['p']=self.provider(self.plan());row=verified_row(f['p'],'LEAF',f['base'])
        self.assertEqual(row,f['parents']['LEAF']);self.assertTrue(f['p'].pure_split(row))
        replay,_=self.replay(f['p'])
        with patch('agreement_sources.read_regular',side_effect=AssertionError('live Replay source')):
            self.assertEqual(verified_row(replay,'LEAF',f['base']),row)
        self.assertEqual(self.activate(f)['status'],'installed')
        self.assertEqual(f['path'].read_bytes(),active);self.assertEqual(len(self.calls),8)
        for name,raw in f['oldfiles'].items():
            from pathlib import Path
            self.assertEqual(Path(name).read_bytes(),raw)

    def test_incomplete_nested_rebind_never_publishes_parent(self):
        f=self.pending(nested=True)
        with self.assertRaisesRegex(ValueError,'nested partition reconciliation is incomplete'):self.activate(f,f['refs'][:1])
        self.intact(f)

    def test_real_receipt_with_union_mismatch_preserves_old_authority(self):
        f=self.pending();receipt=copy.deepcopy(f['receipts'][0]);receipt['children'][0]['expected_files']=['docs/original.md']
        ref=self.e.save(95,receipt)
        with self.assertRaisesRegex(ValueError,'union differs'):self.activate(f,[ref])
        self.intact(f)

    def test_missing_independent_assent_cannot_activate_pending_proof(self):
        f=self.pending();receipt=copy.deepcopy(f['receipts'][0]);receipt['assents']=receipt['assents'][:1]
        ref=self.e.save(95,receipt)
        with self.assertRaisesRegex(ValueError,'dual assent'):self.activate(f,[ref])
        self.intact(f)

    def test_wrong_prior_digest_cannot_rebind_another_retained_partition(self):
        f=self.pending();receipt=copy.deepcopy(f['receipts'][0]);receipt['replaces_partition_sha256']='0'*64
        ref=self.e.save(95,receipt)
        with self.assertRaisesRegex(ValueError,'each exact affected partition'):self.activate(f,[ref])
        self.intact(f)

    def test_current_owner_revocation_blocks_activation(self):
        f=self.pending();self.e.seal(later='no')
        with self.assertRaises(ValueError):self.activate(f)
        self.intact(f)

    def test_changed_full_canonical_context_blocks_activation(self):
        f=self.pending();self.e.child['notes']='New unquoted approved requirement';self.e.seal()
        with self.assertRaises(ValueError):self.activate(f)
        self.intact(f)

    def test_tampered_retained_partition_is_not_hidden_by_new_receipt(self):
        f=self.pending();path=self.state/'plan-splits/PART.json';old=path.read_bytes();record=json.loads(old)
        record['children'][0]['acceptance']='tamper';path.write_text(json.dumps(record));changed=path.read_bytes()
        with self.assertRaises(ValueError):self.activate(f)
        self.assertEqual(path.read_bytes(),changed);self.assertEqual(f['path'].read_bytes(),f['old'])
        self.assertEqual(len(self.calls),8)

    def test_pending_or_corrupt_new_proof_cannot_become_effective(self):
        f=self.pending();pending=contract.record_artifact(f['p'],f['outcome']['pending']);record=contract.record_artifact(f['p'],pending['record'])
        path=self.state/'plan-scope-artifacts'/(record['proposal']['evidence_sha256']+'.json')
        path.write_bytes(path.read_bytes()+b'tamper')
        with self.assertRaisesRegex(ValueError,'hash differ'):self.activate(f)
        self.intact(f)

    def test_source_revoked_during_full_preview_refuses_before_atomic_publication(self):
        f=self.pending();original=partitions.verify_payload;called=[]
        def revoke(*args,**kwargs):
            result=original(*args,**kwargs);called.append(True);self.e.seal(later='no');return result
        with patch.object(partitions,'verify_payload',side_effect=revoke),self.assertRaises(ValueError):self.activate(f)
        self.assertTrue(called);self.intact(f)

    def reject_after_last_full_validation(self,f,change):
        original=partitions.validate_record;calls=[];changed=[]
        pending=contract.record_artifact(f['p'],f['outcome']['pending'])
        def validate(*args,**kwargs):
            result=original(*args,**kwargs)
            if 'partition_reconciliation' in args[2] and not kwargs.get('_history'):
                calls.append(True)
                # The three real top-level proofs run before the lock, inside
                # it, and after the complete candidate reconstruction.
                if len(calls)==3:change();changed.append(True)
            return result
        with patch.object(partitions,'validate_record',side_effect=validate),self.assertRaises(ValueError):self.activate(f)
        self.assertEqual(len(calls),3);self.assertEqual(changed,[True]);self.intact(f)
        self.assertEqual(contract.record_artifact(f['p'],f['outcome']['pending']),pending)

    def test_owner_revoked_after_last_full_validation_preserves_active_wrapper_and_pending(self):
        f=self.pending()
        self.reject_after_last_full_validation(f,lambda:self.e.seal(later='no'))

    def test_primary_changed_after_last_full_validation_preserves_active_wrapper_and_pending(self):
        reference=self.e.save(98,dict(text='Current explicitly cited source requirement'))
        url=reference['evidence_url'];self.e.child['source_refs']=[url];self.e.seal()
        f=self.pending()
        def change():self.e.artifacts[url]=b'Changed explicitly cited source requirement'
        self.reject_after_last_full_validation(f,change)

    def test_owner_change_after_final_payload_check_is_guarded_before_atomic_publication(self):
        f=self.pending();original_validate=partitions.validate_record;original_payload=partitions.verify_payload
        calls=[];changed=[];pending=contract.record_artifact(f['p'],f['outcome']['pending'])
        def validate(*args,**kwargs):
            result=original_validate(*args,**kwargs)
            if 'partition_reconciliation' in args[2] and not kwargs.get('_history'):calls.append(True)
            return result
        def verify(*args,**kwargs):
            result=original_payload(*args,**kwargs)
            if len(calls)==3 and not changed:self.e.seal(later='no');changed.append(True)
            return result
        with patch.object(partitions,'validate_record',side_effect=validate),patch.object(partitions,'verify_payload',side_effect=verify),self.assertRaises(ValueError):
            self.activate(f)
        self.assertEqual(len(calls),3);self.assertEqual(changed,[True]);self.intact(f)
        self.assertEqual(contract.record_artifact(f['p'],f['outcome']['pending']),pending)

    def test_primary_change_after_final_payload_check_preserves_wrapper_and_pending(self):
        self.e.child['notes']='Read tasks:source-context.md before measuring.'
        primary=self.f.root/'source-context.md';primary.write_text('Approved current primary context.\n');self.e.seal()
        f=self.pending();original_validate=partitions.validate_record;original_payload=partitions.verify_payload
        calls=[];changed=[];pending=contract.record_artifact(f['p'],f['outcome']['pending'])
        def validate(*args,**kwargs):
            result=original_validate(*args,**kwargs)
            if 'partition_reconciliation' in args[2] and not kwargs.get('_history'):calls.append(True)
            return result
        def verify(*args,**kwargs):
            result=original_payload(*args,**kwargs)
            if len(calls)==3 and not changed:
                primary.write_text('Changed after the final real payload verification.\n');changed.append(True)
            return result
        with patch.object(partitions,'validate_record',side_effect=validate),patch.object(partitions,'verify_payload',side_effect=verify),self.assertRaises(ValueError):
            self.activate(f)
        self.assertEqual(len(calls),3);self.assertEqual(changed,[True]);self.intact(f)
        self.assertEqual(contract.record_artifact(f['p'],f['outcome']['pending']),pending)

    def test_pending_cached_reentry_keeps_old_effective_wrapper_and_never_resamples(self):
        f=self.pending()
        current=verified_row(f['p'],'PART',f['previous_base'])
        self.assertEqual(current['scope_measurement']['base'],f['previous_base'])
        self.assertNotEqual(f['previous_base'],f['base'])
        self.assertEqual(self.f.base,f['base'])
        again=produce(f['plan'],f['source'],f['p'],f['base'],FixtureEffects(f['p'],self.model))
        self.assertEqual(again,f['outcome']);self.intact(f)
        with self.assertRaisesRegex(ValueError,'scope base differs'):verified_row(f['p'],'PART',f['base'])

    def test_second_renewal_retains_full_exact_wrapper_and_partition_history(self):
        f=self.pending();self.activate(f);first=f['path'].read_bytes()
        self.f.base=f['base'];plan=self.plan();p=self.provider(plan);base='d'*40;self.bases.add(base)
        # Advance the actual fixture origin/main alongside the requested renewal,
        # as pending() does for the first replacement. Old proof remains at c.
        self.f.base=base
        self.assertEqual(p.git('rev-parse','origin/main^{commit}').stdout.strip(),base)
        source,_,_,_=measurement_source(p,'CHILD',base)
        pending=produce(plan,source,p,base,FixtureEffects(p,self.model))
        self.assertEqual(pending['status'],'pending-partition');self.assertEqual(f['path'].read_bytes(),first)
        staged=contract.record_artifact(p,pending['pending']);record=contract.record_artifact(p,staged['record'])
        payload,metadata=contract.validate_record(plan,source,record,p)
        parent=dict(source,expected_files=payload['expected_files'],scope_measurement=metadata)
        child=dict(parent,slice_id='PART',order=1.0011,title='Pure scope partition')
        old=contract.record_artifact(p,staged['partitions'][0])
        receipt=dict(kind='PURE_SPLIT',author=dict(role='supervisor'),parent='CHILD',objective=source['objective'],
            children=[child],replaces_partition_sha256=contract.sha(contract.encoded(old)),
            assents=[dict(agent=a,assent='AGREE') for a in ('Claude','Codex')])
        result=partitions.reconcile(plan,source,p,pending['pending'],[self.e.save(97,receipt)])
        self.assertEqual(result['status'],'installed');self.assertEqual(len(self.calls),12)
        active=json.loads(f['path'].read_bytes());prior=active['partition_reconciliation']['previous']
        self.assertEqual(prior['evidence_sha256'],contract.sha(first))
        self.assertEqual(contract.read_artifact(p,prior['evidence_url']),first)
        actual=verified_row(p,'PART',base);self.assertEqual(actual,child)
        replay,_=self.replay(p)
        with patch('agreement_sources.read_regular',side_effect=AssertionError('live Replay source')):
            self.assertEqual(verified_row(replay,'PART',base),child)
        for name,raw in f['oldfiles'].items():
            from pathlib import Path
            self.assertEqual(Path(name).read_bytes(),raw)
