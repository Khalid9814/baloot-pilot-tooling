"""Offline cmdlink transfer tests with two disposable host trees and fake SSH."""
from sup.cmdlink.source import read_cmdlink
import os
import shutil
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from sup import lesson_index as li

SOURCE = Path(os.environ.get('B4_CMDLINK', str(Path(__file__).resolve().parents[1] / 'cmdlink-worker.sh')))

class SyncTests(unittest.TestCase):
    def fixture(self,p):
        for name in ('remote','local'):
            root=p/name
            for rel in ('codex-tasks/devtools','codex-tasks/conductor','codex-tasks/localci','baloot-autopilot3/sup','baloot-autopilot3/hooks','baloot-autopilot3/units','baloot-autopilot3/baloot-state'):
                (root/rel).mkdir(parents=True,exist_ok=True)
        # Both installed code generations include the shared decision protocol.
        for host in ('remote','local'):
            for helper in ('decision-sync.sh','decision_inventory.py','pr_lifecycle.py','state_generation.py','sync_result.py','code_generation.py','lesson_index.py','lesson_inventory.py','sync_dispatch.py','landed_entry.py'):
                text=(Path(__file__).resolve().parents[1]/helper).read_text()
                if helper=='decision-sync.sh':
                    text=text.replace('/home/khalid/work',str(p/host))
                    text=text.replace('$W/ap3-landed/runtime/baloot-state','$W/baloot-autopilot3/baloot-state')
                elif helper=='sync_dispatch.py':text=text.replace('/home/khalid/work',str(p/host))
                (p/host/'baloot-autopilot3/sup'/helper).write_text(text)
            shutil.copytree(Path(__file__).resolve().parents[1]/'cmdlink',p/host/'baloot-autopilot3/sup/cmdlink')
            shutil.copytree(Path(__file__).resolve().parents[1]/'repair_projection',p/host/'baloot-autopilot3/sup/repair_projection')
            rules=p/host/'baloot-autopilot3/rules';rules.mkdir()
            text='1. Keep the complete archive and index in one validated lesson generation.\n'
            (rules/'standing-lessons.md').write_text(text)
            (rules/'standing-lessons.md.lock').touch()
            for name,value in zip(li.FILES,(li.bootstrap(text),li.empty_core(),li.empty_routing())):
                (rules/name).write_text(json.dumps(value))
            vendor=p/host/'baloot-autopilot3/sup/cmdlink-worker.sh'
            vendor.parent.mkdir(parents=True,exist_ok=True);vendor.write_text(read_cmdlink(SOURCE).replace('/home/khalid/work',str(p/host)))
        root=p/'remote'
        for rel in ('baloot-autopilot3/prep.sh','baloot-autopilot3/hooks/prepare-commit-msg','baloot-autopilot3/units/worker.service','baloot-autopilot3/sup/git-bin/git','codex-tasks/devtools/gate.py','codex-tasks/devtools/gate_dart_refs.dart','codex-tasks/devtools/gate_import_refs.cjs','codex-tasks/devtools/lib-docs.mjs','codex-tasks/heavy.sh'):
            f=root/rel;f.parent.mkdir(parents=True,exist_ok=True);f.write_text('fixture '+rel)
        # Real companion modules make this a valid candidate for the shared
        # import/API preflight; unrelated transport fixtures remain synthetic.
        companion=Path(__file__).resolve().parents[2]/'companion'
        for directory in ('devtools','conductor'):
            for source in (companion/directory).iterdir():
                if source.is_file() and (directory=='conductor' or source.name in {
                    'common.py','flutter_machine.py','gate.py','gate_dart_inputs.py','gate_dart_refs.dart',
                    'gate_failures.py','gate_flutter_outputs.py','gate_import_refs.cjs','gate_run_manifest.py',
                    'gate_slots.py','gate_slot_run.py','gate_speed.py','gate_test_inputs.py','gate_workflow_inputs.py',
                    'gate_workflow_refs.cjs','mainsync.py','overlap-claim-paths.json','overlap-released-paths.json',
                    'overlap-retired-claims.json','overlap-stacks.json','overlap_claim_paths.py',
                    'overlap_retirements.py','overlapcheck.py','post_packet.py','resource_lifetime.py',
                    'workflow_classification.py','workflow_composites.py','wt.py'}):
                    target=root/'codex-tasks'/directory/source.name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,target)
        assembly=Path(__file__).resolve().parents[1]/'landing_parts/assembly.py'
        target=root/'baloot-autopilot3/sup/landing_parts/assembly.py';target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(assembly,target)
        (root/'baloot-autopilot3/baloot-state/focus-only.txt').write_text('SAFE')
        (p/'bin').mkdir()
        (p/'bin/ssh').write_text('''#!/bin/bash
if [ "${FAIL_SSH:-0}" = 1 ]; then exit 17; fi
cmd=${!#}; cmd=${cmd//"$LOCAL_WORK"/"$REMOTE_WORK"}
bash -c "$cmd"
''');(p/'bin/ssh').chmod(0o755)
        source_root=p/'remote'
        subprocess.run(['git','init','-q',str(source_root)],check=True)
        subprocess.run(['git','-C',str(source_root),'add','.'],check=True)
        subprocess.run(['git','-C',str(source_root),'-c','user.name=fixture','-c','user.email=fixture@local','commit','-qm','source fixture'],check=True)
        text=read_cmdlink(SOURCE).split('while :; do\n  self_update')[0]
        # The two fixture hosts select their own installed state directories;
        # selftest.sh's inherited state override must not collapse them into one.
        return 'unset BALOOT_STATE\n'+text.replace('/home/khalid/work',str(p/'local'))

    def run_sync(self,code,fail=False):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);script=self.fixture(p)
            env=dict(os.environ,PATH=str(p/'bin')+':'+os.environ['PATH'],LOCAL_WORK=str(p/'local'),REMOTE_WORK=str(p/'remote'),FAIL_SSH=str(int(fail)))
            r=subprocess.run(['bash','-c',script+'\n'+code],env=env,text=True,capture_output=True,timeout=20)
            return r

    def test_f199_dart_helper_is_in_the_transferred_inventory(self):
        r=self.run_sync('ap3_sync_code; cat "$d/devtools/gate_dart_refs.dart"')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr);self.assertIn("package:yaml/yaml.dart",r.stdout)

    def test_f200_inventory_covers_extensionless_hooks_units_and_js_helpers(self):
        r=self.run_sync('''ap3_sync_code || exit
for f in baloot-autopilot3/hooks/prepare-commit-msg baloot-autopilot3/sup/git-bin/git baloot-autopilot3/units/worker.service codex-tasks/devtools/gate_import_refs.cjs codex-tasks/devtools/lib-docs.mjs; do
  cat "${d%/codex-tasks}/$f" || exit
done
''')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        for name in ('prepare-commit-msg','sup/git-bin/git','worker.service','Extract JavaScript','fixture codex-tasks/devtools/lib-docs.mjs'): self.assertIn(name,r.stdout)

    def test_f201_failed_producer_cannot_emit_success_token(self):
        r=self.run_sync('run_handler ap3-sync',fail=True)
        self.assertNotEqual(r.returncode,0,r.stdout+r.stderr);self.assertNotIn('SYNC-VERIFY OK',r.stdout)
        self.assertIn('SYNC-MISMATCH',r.stdout)

    def test_f201_corrupt_member_is_refused_before_installation(self):
        r=self.run_sync('''
python3 -c "$AP3_SYNC_PY" pack "$REMOTE_WORK" > "$d/corrupt.tar" || exit
python3 - "$d/corrupt.tar" <<'CORRUPT'
import io,sys,tarfile
p=sys.argv[1]
with tarfile.open(p) as t: members=[(i,t.extractfile(i).read()) for i in t if i.isfile()]
with tarfile.open(p,'w') as t:
 for i,b in members:
  if i.name.endswith('gate.py'): b=b'corrupt';i.size=len(b)
  t.addfile(i,io.BytesIO(b))
CORRUPT
python3 -c "$AP3_SYNC_PY" install "${d%/codex-tasks}" "$d/corrupt.tar"
''')
        self.assertNotEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertIn('manifest',r.stderr.lower())

    def test_f204_worker_runtime_runs_installed_binaries_with_the_service_path(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);script=self.fixture(p)
            for name in ('node','npm','codex','gh'):
                f=p/'bin'/name
                f.write_text('#!/bin/bash\necho "'+name+':$PATH" >> "$PROBES"\n[ "${BROKEN_TOOL:-}" != "'+name+'" ]\n')
                f.chmod(0o755)
            env=dict(os.environ,PATH=str(p/'bin')+':'+os.environ['PATH'],PROBES=str(p/'probes'),TEST_BIN=str(p/'bin'),BALOOT_BIN_DIR=str(p/'bin')+':/home/khalid/.npm-global/bin')
            r=subprocess.run(['bash','-c',script+'\nPATH="$TEST_BIN:$PATH"; worker_runtime'],env=env,text=True,capture_output=True,timeout=10)
            self.assertEqual(r.returncode,0,r.stderr)
            probes=(p/'probes').read_text()
            for name in ('node','npm','codex','gh'):self.assertIn(name+':',probes)
            self.assertIn('.npm-global/bin',probes)
            env['BROKEN_TOOL']='codex'
            r=subprocess.run(['bash','-c',script+'\nPATH="$TEST_BIN:$PATH"; worker_runtime'],env=env,text=True,capture_output=True,timeout=10)
            self.assertNotEqual(r.returncode,0,r.stderr)

    def test_f204_enable_checks_the_actual_worker_path_before_enabling(self):
        text=read_cmdlink(SOURCE)
        enable=text.split('    ap3-enable)',1)[1].split('    ap3-disable)',1)[0]
        self.assertIn('worker_runtime',enable)
        self.assertLess(enable.index('worker_runtime'),enable.index('enable --now'))
        self.assertIn('.npm-global/bin',text)

if __name__=='__main__': unittest.main()
