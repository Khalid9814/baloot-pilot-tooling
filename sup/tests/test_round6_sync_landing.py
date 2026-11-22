"""Bootstrap sync and non-unit runtime entry contract; no live effects."""
from sup.cmdlink.source import read_cmdlink
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest
from unittest.mock import patch
from sup.tests import test_landing as fixture
land=fixture.land
SUP=fixture.SUP


class RuntimeEntries(unittest.TestCase):
    def test_every_production_entry_is_fenced(self):
        land.check_runtime_entries(SUP.parent)

    def test_claim_snapshot_reader_stays_behind_the_inventoried_fence(self):
        import tempfile
        inventory=json.loads((SUP/'tests/runtime-entry-inventory.json').read_text())
        declared={row['path'] for row in inventory}
        self.assertNotIn('sup/claim_snapshot_central.py',declared)
        self.assertFalse((SUP/'claim_snapshot_central.py').exists())
        self.assertIn('sup/claim_snapshot.py',declared)
        source=(SUP/'claim_snapshot.py').read_text()
        self.assertIn('_ap3_fence(__file__)',source)
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'sup/tests').mkdir(parents=True)
            shutil.copy2(SUP/'tests/runtime-entry-inventory.json',root/'sup/tests/runtime-entry-inventory.json')
            (root/'sup/claim_snapshot_central.py').write_text('print("unfenced")\n')
            with self.assertRaisesRegex(ValueError,'unfenced runtime CLI entry: sup/claim_snapshot_central.py'):
                land.check_runtime_entries(root)

    def test_new_or_unfenced_supervisor_script_refuses(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'sup/tests').mkdir(parents=True)
            shutil.copy2(SUP/'tests/runtime-entry-inventory.json',root/'sup/tests/runtime-entry-inventory.json')
            for name in ('unhold.sh','add-lesson.sh','unexpected.py'):
                path=root/'sup'/name;path.write_text('print("unfenced")\n')
                with self.assertRaisesRegex(ValueError,'unfenced runtime CLI'):land.check_runtime_entries(root)
                path.unlink()

    def test_standalone_gate_observations_select_runtime_custody(self):
        import ast
        source=(SUP/'tests/companion_gate_speed.py').read_text()
        module=ast.parse(source)
        node=next(n for n in module.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='_PILOT_STATE' for t in n.targets))
        with patch.dict(os.environ,{},clear=True):
            value=eval(compile(ast.Expression(node.value),'<runtime path>','eval'),dict(Path=Path,os=os))
            live=Path('/home/khalid/work/baloot-autopilot3')
            self.assertEqual(value,Path('/home/khalid/work/ap3-landed/runtime/baloot-state') if live.is_symlink() else live/'baloot-state')
        with patch.dict(os.environ,dict(BALOOT_STATE='/tmp/private-runtime')):
            self.assertEqual(eval(compile(ast.Expression(node.value),'<runtime path>','eval'),dict(Path=Path,os=os)),Path('/tmp/private-runtime'))

    def test_cmdlink_has_no_scp_or_direct_ssh_state_writer(self):
        text=read_cmdlink(SUP/'cmdlink-worker.sh')
        for line in text.splitlines():
            if '$SCP' in line or '$SSH ' in line:
                self.assertNotIn('/baloot-state/',line)
        self.assertIn('ap3_remote "runtime-put sknana-working.json"',text)
        self.assertIn('ap3_remote "runtime-put sknana-log.txt"',text)
        self.assertIn('"$R:$RC/.$id.out.tmp"',text)
        self.assertIn('mv $RC/.$id.out.tmp $RC/$id.out',text)


class WorkerMaterialize(unittest.TestCase):
    def test_host_runtime_links_are_checked_before_worker_launch(self):
        import tempfile
        import code_generation as code
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            gen=code.materialize(root,{'baloot-autopilot3/prep.sh':b'echo qualified\n'},'a'*40)
            for name in (*code.RUNTIME_DIRS,*code.RUNTIME_FILES):
                link=gen/'baloot-autopilot3'/name
                self.assertTrue(link.is_symlink(),name)
                self.assertEqual(link.readlink(),root/'baloot-autopilot3'/name)
            for name in (*code.COMPANION_RUNTIME,*code.COMPANION_OUTPUT_DIRS):
                self.assertEqual((gen/'codex-tasks'/name).readlink(),root/'codex-tasks'/name)
            self.assertEqual(code.pinned(root),gen)
            (gen/'baloot-autopilot3').chmod(0o755)
            link=gen/'baloot-autopilot3/baloot-state';link.unlink();link.symlink_to(root/'foreign-state')
            (gen/'baloot-autopilot3').chmod(0o555)
            with self.assertRaisesRegex(ValueError,'corrupted'):code.pinned(root)

    def test_worker_enable_pins_both_prep_and_governor(self):
        source=read_cmdlink(SUP/'cmdlink-worker.sh')
        self.assertIn('code_generation.py /home/khalid/work prep.sh %%i',source)
        self.assertIn('code_generation.py /home/khalid/work governor.py',source)
        self.assertNotIn('ExecStart=/bin/bash -lc "exec /home/khalid/work/baloot-autopilot3/prep.sh',source)


class SyncLanding(unittest.TestCase):
    setUp=fixture.Landing.setUp
    cleanup=fixture.Landing.cleanup
    git=fixture.Landing.git
    commit=fixture.Landing.commit
    install=fixture.Landing.install
    def test_new_registry_package_reaches_landed_and_worker_generations(self):
        import code_generation as code
        source='sup/primary_evidence_parts/__init__.py'
        contents=b'KIND_REQUIRED_BINDINGS = {}\n'
        path=self.tree/source
        path.parent.mkdir(parents=True)
        path.write_bytes(contents)
        self.commit()
        tools=self.root/'empty-tools';tools.mkdir()
        for directory in land.COMPANION_DIRS:
            (tools/directory).mkdir()
        assembled=self.root/'assembled'
        land._copy_candidate(self.tree,tools,assembled)
        landed=assembled/'baloot-autopilot3'/source
        self.assertEqual(landed.read_bytes(),contents)
        worker_root=self.root/'worker'
        member='baloot-autopilot3/'+source
        generation=code.materialize(worker_root,{member:contents},self.base)
        self.assertEqual((generation/member).read_bytes(),contents)

    def test_sync_command_is_visible_only_after_activation_journal_is_lifted(self):
        queue=land.queue_sync
        def immediate_worker(path,identity):
            self.assertFalse((self.deployment/'pending.json').exists())
            self.assertTrue((self.deployment/'sync-required.json').exists())
            queue(path,identity)
        with patch.object(land,'queue_sync',side_effect=immediate_worker):
            land.activate(self.stage,fixture.receipt(self.stage),self.deployment,self.tree,
                          self.base,self.base,sync_queue=self.sync,require_sync=True)

    def prepare_wait(self):
        (self.stage/'generation.json').write_text(json.dumps(dict(generation='a'*64)))
        identity,live=self.install()
        self.required=dict(generation=identity,commit=self.base,queued_at=time.time()-1)
        land.save(self.deployment/'sync-required.json',self.required)
        self.output=self.sync/('ap3-land-'+identity+'.out')
        self.row=dict(version=1,status='ok',observed=time.time(),code_generation='a'*64,
                      state_revision='b'*64,pr_revisions={},reason='')
        state=self.deployment/'runtime/baloot-state';state.mkdir(parents=True)
        self.state=state/'sync-result.json'
        return identity,live

    def write_result(self,row):
        self.output.write_text('SYNC-RESULT: '+json.dumps(row)+'\n')
        land.save(self.state,row)

    def test_wait_requires_matching_output_and_runtime_receipt(self):
        identity,live=self.prepare_wait();self.write_result(self.row)
        land.wait_sync(self.deployment,identity,self.sync,1)
        self.assertFalse((self.deployment/'sync-required.json').exists())
        self.assertEqual(json.loads((self.deployment/'sync-queue'/(identity+'.json')).read_text())['status'],'ok')

    def test_wait_failure_mismatch_stale_duplicate_or_missing_delivery_keeps_fence(self):
        for fault in ('failed','generation','stale','duplicate','delivery','timeout'):
            with self.subTest(fault=fault):
                # Reset each subcase using the existing private fixture builder.
                case=fixture.Landing();case.setUp()
                try:
                    with patch.object(self,'deployment',case.deployment),patch.object(self,'sync',case.sync),patch.object(self,'stage',case.stage),patch.object(self,'tree',case.tree),patch.object(self,'base',case.base),patch.object(self,'root',case.root):
                        identity,live=self.prepare_wait();row=dict(self.row)
                        if fault=='failed':row.update(status='failed',reason='materialize refused')
                        if fault=='generation':row['code_generation']='c'*64
                        if fault=='stale':row['observed']=time.time()-721
                        self.write_result(row)
                        if fault=='duplicate':self.output.write_text(self.output.read_text()*2)
                        if fault=='delivery':land.save(self.state,dict(row,status='failed'))
                        if fault=='timeout':self.output.unlink()
                        with self.assertRaises((ValueError,OSError)):land.wait_sync(self.deployment,identity,self.sync,.01)
                        self.assertTrue((self.deployment/'sync-required.json').exists())
                        with self.assertRaisesRegex(ValueError,'sync unverified'):land.verify_active(self.deployment,self.base,live)
                finally:case.cleanup()


if __name__=='__main__':unittest.main()
