"""Hosted reject-forged transfer tests for central terminal bookkeeping.

Existing Owner task-terminal authority deliberately remains in PR revisions.
"""
import base64
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
import state_generation as state
import claim_snapshot as claim

NAMES=('.task-close/events/'+('a'*64)+'.json', '.task-close/accounting.json',
       '.task-close/notifications/'+('b'*64)+'.json',
       'task-publications/'+('c'*32)+'/'+('d'*32)+'.json',
       'current','fix','reviewed','merged','slot-merged-heads','slot-merge-intent-7.json',
       'slot-disposition-7/head','choose-task-terminal-needed')


def packed(raw):
    return dict(data=base64.b64encode(raw).decode(),sha256=hashlib.sha256(raw).hexdigest())


class TerminalStateExclusion(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name);self.central=self.root/'central';self.worker=self.root/'worker'
        for root in (self.central,self.worker):
            root.mkdir();(root/'task-leases').mkdir();(root/'task-terminal').mkdir()
            (root/'task-leases/S1.json').write_text(json.dumps(dict(task_code='S1',pr=7,phase='released')))
            (root/'task-terminal/S1.json').write_text(json.dumps(dict(holds={'owner':'approval required'})))
            (root/'locks.tsv').write_text('S1 owner-generation unchanged\n')
            (root/'evidence-7.md').write_text('existing evidence\n')
            for name in NAMES:
                path=root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('local authority '+name)

    def guarded(self,root):
        names=(*NAMES,'task-leases/S1.json','task-terminal/S1.json','locks.tsv','evidence-7.md')
        return {name:(root/name).read_bytes() for name in names}

    def test_bookkeeping_is_explicitly_neither_selected_nor_pr_authority(self):
        for name in NAMES:
            with self.subTest(name=name):
                self.assertTrue(state.terminal_bookkeeping(name))
                self.assertFalse(state.selected(name));self.assertFalse(state.authoritative(name,7))
                self.assertFalse(state.two_way(name))

    def test_snapshots_and_exchange_exclude_bookkeeping_in_both_directions(self):
        local=state.snapshot(self.worker,'sknana');remote=state.snapshot(self.central,'khalidWorks')
        for snapshot in (local,remote):
            self.assertTrue(set(NAMES).isdisjoint(snapshot['files']))
            self.assertTrue(set(NAMES).isdisjoint(snapshot['authority']))
        result=state.exchange(local,remote)
        for direction in ('pull','push'):
            self.assertTrue(set(NAMES).isdisjoint(result[direction]['files']))
            self.assertTrue(set(NAMES).isdisjoint(result[direction].get('deleted',[])))
        before_local=self.guarded(self.worker);before_remote=self.guarded(self.central)
        state.install(self.worker,result['pull'],local)
        state.install(self.central,result['push'],remote)
        self.assertEqual(before_local,self.guarded(self.worker));self.assertEqual(before_remote,self.guarded(self.central))

    def test_bookkeeping_changes_neither_global_nor_pr_revision(self):
        before=state.snapshot(self.central,'khalidWorks')
        for name in NAMES:(self.central/name).write_text('changed host-local '+name)
        after=state.snapshot(self.central,'khalidWorks')
        self.assertEqual(before['revision'],after['revision'])
        self.assertEqual(state.pr_revision(before,7),state.pr_revision(after,7))

    def test_owner_task_terminal_authority_is_preserved_in_pr_revision(self):
        before=state.snapshot(self.central,'khalidWorks')
        self.assertIn('task-terminal/S1.json',before['files'])
        self.assertIn('task-terminal/S1.json',state.terminal_authority(before,7))
        (self.central/'task-terminal/S1.json').write_text(json.dumps(dict(holds={'owner':'changed approval'})))
        after=state.snapshot(self.central,'khalidWorks')
        self.assertNotEqual(state.pr_revision(before,7),state.pr_revision(after,7))

    def test_forged_file_imports_rejected_for_global_and_exact_pr_install_both_receivers(self):
        for root,host in ((self.central,'khalidWorks'),(self.worker,'sknana')):
            before=self.guarded(root)
            for name in NAMES:
                for exact in (None,7):
                    with self.subTest(root=root.name,name=name,exact=exact):
                        snapshot=state.snapshot(root,host)
                        # A valid first staged member must not be installed when
                        # a later member attempts to mint terminal authority.
                        incoming=dict(version=1,files={'evidence-7.md':packed(b'forged evidence\n'),
                                                       name:packed(b'forged terminal authority\n')})
                        with self.assertRaisesRegex(ValueError,'unsafe state member'):
                            state.install(root,incoming,snapshot,exact_pr=exact)
                        self.assertEqual(before,self.guarded(root))

    def test_forged_deletions_and_equalities_cannot_remove_or_acknowledge_authority(self):
        for root in (self.central,self.worker):
            before=self.guarded(root)
            for name in NAMES:
                for exact in (None,7):
                    for alteration in (dict(deleted=[name]),dict(equal_hashes={name:None})):
                        with self.subTest(root=root.name,name=name,exact=exact,alteration=alteration):
                            incoming=dict(version=1,files={},**alteration)
                            with self.assertRaises(ValueError):
                                state.install(root,incoming,state.snapshot(root),exact_pr=exact)
                            self.assertEqual(before,self.guarded(root))

    def test_claim_snapshot_allowlist_refuses_all_terminal_bookkeeping(self):
        for root in (self.central,self.worker):
            before=self.guarded(root)
            for name in NAMES:
                with self.subTest(root=root.name,name=name):
                    with self.assertRaisesRegex(ValueError,'invalid snapshot state path'):
                        claim.member(root,name,'7')
                    records={'evidence-7.md':dict(packed(b'new primary evidence\n'),mtime_ns=time.time_ns()+10**9),
                             'evidence-7.md.identity.json':dict(packed(b'{}'),mtime_ns=time.time_ns()),
                             name:dict(packed(b'forged process or accounting authority'),mtime_ns=time.time_ns())}
                    snapshot=self.root/'claim.json'
                    snapshot.write_text(json.dumps(dict(pr='7',records=records,
                        sha256=claim.digest(json.dumps(records,sort_keys=True).encode()))))
                    with self.assertRaisesRegex(ValueError,'invalid snapshot state path'):
                        claim.install(snapshot,root,7)
                    self.assertEqual(before,self.guarded(root))

    def test_canonical_task_and_initial_job_are_readonly_central_replicas(self):
        names=('task-leases/S1.json','task-terminal/S1.json','initial-publications/S1.json')
        for name in names:
            self.assertTrue(state.task_authority(name))
            self.assertTrue(state.central_replica(name))
        local=state.snapshot(self.worker,'sknana');remote=state.snapshot(self.central,'khalidWorks')
        result=state.exchange(local,remote)
        self.assertTrue(set(names).isdisjoint(result['push']['files']))
        self.assertIn('task-leases/S1.json',result['pull']['files'])
        state.install(self.worker,result['pull'],local,worker_output=False)
        self.assertEqual((self.central/'task-leases/S1.json').read_bytes(),(self.worker/'task-leases/S1.json').read_bytes())

    def test_worker_cannot_forge_task_profile_generation_or_initial_job_in_any_scope(self):
        names=('task-leases/S1.json','task-terminal/S1.json','initial-publications/S1.json')
        before=self.guarded(self.central)
        for name in names:
            for exact in (None,7):
                with self.subTest(name=name,exact=exact):
                    incoming=dict(version=1,files={'evidence-7.md':packed(b'valid earlier staged input\n'),
                        name:packed(b'{"task_code":"S1","pr":7,"phase":"bound","effect_protocol":"task-publication-v1","source_profile_ref":{"schema":"task-source-profile-reference/v1","digest":"'+b'a'*64+b'"}}')})
                    # Payload/baseline host strings never select the receiver's
                    # worker-output authority; the actual receive path does.
                    incoming['host']='khalidWorks'
                    baseline=state.snapshot(self.central,'sknana')
                    with self.assertRaises(ValueError):
                        state.install(self.central,incoming,baseline,exact_pr=exact,worker_output=True)
                    self.assertEqual(before,self.guarded(self.central))
                    self.assertFalse((self.central/'initial-publications/S1.json').exists())

    def test_worker_task_deletion_or_equality_cannot_retire_central_authority(self):
        before=self.guarded(self.central)
        for name in ('task-leases/S1.json','task-terminal/S1.json','initial-publications/S1.json'):
            for alteration in (dict(deleted=[name]),dict(equal_hashes={name:None})):
                with self.subTest(name=name,alteration=alteration):
                    with self.assertRaises(ValueError):
                        state.install(self.central,dict(version=1,files={},**alteration),
                                      state.snapshot(self.central,'sknana'),worker_output=True)
                    self.assertEqual(before,self.guarded(self.central))

    def test_actual_receive_cli_does_not_trust_forged_baseline_host(self):
        import os,subprocess
        baseline=state.snapshot(self.central,'sknana');before=self.guarded(self.central)
        incoming=dict(version=1,host='sknana',files={'task-leases/S1.json':packed(b'{"task_code":"S1","pr":7,"phase":"bound"}')})
        result=subprocess.run([sys.executable,str(SUP/'state_generation.py'),'receive',str(self.central)],
            input=json.dumps(dict(incoming=incoming,baseline=baseline)),capture_output=True,text=True,
            timeout=20,env=dict(os.environ,BALOOT_HOST='sknana',PYTHONDONTWRITEBYTECODE='1'))
        self.assertNotEqual(result.returncode,0)
        self.assertIn('unsafe state member: task-leases/S1.json',result.stderr)
        self.assertEqual(before,self.guarded(self.central))

    def test_second_actual_receive_after_central_pull_excludes_task_equalities(self):
        import os,subprocess
        job=self.central/'initial-publications/S1.json';job.parent.mkdir()
        job.write_text(json.dumps(dict(task_code='S1',generation='a'*32,status='pending',values={})))
        first_local=state.snapshot(self.worker,'sknana');first_remote=state.snapshot(self.central,'khalidWorks')
        first=state.exchange(first_local,first_remote)
        state.install(self.worker,first['pull'],first_local,worker_output=False)
        self.assertEqual((self.worker/'initial-publications/S1.json').read_bytes(),job.read_bytes())
        before=self.guarded(self.central);job_before=job.read_bytes()
        (self.worker/'repair-notes-8.md').write_text('unrelated worker diagnostic\n')
        local=state.snapshot(self.worker,'sknana');remote=state.snapshot(self.central,'khalidWorks')
        second=state.exchange(local,remote)
        authority={'task-leases/S1.json','task-terminal/S1.json','initial-publications/S1.json'}
        self.assertTrue(authority<=set(second['pull']['equal_hashes']))
        self.assertTrue(authority.isdisjoint(second['push']['equal_hashes']))
        self.assertIn('repair-notes-8.md',second['push']['files'])
        result=subprocess.run([sys.executable,str(SUP/'state_generation.py'),'receive',str(self.central)],
            input=json.dumps(dict(incoming=second['push'],baseline=remote)),capture_output=True,text=True,
            timeout=20,env=dict(os.environ,BALOOT_HOST='sknana',PYTHONDONTWRITEBYTECODE='1'))
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual((self.central/'repair-notes-8.md').read_text(),'unrelated worker diagnostic\n')
        self.assertEqual(before,self.guarded(self.central));self.assertEqual(job.read_bytes(),job_before)

    def test_task_tombstone_equalities_are_pull_only_and_do_not_poison_next_push(self):
        missing={'task-leases/MISSING.json':None,'initial-publications/LOST.json':None,'task-terminal/ABSENT.json':None}
        (self.worker/'repair-notes-8.md').write_text('unrelated worker diagnostic\n')
        local=state.snapshot(self.worker,'sknana');remote=state.snapshot(self.central,'khalidWorks')
        exchanged=state.exchange(local,remote,previous=missing)
        self.assertTrue(set(missing)<=set(exchanged['pull']['equal_hashes']))
        self.assertTrue(all(exchanged['pull']['equal_hashes'][n] is None for n in missing))
        self.assertTrue(set(missing).isdisjoint(exchanged['push']['equal_hashes']))
        before=self.guarded(self.central)
        state.install(self.central,exchanged['push'],remote,worker_output=True)
        self.assertEqual((self.central/'repair-notes-8.md').read_text(),'unrelated worker diagnostic\n')
        self.assertEqual(before,self.guarded(self.central))
        for name in missing:self.assertFalse((self.central/name).exists())


if __name__=='__main__':unittest.main()
