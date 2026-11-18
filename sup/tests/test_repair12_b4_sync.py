"""Authority convergence, conflict isolation and deletion acknowledgements."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from sup.tests import test_fix4_a_sync as fixture
record=fixture.record
import state_generation as sg
import sync_result as sr


class Reconciliation(unittest.TestCase):
    def exact_marker_install(self,state,marker_name='evidence-7.md'):
        before=sg.snapshot(state,'sknana')
        return sg.install(state,record({marker_name:b'central authority'}),before,exact_pr=7)

    def test_exact_install_retires_only_proven_dead_custody_and_preserves_other_pr(self):
        import os
        with tempfile.TemporaryDirectory() as d:
            state=Path(d)
            dead=2**30
            claim=state/'claimlock-7';claim.mkdir()
            (claim/'holder').write_text('khalidWorks '+str(dead))
            (claim/'identity.json').write_text('{malformed legacy identity')
            (state/'working-8').write_text('active replacement for another PR')
            result=self.exact_marker_install(state)
            self.assertEqual((state/'evidence-7.md').read_bytes(),b'central authority')
            self.assertFalse(claim.exists())
            self.assertTrue((state/'working-8').exists())
            self.assertEqual(result['reconciliation']['deferred'],[])

    def test_exact_install_defers_active_malformed_replaced_and_disagreeing_custody(self):
        import os
        cases=('active','malformed','replacement','disagreement')
        for case in cases:
            with self.subTest(case=case),tempfile.TemporaryDirectory() as d:
                state=Path(d);claim=state/'claimlock-7';claim.mkdir()
                if case=='active':
                    (claim/'holder').write_text('khalidWorks '+str(os.getpid()))
                    (claim/'identity.json').write_text('{}')
                else:
                    (claim/'holder').write_text('khalidWorks '+str(2**30))
                    (claim/'identity.json').write_text('{broken')
                if case=='malformed':(claim/'holder').write_text('not a holder')
                if case=='replacement':(state/'working-7').write_text(str(2**30+1))
                if case=='disagreement':(state/'working-7').write_text(str(os.getpid()))
                result=self.exact_marker_install(state)
                self.assertFalse((state/'evidence-7.md').exists())
                self.assertIn('evidence-7.md',result['reconciliation']['deferred'])
                self.assertTrue(claim.exists())

    def test_exact_install_interrupted_marker_cleanup_stays_deferred(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);claim=state/'claimlock-7';claim.mkdir()
            (claim/'holder').write_text('khalidWorks '+str(2**30))
            (claim/'identity.json').write_text('{broken')
            with patch('claim_identity.shutil.rmtree',side_effect=OSError('interrupted cleanup')):
                result=self.exact_marker_install(state)
            self.assertFalse((state/'evidence-7.md').exists())
            self.assertIn('evidence-7.md',result['reconciliation']['deferred'])
            self.assertTrue(claim.exists())

    def retained_hold(self,root):
        import base64
        versions=json.loads((Path(__file__).parent/'fixtures/repair12-held-1726.json').read_text())['versions']
        worker=root/'worker';central=root/'central'
        for state,side in ((worker,'worker'),(central,'central')):
            state.mkdir()
            for name,raw in versions[side].items():(state/name).write_bytes(base64.b64decode(raw))
        return worker,central

    def test_retained_legacy_hold_pins_absence_without_live_state_edits(self):
        with tempfile.TemporaryDirectory() as d:
            worker,central=self.retained_hold(Path(d))
            for _ in range(3):
                self.exchange_pair(worker,central)
                row=sr.publish(worker,'ok','a'*64)
                self.assertEqual(row['status'],'expected-quarantine')
                self.assertEqual(row['deferred_names'],list(sg.evidence_names('1726')))
                self.assertIsNone(row['expected_quarantines']['1726']['worker_hashes']['evidence-1726.md.identity.json'])
                self.assertFalse((worker/'evidence-1726.md.identity.json').exists())
                self.assertFalse((central/'ESCALATE-1726.owner-hold').exists())
                self.assertTrue(sr.success(row,'a'*64))
                self.assertFalse(sr.success(row,'a'*64,row['pr_revisions']['1726'],1726))
                sr.validate_central_exception(central,row)
                for section,key in ((row,'observed_hashes'),(row['installation'],'expected_hashes'),
                                    (row['installation']['peer'],'expected_hashes'),(row['installation']['peer'],'installed_hashes')):
                    digest=section[key].pop('evidence-1726.md.identity.json')
                    self.assertFalse(sr.success(row,'a'*64))
                    section[key]['evidence-1726.md.identity.json']=digest
            self.check_landing(row,True)

    def test_retained_hold_cannot_cover_new_bytes_epoch_incident_custody_or_other_pr(self):
        for fault in ('central','worker','sidecar','incident','epoch','custody','other-pr','guard-symlink'):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as d:
                worker,central=self.retained_hold(Path(d))
                self.exchange_pair(worker,central)
                first=sr.publish(worker,'ok','a'*64)
                if fault=='central':(central/'evidence-1726.md').write_bytes(b'new central')
                if fault=='worker':(worker/'evidence-1726.md').write_bytes(b'new worker')
                if fault=='sidecar':(worker/'evidence-1726.md.identity.json').write_text('{}')
                if fault=='incident':(central/'ESCALATE-1726').write_text('new incident')
                if fault=='epoch':(central/'pr-lifecycle-1726.json').write_text('{}')
                if fault=='custody':(central/'working-1726').write_text('active')
                if fault=='other-pr':
                    (central/'evidence-7.md').write_text('central');(worker/'evidence-7.md').write_text('worker')
                if fault=='guard-symlink':
                    path=central/'ESCALATE-1726';raw=path.read_bytes();path.unlink()
                    outside=Path(d)/'outside';outside.write_bytes(raw);path.symlink_to(outside)
                    with self.assertRaisesRegex(ValueError,'symlink retained owner hold'):sg.snapshot(central,'khalidWorks')
                    continue
                if fault not in ('worker','sidecar','other-pr'):
                    with self.assertRaises(ValueError):sr.validate_central_exception(central,first)
                self.exchange_pair(worker,central)
                row=sr.publish(worker,'ok','a'*64)
                self.assertEqual(row['status'],'deferred')
                self.assertFalse(sr.success(row,'a'*64))

    def test_deferred_delete_survives_restart_modified_local_and_unrelated_installs(self):
        for name in ('evidence-7.md', 'fixcount-7'):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as d:
                state=Path(d);(state/name).write_bytes(b'accepted')
                sg.install(state,record({name:b'accepted'}),sg.snapshot(state,'sknana'))
                (state/'working-7').write_text('active')
                # Changed local content cannot defeat central absence.
                (state/name).write_bytes(b'local changes')
                for i in range(3):
                    before=sg.snapshot(state,'sknana')
                    history=sg.transfer_receipt(state)
                    previous=dict(history['received_hashes'],**{n:history['received_hashes'].get(n) for n in history['pending_deletions']})
                    pull=sg.exchange(before,record({'guidance-8.md':b'other PR'}),previous)['pull']
                    sg.install(state,pull,before)
                    receipt=json.loads((state/'state-generation.json').read_text())
                    self.assertIn(name,receipt['pending_deletions'])
                    self.assertEqual(receipt['received_hashes'][name],sg.sha(b'accepted'))
                    self.assertEqual((state/name).read_bytes(),b'local changes')
                (state/'working-7').unlink()
                before=sg.snapshot(state,'sknana')
                pull=sg.exchange(before,record({}),receipt['received_hashes'])['pull']
                sg.install(state,pull,before)
                self.assertFalse((state/name).exists())
                if sg.two_way(name):
                    copies=list((state/'.state-conflicts').rglob(name))
                    self.assertIn(b'local changes',{p.read_bytes() for p in copies})
                receipt=json.loads((state/'state-generation.json').read_text())
                self.assertIsNone(receipt['received_hashes'][name])
                self.assertNotIn(name,receipt['pending_deletions'])
                # A restarted worker with stale bytes cannot resurrect a tombstone.
                (state/name).write_bytes(b'restored old worker copy')
                result=sg.exchange(sg.snapshot(state,'sknana'),record({}),receipt['received_hashes'])
                self.assertIn(name,result['pull']['deleted'])
                self.assertNotIn(name,result['push']['files'])

    def test_central_absence_wins_for_bootstrap_ordinary_records(self):
        for name in ('guidance-7.md','owner-scope-7','pr-lifecycle-7.json'):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as d:
                state=Path(d);(state/name).write_bytes(b'local only')
                before=sg.snapshot(state,'sknana');pull=sg.exchange(before,record({}))['pull']
                self.assertIn(name,pull['deleted'])
                sg.install(state,pull,before)
                self.assertFalse((state/name).exists())

    def test_central_replicas_converge_during_custody_preserving_losing_bytes(self):
        for marker in ('claimlock-7','working-7'):
            for name in ('guidance-7.md','guidance-used-7-11122100.md','lastclaim-7'):
                for central in (b'central policy',None):
                    with self.subTest(marker=marker,name=name,central=central),tempfile.TemporaryDirectory() as d:
                        state=Path(d);(state/marker).mkdir();(state/name).write_bytes(b'stale replica')
                        sg.install(state,record({name:b'stale replica'}),sg.snapshot(state,'sknana'))
                        # Reproduce the already-deferred landing receipt, including
                        # deletion intent. A restart must not perpetuate that veto.
                        receipt=sg.transfer_receipt(state);receipt['deferred']=[name]
                        (state/'state-generation.json').write_text(json.dumps(receipt))
                        before=sg.snapshot(state,'sknana')
                        incoming=sg.exchange(before,record({name:central} if central else {}),receipt['received_hashes'])
                        self.assertNotIn(name,incoming['push']['files'])
                        sg.install(state,incoming['pull'],before)
                        self.assertEqual((state/name).read_bytes() if (state/name).exists() else None,central)
                        self.assertTrue((state/marker).is_dir())
                        self.assertEqual(sg.transfer_receipt(state)['deferred'],[])
                        import base64
                        backups=[json.loads(p.read_text()) for p in (state/'.state-conflicts').rglob('*.json')]
                        self.assertIn(b'stale replica',{base64.b64decode(b['versions']['local'][name]['data']) for b in backups})
                        alert=json.loads(next(state.glob('ALERTS-state-record-*.json')).read_text())
                        self.assertEqual((alert['status'],alert['authority']),('resolved','khalidWorks'))
                        self.assertEqual(alert['authority_hashes'][name],sg.sha(central) if central else None)
                        # Repeat with a fresh receipt, keeping local custody intact.
                        before=sg.snapshot(state,'sknana')
                        sg.install(state,sg.exchange(before,record({name:central} if central else {}),sg.transfer_receipt(state)['received_hashes'])['pull'],before)
                        self.assertEqual(sg.transfer_receipt(state)['deferred'],[])

    def test_central_replica_backup_escape_and_destination_race_refuse(self):
        for deleting in (False,True):
            for fault in ('backup','alert','race'):
                with self.subTest(deleting=deleting,fault=fault),tempfile.TemporaryDirectory() as d:
                    state=Path(d)/'state';state.mkdir();outside=Path(d)/'outside';outside.mkdir()
                    name='guidance-7.md';(state/name).write_bytes(b'local')
                    before=sg.snapshot(state,'sknana')
                    incoming=sg.exchange(before,record({} if deleting else {name:b'central'}))['pull']
                    if fault=='backup':(state/'.state-conflicts').symlink_to(outside)
                    if fault=='alert':(state/('ALERTS-state-record-'+sg.sha(name.encode())+'.json')).symlink_to(outside/'alert')
                    if fault=='race':(state/name).write_bytes(b'concurrent')
                    with self.assertRaises(ValueError):sg.install(state,incoming,before)
                    self.assertEqual((state/name).read_bytes(),b'concurrent' if fault=='race' else b'local')
                    self.assertEqual(list(outside.iterdir()),[])

    def test_first_worker_publication_ack_prevents_resurrection_before_next_pull(self):
        with tempfile.TemporaryDirectory() as d:
            worker=Path(d)/'worker';central=Path(d)/'central'
            worker.mkdir();central.mkdir();(worker/'evidence-7.md').write_bytes(b'new worker evidence')
            local=sg.snapshot(worker,'sknana');remote=sg.snapshot(central);result=sg.exchange(local,remote)
            sg.install(worker,result['pull'],local)
            accepted=sg.install(central,result['push'],remote)
            path=Path(d)/'accepted.json';path.write_text(json.dumps(accepted));sr.record_peer(worker,path)
            (central/'evidence-7.md').unlink()
            previous=sg.transfer_receipt(worker)['received_hashes']
            next_exchange=sg.exchange(sg.snapshot(worker,'sknana'),sg.snapshot(central),previous)
            self.assertIn('evidence-7.md',next_exchange['pull']['deleted'])
            self.assertNotIn('evidence-7.md',next_exchange['push']['files'])

    def test_counter_conflicts_repeat_without_blocking_either_direction_or_choosing_max(self):
        for prior in ({},{'fixcount-7':'0'*64,'last-block-7':'0'*64}):
            with self.subTest(prior=prior),tempfile.TemporaryDirectory() as d:
                worker=Path(d)/'worker';central=Path(d)/'central'
                worker.mkdir();central.mkdir()
                for state,values in ((worker,{'fixcount-7':b'99','last-block-7':b'old epoch','last-block-8':b'new worker output'}),
                                     (central,{'fixcount-7':b'1','last-block-7':b'new epoch','guidance-8.md':b'central policy'})):
                    for name,raw in values.items():(state/name).write_bytes(raw)
                for _ in range(3):
                    local=sg.snapshot(worker,'sknana');remote=sg.snapshot(central,'khalidWorks')
                    result=sg.exchange(local,remote,prior)
                    self.assertEqual(set(result['pull']['record_conflicts']),{'fixcount-7','last-block-7'})
                    for state,key,before in ((worker,'pull',local),(central,'push',remote)):
                        sg.install(state,result[key],before)
                        self.assertEqual((state/'fixcount-7').read_bytes(),b'99' if state==worker else b'1')
                        self.assertEqual(set(sr.outstanding(state)[0]),{'fixcount-7','last-block-7'})
                        backups=list((state/'.state-conflicts').rglob('fixcount-7'))
                        self.assertEqual({p.read_bytes() for p in backups},{b'99',b'1'})
                        row=sr.publish(state,'ok','a'*64)
                        self.assertEqual(row['status'],'deferred')
                        self.assertFalse(sr.success(row,'a'*64))
                    self.assertEqual((worker/'guidance-8.md').read_bytes(),b'central policy')
                    self.assertEqual((central/'last-block-8').read_bytes(),b'new worker output')
                # The final exact pull now carries actual reviewed migration
                # covering both retained legacy counter byte hashes. All earlier
                # undecidable scalar conflicts remain unchanged and quarantined.
                from sup.tests.test_repair_counter_projection import reviewed_counter_manifest
                record = lambda values: reviewed_counter_manifest(central,worker,values)
                # An exact, explicit central repair acknowledges this epoch.
                sg.install(worker,record({'fixcount-7':b'1','last-block-7':b'new epoch'}),sg.snapshot(worker,'sknana'),exact_pr=7)
                local=sg.snapshot(worker,'sknana');remote=sg.snapshot(central)
                result=sg.exchange(local,remote)
                sg.install(worker,result['pull'],local);sg.install(central,result['push'],remote)
                self.assertEqual(sr.outstanding(worker)[0],[])
                self.assertEqual(sr.outstanding(central)[0],[])

    def test_quarantine_receipt_cannot_certify_recovery_and_equality_resolves_only_matching_pair(self):
        with tempfile.TemporaryDirectory() as d:
            f=fixture.EvidenceCustodySync();worker,central=f.fixture(Path(d))
            (central/'claimlock-1726/holder').unlink()
            local,remote,result=f.reconcile(worker,central,{})
            for state,key,before in ((worker,'pull',local),(central,'push',remote)):
                sg.install(state,result[key],before)
                first=sr.publish(state,'ok','a'*64)
                second=sr.publish(state,'ok','a'*64)
                self.assertNotEqual(first['attempt'],second['attempt'])
                self.assertEqual(first['status'],'deferred')
                self.assertEqual(first['transport'],'complete')
                self.assertFalse(first['converged'])
                self.assertEqual(first['unresolved_prs'],['1726'])
                self.assertFalse(sr.success(first,'a'*64))
                self.assertTrue(sr.transported(first,'a'*64))
                self.assertIn('expected_hashes',first['installation'])
                self.assertIn('installed_hashes',first['installation'])
                self.assertEqual(first['installation']['expected_hashes']['evidence-1726.md'],remote['files']['evidence-1726.md']['sha256'])
                self.assertEqual(first['installation']['installed_hashes']['evidence-1726.md'],before['files']['evidence-1726.md']['sha256'])
            # Exact repair uses explicit central authority; no mtime winner.
            authority={n:remote['files'][n] for n in sg.evidence_names('1726')}
            incoming=dict(version=1,files=authority)
            sg.install(worker,incoming,sg.snapshot(worker,'sknana'),exact_pr=1726)
            local=sg.snapshot(worker,'sknana');remote=sg.snapshot(central)
            equal=sg.exchange(local,remote)
            for state,key,before in ((worker,'pull',local),(central,'push',remote)):
                sg.install(state,equal[key],before)
                self.assertEqual(sr.outstanding(state)[0],[])
                self.assertTrue(sr.success(sr.publish(state,'ok','a'*64),'a'*64))
                self.assertEqual(json.loads((state/'ALERTS-state-evidence-1726.json').read_text())['status'],'resolved')

    def held_exchange(self,root):
        f=fixture.EvidenceCustodySync();worker,central=f.fixture(root)
        (central/'claimlock-1726/holder').unlink()
        # Both sides have complete pairs, with an explicit central owner hold.
        (worker/'evidence-1726.md.identity.json').write_text('{"worker":"held"}')
        (central/'ESCALATE-1726.owner-hold').write_text('owner hold; do not resume')
        self.exchange_pair(worker,central)
        return worker,central

    def exchange_pair(self,worker,central):
        local=sg.snapshot(worker,'sknana');remote=sg.snapshot(central,'khalidWorks')
        result=sg.exchange(local,remote)
        sg.install(worker,result['pull'],local)
        accepted=sg.install(central,result['push'],remote)
        path=worker/'.peer.json';path.write_text(json.dumps(accepted));sr.record_peer(worker,path)

    def test_expected_hold_is_durable_exact_and_landing_eligible_without_convergence(self):
        with tempfile.TemporaryDirectory() as d:
            worker,central=self.held_exchange(Path(d))
            first=sr.publish(worker,'ok','a'*64)
            self.assertEqual(first['status'],'expected-quarantine')
            self.assertFalse(first['converged'])
            self.assertTrue(sr.success(first,'a'*64))
            self.assertTrue(sr.transported(first,'a'*64))
            self.assertFalse(sr.success(first,'a'*64,first['pr_revisions']['1726'],1726))
            sr.validate_central_exception(central,first)
            for _ in range(3):
                self.exchange_pair(worker,central)
                row=sr.publish(worker,'ok','a'*64)
                self.assertEqual(row['expected_quarantines'],first['expected_quarantines'])
                self.assertTrue(sr.success(row,'a'*64))
                sr.validate_central_exception(central,row)
            # Real landing consumer clears its fence only for this scoped receipt.
            self.check_landing(row,True)
            for fault in ('new-name','changed-worker','changed-central','no-ack','no-pin','exact'):
                with self.subTest(fault=fault):
                    bad=json.loads(json.dumps(row))
                    if fault=='new-name':bad['deferred_names'].append('fixcount-8')
                    if fault=='changed-worker':bad['observed_hashes']['evidence-1726.md']='f'*64
                    if fault=='changed-central':bad['installation']['peer']['installed_hashes']['evidence-1726.md']='f'*64
                    if fault=='no-ack':bad['installation'].pop('peer')
                    if fault=='no-pin':bad.pop('expected_quarantines')
                    if fault=='exact':bad['status']='deferred'
                    self.check_landing(bad,False)

    def check_landing(self,row,accepted):
        from sup.tests.test_round6_sync_landing import SyncLanding
        from sup.tests.test_landing import land
        case=SyncLanding();case.setUp()
        try:
            identity,_=case.prepare_wait();case.write_result(row)
            if accepted:
                self.assertEqual(land.wait_sync(case.deployment,identity,case.sync,.1),row)
            else:
                with self.assertRaisesRegex(ValueError,'CRIT'):land.wait_sync(case.deployment,identity,case.sync,.1)
            self.assertEqual((case.deployment/'sync-required.json').exists(),not accepted)
        finally:case.doCleanups()

    def test_expected_hold_never_reapproves_changed_pairs_revocation_or_new_divergence(self):
        for fault in ('worker','central','hold','revoked','claim','new-conflict','drift'):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as d:
                worker,central=self.held_exchange(Path(d))
                old=sr.publish(worker,'ok','a'*64)
                self.assertTrue(sr.success(old,'a'*64))
                if fault=='worker':(worker/'evidence-1726.md').write_text('new worker version')
                if fault=='central':(central/'evidence-1726.md').write_text('new central version')
                if fault=='hold':(central/'ESCALATE-1726.owner-hold').write_text('changed owner hold')
                if fault=='revoked':(central/'ESCALATE-1726.owner-hold').unlink()
                if fault=='claim':(central/'claimlock-1726/holder').write_text('khalidWorks 123')
                if fault=='new-conflict':
                    (central/'fixcount-8').write_text('1');(worker/'fixcount-8').write_text('99')
                if fault=='drift':(worker/'guidance-1727.md').write_text('unaccepted edit')
                if fault not in ('worker','drift'):
                    with self.assertRaises(ValueError):sr.validate_central_exception(central,old)
                if fault!='drift':self.exchange_pair(worker,central)
                row=sr.publish(worker,'ok','a'*64)
                self.assertEqual(row['status'],'deferred')
                self.assertFalse(sr.success(row,'a'*64))
                self.check_landing(row,False)

    def test_stale_conflict_cannot_repin_and_central_delivery_rechecks_late_drift(self):
        with tempfile.TemporaryDirectory() as d:
            worker,central=self.held_exchange(Path(d))
            old=sr.publish(worker,'ok','a'*64)
            original=old['expected_quarantines']['1726']
            (worker/'evidence-1726.md').write_text('different worker bytes')
            local=sg.snapshot(worker,'sknana');remote=sg.snapshot(central,'khalidWorks')
            # Replayed pre-pin central metadata cannot replace a durable pin.
            remote['custody']['1726'].pop('expected_quarantine')
            incoming=sg.exchange(local,remote)
            sg.install(worker,incoming['pull'],local)
            sg.install(central,incoming['push'],sg.snapshot(central,'khalidWorks'))
            for state in (worker,central):
                alert=json.loads((state/'ALERTS-state-evidence-1726.json').read_text())
                self.assertEqual(alert['expected_quarantine'],original)
                self.assertFalse(alert['expected_active'])
            self.exchange_pair(worker,central)
            self.assertFalse(sr.success(sr.publish(worker,'ok','a'*64),'a'*64))
        with tempfile.TemporaryDirectory() as d:
            worker,central=self.held_exchange(Path(d))
            old=sr.publish(worker,'ok','a'*64)
            (central/'guidance-1727.md').write_text('late central edit')
            with self.assertRaisesRegex(ValueError,'unexpected central divergence'):sr.validate_central_exception(central,old)

    def test_owner_hold_and_modified_deletion_backup_symlinks_refuse(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);worker,central=fixture.EvidenceCustodySync().fixture(root)
            outside=root/'outside';outside.mkdir()
            (central/'ESCALATE-1726.owner-hold').symlink_to(outside/'hold')
            with self.assertRaisesRegex(ValueError,'symlink owner hold'):sg.snapshot(central)
            (worker/'fixcount-7').write_text('99')
            (worker/'.state-conflicts').symlink_to(outside)
            before=sg.snapshot(worker,'sknana')
            incoming=sg.exchange(before,record({}),{'fixcount-7':sg.sha(b'1')})['pull']
            with self.assertRaisesRegex(ValueError,'symlink conflict backup'):sg.install(worker,incoming,before)
            self.assertEqual((worker/'fixcount-7').read_text(),'99')
            self.assertEqual(list(outside.iterdir()),[])

    def test_equal_observation_does_not_resolve_raced_pair(self):
        with tempfile.TemporaryDirectory() as d:
            f=fixture.EvidenceCustodySync();worker,central=f.fixture(Path(d))
            (central/'claimlock-1726/holder').unlink()
            local,remote,result=f.reconcile(worker,central,{})
            sg.install(central,result['push'],remote)
            # Fake equality observation of old bytes must not clear newer bytes.
            before=sg.snapshot(central)
            incoming=dict(version=1,files={},equal_hashes={n:r['sha256'] for n,r in before['files'].items()})
            (central/'evidence-1726.md').write_text('new concurrent evidence')
            sg.install(central,incoming,before)
            self.assertIn('evidence-1726.md',sr.outstanding(central)[0])

    def test_remote_only_deferral_is_part_of_worker_success_contract(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);sg.install(state,record({}),sg.snapshot(state,'sknana'))
            peer=state/'.peer.json'
            peer.write_text(json.dumps(dict(reconciliation=dict(attempt='a'*32,deferred=['guidance-7.md'],expected_hashes={'guidance-7.md':'a'*64},installed_hashes={'guidance-7.md':None}))))
            sr.record_peer(state,peer)
            row=sr.publish(state,'ok','a'*64)
            self.assertEqual(row['status'],'deferred')
            self.assertEqual(row['deferred_names'],['guidance-7.md'])
            self.assertFalse(sr.success(row,'a'*64))
            self.assertEqual(row['installation']['peer']['installed_hashes']['guidance-7.md'],None)

    def test_publication_rechecks_authority_changed_since_install(self):
        for name in ('evidence-7.md','guidance-7.md','fixcount-7','pr-lifecycle-7.json'):
            with self.subTest(name=name),tempfile.TemporaryDirectory() as d:
                state=Path(d);sg.install(state,record({name:b'accepted authority'}),sg.snapshot(state,'sknana'))
                (state/name).write_bytes(b'changed after installation')
                row=sr.publish(state,'ok','a'*64)
                self.assertEqual(row['status'],'deferred')
                self.assertIn(name,row['deferred_names'])
                self.assertFalse(sr.success(row,'a'*64))
                self.assertEqual(row['installation']['expected_hashes'][name],sg.sha(b'accepted authority'))
                self.assertEqual(row['observed_hashes'][name],sg.sha(b'changed after installation'))

    def test_new_authority_after_install_cannot_certify_convergence(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);sg.install(state,record({}),sg.snapshot(state,'sknana'))
            (state/'evidence-7.md').write_bytes(b'not yet delivered')
            row=sr.publish(state,'ok','a'*64)
            self.assertEqual(row['status'],'deferred')
            self.assertEqual(row['deferred_names'],['evidence-7.md'])

    def test_exact_repair_supersedes_older_peer_hashes_for_its_authority(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);sg.install(state,record({'evidence-7.md':b'old'}),sg.snapshot(state,'sknana'))
            peer=state/'.peer.json'
            digest=sg.sha(b'old')
            peer.write_text(json.dumps(dict(reconciliation=dict(attempt='a'*32,deferred=[],expected_hashes={'evidence-7.md':digest},installed_hashes={'evidence-7.md':digest}))))
            sr.record_peer(state,peer)
            sg.install(state,record({'evidence-7.md':b'new central authority'}),sg.snapshot(state,'sknana'),exact_pr=7)
            row=sr.publish(state,'ok','a'*64)
            self.assertEqual(row['status'],'ok')
            self.assertEqual(row['installation']['peer']['expected_hashes']['evidence-7.md'],sg.sha(b'new central authority'))

    def test_exact_unrelated_pr_remains_usable_but_generic_landing_stays_fenced(self):
        row=dict(version=1,status='ok',observed=1000,code_generation='a'*64,state_revision='b'*64,
                 deferred_names=['evidence-1726.md'],pr_revisions={'8':'c'*64,'1726':'d'*64})
        self.assertFalse(sr.success(row,'a'*64,now=1000))
        self.assertFalse(sr.success(row,'a'*64,'d'*64,1726,now=1000))
        self.assertTrue(sr.success(row,'a'*64,'c'*64,8,now=1000))

    def test_new_receipt_and_quarantine_paths_refuse_symlink_escapes(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);state=root/'state';state.mkdir();outside=root/'outside';outside.mkdir()
            (state/'state-generation.json').symlink_to(outside/'receipt')
            with self.assertRaisesRegex(ValueError,'symlink state receipt'):sg.transfer_receipt(state)
            (state/'state-generation.json').unlink()
            (state/'ALERTS-state-record-bad.json').symlink_to(outside/'alert')
            with self.assertRaisesRegex(ValueError,'symlink conflict alert'):sr.outstanding(state)
            (state/'ALERTS-state-record-bad.json').unlink()
            (state/'evidence-7.md').symlink_to(outside/'evidence')
            with self.assertRaisesRegex(ValueError,'symlink state equality'):
                sg.install(state,dict(record({}),equal_hashes={'evidence-7.md':None}),sg.snapshot(state,'sknana'))
            (state/'evidence-7.md').unlink()
            (state/'.state-conflicts').symlink_to(outside)
            result=sg.exchange(record({'fixcount-7':b'9'}),record({'fixcount-7':b'1'}))
            with self.assertRaisesRegex(ValueError,'symlink conflict backup'):sg.install(state,result['pull'],sg.snapshot(state))
            self.assertEqual(list(outside.iterdir()),[])

    def test_cli_retries_a_deferred_deletion_without_any_previous_hash(self):
        import sys
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);(state/'evidence-7.md').write_bytes(b'local evidence')
            (state/'working-7').touch()
            sg.install(state,dict(record({}),deleted=['evidence-7.md']),sg.snapshot(state,'sknana'))
            (state/'working-7').unlink()
            p=subprocess.run([sys.executable,'-B',str(Path(sg.__file__)),'exchange',str(state),'sknana'],
                             input=json.dumps(record({})),capture_output=True,text=True,check=True)
            incoming=json.loads(p.stdout)['pull']
            self.assertIn('evidence-7.md',incoming['deleted'])
            sg.install(state,incoming,sg.snapshot(state,'sknana'))
            self.assertFalse((state/'evidence-7.md').exists())

    def test_cli_migrates_old_forgotten_deletion_without_resurrecting_evidence(self):
        import sys
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);(state/'evidence-7.md').write_bytes(b'old worker replica')
            (state/'state-generation.json').write_text(json.dumps(dict(version=1,received_hashes={},deferred=['evidence-7.md'])))
            p=subprocess.run([sys.executable,'-B',str(Path(sg.__file__)),'exchange',str(state),'sknana'],
                             input=json.dumps(record({})),capture_output=True,text=True,check=True)
            incoming=json.loads(p.stdout)
            self.assertEqual(incoming['pull']['deleted'],['evidence-7.md'])
            self.assertEqual(incoming['push']['files'],{})
            sg.install(state,incoming['pull'],sg.snapshot(state,'sknana'))
            self.assertFalse((state/'evidence-7.md').exists())


class ShellConvergence(unittest.TestCase):
    def test_repeated_counter_conflicts_keep_unrelated_bidirectional_exchange_usable(self):
        with tempfile.TemporaryDirectory() as d:
            root,script,env=fixture.ShellSync().fixture(d)
            worker=root/'local/baloot-autopilot3/baloot-state'
            central=root/'remote/baloot-autopilot3/baloot-state'
            for state,data in ((worker,b'99'),(central,b'1')):
                (state/'fixcount-7').write_bytes(data);(state/'last-block-7').write_bytes(data)
            (central/'guidance-8.md').write_bytes(b'central authority')
            (worker/'last-block-8').write_bytes(b'worker output')
            p=subprocess.run(['bash','-c',script+'\nrun_handler ap3-sync || exit $?\nrun_handler ap3-sync'],
                             env=env,capture_output=True,text=True,timeout=30)
            self.assertEqual(p.returncode,0,p.stdout+p.stderr)
            self.assertNotIn('SYNC-VERIFY OK',p.stdout)
            for state,own in ((worker,b'99'),(central,b'1')):
                self.assertEqual((state/'fixcount-7').read_bytes(),own)
                row=json.loads((state/'sync-result.json').read_text())
                self.assertEqual(row['status'],'deferred')
                self.assertEqual(row['unresolved_prs'],['7'])
            self.assertEqual((worker/'guidance-8.md').read_bytes(),b'central authority')
            self.assertEqual((central/'last-block-8').read_bytes(),b'worker output')

    def test_remote_custody_deferral_is_acknowledged_before_receipt_publication(self):
        with tempfile.TemporaryDirectory() as d:
            root,script,env=fixture.ShellSync().fixture(d)
            worker=root/'local/baloot-autopilot3/baloot-state'
            central=root/'remote/baloot-autopilot3/baloot-state'
            (worker/'last-block-7').write_bytes(b'worker output')
            (central/'working-7').touch()
            p=subprocess.run(['bash','-c',script+'\nrun_handler ap3-sync'],env=env,
                             capture_output=True,text=True,timeout=20)
            self.assertEqual(p.returncode,0,p.stdout+p.stderr)
            row=json.loads((worker/'sync-result.json').read_text())
            self.assertEqual(row['status'],'deferred')
            self.assertEqual(row['installation']['peer']['deferred'],['last-block-7'])
            self.assertIsNone(row['installation']['peer']['installed_hashes']['last-block-7'])
            self.assertFalse((central/'last-block-7').exists())
            self.assertNotIn('SYNC-VERIFY OK',p.stdout)


class WatchdogQuarantine(unittest.TestCase):
    def test_persistent_quarantine_survives_generic_receipt_until_verified_equality(self):
        from sup.tests.test_audit8_b3_watchdog import Watchdog
        f=Watchdog();f.setUp()
        try:
            alert=f.state/'ALERTS-state-evidence-1726.json'
            alert.write_text(json.dumps(dict(version=1,pr=1726,status='quarantined')))
            import time
            (f.state/'sync-result.json').write_text(json.dumps(dict(version=1,status='ok',observed=time.time(),code_generation='a'*64,state_revision='b'*64)))
            self.assertIn('sync-quarantine',f.run_watchdog()['alerts'])
            alert.write_text(json.dumps(dict(version=1,pr=1726,status='resolved')))
            self.assertNotIn('sync-quarantine',f.run_watchdog()['alerts'])
        finally:f.doCleanups()


if __name__=='__main__':unittest.main()
