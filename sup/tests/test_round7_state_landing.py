"""Runtime STATE routing, quarantine, and supervisor recovery regressions."""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from sup.tests import test_landing as fixture
from sup.tests import test_round6_sync_landing as r6
import state_generation as state
from sync_result import success
land=fixture.land


class StateRouting(unittest.TestCase):
    def test_runtime_alias_is_attested_and_only_members_are_checked(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);runtime=root/'ap3-landed/runtime';runtime.mkdir(parents=True)
            for name in ('baloot-state','baloot-runs'):(runtime/name).mkdir()
            current=root/'ap3-landed/current';current.mkdir()
            (current/'baloot-state').symlink_to(runtime/'baloot-state')
            pilot=root/'baloot-autopilot3';pilot.symlink_to(current)
            target=pilot/'baloot-state'
            env=dict(AP3_LANDED_GENERATION='a'*64,BALOOT_STATE=str(runtime/'baloot-state'),AP3_DEPLOYMENT=str(root/'ap3-landed'))
            with patch.dict(os.environ,env):
                before=state.snapshot(target)
                row=dict(data=base64.b64encode(b'authority').decode(),sha256=state.sha(b'authority'))
                incoming=dict(version=1,files={'guidance-7.md':row})
                state.install(target,incoming,before)
                self.assertEqual((runtime/'baloot-state/guidance-7.md').read_bytes(),b'authority')
                foreign=root/'foreign';foreign.mkdir()
                with self.assertRaisesRegex(ValueError,'reviewed runtime'):state.install(foreign,incoming,before)
                # Resolve only the root: no descendant link is accepted, even if
                # it points back inside state. Escape and backup attacks refuse.
                for name in ('nested','.state-conflicts','inside-link'):
                    link=runtime/'baloot-state'/name;link.symlink_to(runtime/'baloot-state' if name=='inside-link' else foreign)
                    try:
                        with self.assertRaisesRegex(ValueError,'symlink'):
                            state.checked_member(runtime/'baloot-state',link/'record','conflict backup')
                    finally:link.unlink()
                link=runtime/'baloot-state/guidance-8.md';link.symlink_to(foreign/'escape')
                with self.assertRaisesRegex(ValueError,'symlink state destination'):
                    state.install(target,dict(version=1,files={'guidance-8.md':row}),state.snapshot(target))
                self.assertFalse((foreign/'escape').exists())

    def test_routed_snapshot_uses_reviewed_runtime_run_sibling(self):
        from sup.tests.test_fix4_a_sync import EvidenceCustodySync
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);worker,central=EvidenceCustodySync().fixture(root)
            deploy=root/'ap3-landed';deploy.mkdir();(root/'remote').rename(deploy/'runtime')
            expected=deploy/'runtime/baloot-state'
            pilot=root/'baloot-autopilot3';pilot.symlink_to(deploy/'runtime')
            with patch.dict(os.environ,dict(AP3_LANDED_GENERATION='a'*64,AP3_DEPLOYMENT=str(deploy),BALOOT_STATE=str(expected))):
                record=state.snapshot(pilot/'baloot-state','khalidWorks')
                self.assertEqual(record['custody']['1726']['producer']['run'],'prep6.k1kB')
                self.assertEqual(record['custody']['1726']['producer']['host'],'khalidWorks')

    def test_physical_root_and_nested_symlinks_refuse_without_attestation(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{},clear=True):
            root=Path(d);real=root/'state';real.mkdir();alias=root/'alias';alias.symlink_to(real)
            with self.assertRaisesRegex(ValueError,'outside reviewed runtime'):state.snapshot(alias)

    def test_conflict_backup_escape_refuses_in_real_install(self):
        from sup.tests.test_fix4_a_sync import EvidenceCustodySync
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);f=EvidenceCustodySync();worker,central=f.fixture(root)
            local,remote,exchange=f.reconcile(worker,central,{})
            outside=root/'outside';outside.mkdir()
            (central/'.state-conflicts').symlink_to(outside)
            with self.assertRaisesRegex(ValueError,'symlink conflict backup'):
                state.install(central,exchange['push'],remote)
            self.assertEqual(list(outside.iterdir()),[])

    def test_shell_landed_entry_errors_for_checkout_target(self):
        r=subprocess.run([sys.executable,'-B',str(fixture.SUP/'landed_entry.py'),str(fixture.SUP/'unhold.sh')],capture_output=True,text=True)
        self.assertNotEqual(r.returncode,0);self.assertIn('did not enter a generation',r.stderr)

    def test_clock_skew_is_bounded_and_freshness_does_not_compare_host_clocks(self):
        row=dict(version=1,status='ok',code_generation='a'*64,state_revision='b'*64)
        for skew in (-720,120):self.assertTrue(success(dict(row,observed=1000+skew),'a'*64,now=1000))
        for skew in (-721,121):self.assertFalse(success(dict(row,observed=1000+skew),'a'*64,now=1000))


class CandidateHelpers(unittest.TestCase):
    def test_shell_helper_regressions_execute_candidate_source(self):
        import shutil
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'sup').mkdir()
            for name in ('block-sig.py','guidance-check.py'):
                shutil.copy2(fixture.SUP/name,root/'sup'/name)
            (root/'sup/prep').mkdir()
            shutil.copy2(fixture.SUP/'prep/publication.sh',root/'sup/prep/publication.sh')
            env=dict(os.environ,PILOT_TREE=str(root))
            for script,helper in (('test-block-sig.sh','sup/block-sig.py'),('test-guidance-check.sh','sup/guidance-check.py'),('test-gpush.sh','sup/prep/publication.sh')):
                argv=['bash',str(fixture.SUP/script)]
                r=subprocess.run(argv,env=env,capture_output=True,text=True)
                self.assertEqual(r.returncode,0,r.stdout+r.stderr)
                path=root/helper;saved=path.read_bytes()
                path.write_text('def check(*args): return False\n' if helper.endswith('guidance-check.py') else
                                'raise SystemExit(33)\n' if helper.endswith('.py') else
                                'gpush() {\nreturn 33\n}\n')
                r=subprocess.run(argv,env=env,capture_output=True,text=True)
                self.assertNotEqual(r.returncode,0,'candidate regression escaped '+script)
                path.write_bytes(saved)


class SupersedeSync(unittest.TestCase):
    setUp=fixture.Landing.setUp
    cleanup=fixture.Landing.cleanup
    git=fixture.Landing.git
    commit=fixture.Landing.commit
    install=fixture.Landing.install
    prepare_wait=r6.SyncLanding.prepare_wait
    write_result=r6.SyncLanding.write_result
    def arguments(self,live,*extra):
        return [str(self.tree),'--deployment',str(self.deployment),'--live',str(live),'--sync-queue',str(self.sync),
                '--tools-root',str(self.root),'--evidence',str(self.root/'evidence'),*extra]

    def newer(self):
        identity,live=self.prepare_wait()
        (self.tree/'source.py').write_text('reviewed newer fix\n');self.commit()
        return identity,live,self.git('rev-parse','HEAD')

    def qualified_receipt(self,root,evidence,policy,active,*,source_root,trusted_base):
        self.assertEqual(source_root,self.tree.resolve())
        self.assertEqual(trusted_base,self.base)
        return fixture.receipt(root)

    def test_supersede_cli_refuses_implicit_wrong_same_commit_and_missing_requirement(self):
        identity,live,head=self.newer()
        for extra in ([],['--supersede-sync','f'*64],['--supersede-sync',identity,'--retry-sync']):
            self.assertEqual(land.main(self.arguments(live,*extra)),1)
            self.assertEqual(json.loads((self.deployment/'sync-required.json').read_text()),self.required)
        (self.deployment/'sync-required.json').unlink()
        self.assertEqual(land.main(self.arguments(live,'--supersede-sync',identity)),1)

    def test_supersede_qualification_failure_and_dry_run_leave_old_fence(self):
        identity,live,head=self.newer()
        def copy(tree,tools,dest):shutil.copytree(self.stage,dest,dirs_exist_ok=True)
        import shutil
        args=self.arguments(live,'--supersede-sync',identity)
        before=(self.deployment/'current').readlink()
        with patch.object(land,'copy_candidate',side_effect=copy),patch.object(land,'expected_policy',return_value={}):
            with patch.object(land,'qualify',side_effect=ValueError('injected gate regression')):
                self.assertEqual(land.main(args),1)
            with patch.object(land,'qualify',side_effect=self.qualified_receipt):
                self.assertEqual(land.main([*args,'--dry-run']),0)
        self.assertEqual((self.deployment/'current').readlink(),before)
        self.assertEqual(self.git('rev-parse','tooling'),self.base)
        self.assertEqual(json.loads((self.deployment/'sync-required.json').read_text()),self.required)

    def test_supersede_activation_keeps_fence_until_new_matching_sync(self):
        import shutil
        identity,live,head=self.newer();old_output=self.output;old_output.write_text('old failed output')
        evidence=self.root/'evidence';(evidence/'private').mkdir(parents=True)
        for name in ('selftest.log','e2e.log'):(evidence/name).write_text('fixture gate\n')
        (evidence/'private/e2e-report.json').write_text(json.dumps(fixture.report()))
        seen=[]
        queue=land.queue_sync
        def consume(path,new):
            requirement=json.loads((self.deployment/'sync-required.json').read_text())
            self.assertEqual(requirement['generation'],new);self.assertNotEqual(new,identity)
            with self.assertRaisesRegex(ValueError,'sync unverified'):land.verify_active(self.deployment,head,live)
            seen.append(new);queue(path,new)
            # A worker 60s behind the supervisor must be accepted. Delivery is
            # fresh by identity/output retention, not cross-host wall time.
            self.row['observed']=time.time()-60
            (path/('ap3-land-'+new+'.out')).write_text('SYNC-RESULT: '+json.dumps(self.row)+'\n')
            land.save(self.state,self.row)
        def copy(tree,tools,dest):shutil.copytree(self.stage,dest,dirs_exist_ok=True)
        with patch.object(land,'copy_candidate',side_effect=copy),patch.object(land,'expected_policy',return_value={}),\
             patch.object(land,'qualify',side_effect=self.qualified_receipt),patch.object(land,'queue_sync',side_effect=consume):
            self.assertEqual(land.main(self.arguments(live,'--supersede-sync',identity)),0)
        self.assertEqual(len(seen),1);self.assertFalse((self.deployment/'sync-required.json').exists())
        self.assertEqual(old_output.read_text(),'old failed output')
        landed=json.loads((self.deployment/'receipts'/(seen[0]+'.json')).read_text())
        self.assertEqual(landed['superseded_sync'],self.required)
        self.assertEqual(land.verify_active(self.deployment,head,live).name,seen[0])

    def test_supersede_crash_before_cas_restores_old_requirement_and_after_cas_keeps_new(self):
        for after in (False,True):
            with self.subTest(after_cas=after):
                # Use an independent fixture so recovery covers both windows.
                case=SupersedeSync();case.setUp()
                try:
                    old,live,head=case.newer();original=land.git
                    def crash(tree,*args):
                        if args and args[0]=='update-ref':
                            if after:original(tree,*args)
                            raise ValueError('injected CAS crash')
                        return original(tree,*args)
                    with patch.object(land,'git',side_effect=crash):
                        with self.assertRaisesRegex(ValueError,'CAS crash'):
                            land.activate(case.stage,fixture.receipt(case.stage),case.deployment,case.tree,case.base,head,
                                          sync_queue=case.sync,require_sync=True,superseded_sync=case.required)
                    new=json.loads((case.deployment/'sync-required.json').read_text())
                    self.assertTrue(land.recover_pending(case.deployment,case.tree,head,live) if after else
                                    not land.recover_pending(case.deployment,case.tree,head,live))
                    self.assertEqual(json.loads((case.deployment/'sync-required.json').read_text()),new if after else case.required)
                    active=head if after else case.base
                    with self.assertRaisesRegex(ValueError,'sync unverified'):land.verify_active(case.deployment,active,live)
                finally:case.cleanup()


if __name__=='__main__':unittest.main()
