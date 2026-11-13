"""Offline cmdlink transfer tests with two disposable host trees and fake SSH."""
import os
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from sup import lesson_index as li

SOURCE = Path(os.environ.get('B4_CMDLINK', str(Path(__file__).resolve().parents[1] / 'cmdlink-worker.sh')))

def bundle_fixture(root):
    """Small valid dependency bundle; the real landing checker runs unchanged."""
    sup=Path(__file__).resolve().parents[1]
    if str(sup) not in sys.path:sys.path.insert(0,str(sup))
    from sup import landing
    for name in ('code_generation.py','pr_lifecycle.py','landing.py','test-isolated.sh','test-network-filter.py','claim_identity.py'):
        target=root/'baloot-autopilot3/sup'/name
        target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes((sup/name).read_bytes())
    for name in landing.REQUIRED:
        target=root/'codex-tasks/devtools'/name;target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text('# valid fixture companion '+name+'\n')
    from sup.code_generation import BUNDLE_REQUIRED
    for name in BUNDLE_REQUIRED:
        target=root/name;target.parent.mkdir(parents=True,exist_ok=True)
        if not target.exists():target.write_text('{}' if name.endswith('.json') else '# fixture dependency\n')
    (root/'codex-tasks/devtools/gate_speed.py').write_text(
        'def client_or_docs_only(changed): return False\n'
        'def area_skip(specs, changed, selection_error): return 0\n'
        'def preexisting_on_main(spec, repo, timeout, task, root): return False\n')


def generation_fixture(root, extras):
    from code_generation import source_payload
    bundle_fixture(root/'source')
    contents,_,modes,types=source_payload(root/'source',commit='a'*40)
    contents.update(extras)
    return contents,modes,types


class SyncTests(unittest.TestCase):
    def fixture(self,p):
        for name in ('remote','local'):
            root=p/name
            for rel in ('codex-tasks/devtools','codex-tasks/conductor','codex-tasks/localci','baloot-autopilot3/sup','baloot-autopilot3/hooks','baloot-autopilot3/units','baloot-autopilot3/baloot-state'):
                (root/rel).mkdir(parents=True,exist_ok=True)
        # Both installed code generations include the shared decision protocol.
        for host in ('remote','local'):
            for helper in ('decision-sync.sh','decision_inventory.py','pr_lifecycle.py','state_generation.py','sync_result.py','code_generation.py','lesson_index.py','lesson_inventory.py','sync_dispatch.py','landed_entry.py'):
                (p/host/'baloot-autopilot3/sup'/helper).write_text((Path(__file__).resolve().parents[1]/helper).read_text().replace('/home/khalid/work',str(p/host)) if helper=='sync_dispatch.py' else (Path(__file__).resolve().parents[1]/helper).read_text())
            rules=p/host/'baloot-autopilot3/rules';rules.mkdir()
            text='1. Keep the complete archive and index in one validated lesson generation.\n'
            (rules/'standing-lessons.md').write_text(text)
            (rules/'standing-lessons.md.lock').touch()
            for name,value in zip(li.FILES,(li.bootstrap(text),li.empty_core(),li.empty_routing())):
                (rules/name).write_text(json.dumps(value))
            vendor=p/host/'baloot-autopilot3/sup/cmdlink-worker.sh'
            vendor.parent.mkdir(parents=True,exist_ok=True);vendor.write_text(SOURCE.read_text().replace('/home/khalid/work',str(p/host)))
        root=p/'remote'
        for rel in ('baloot-autopilot3/prep.sh','baloot-autopilot3/hooks/prepare-commit-msg','baloot-autopilot3/units/worker.service','baloot-autopilot3/sup/git-bin/git','codex-tasks/devtools/gate.py','codex-tasks/devtools/gate_dart_refs.dart','codex-tasks/devtools/gate_import_refs.cjs','codex-tasks/devtools/lib-docs.mjs','codex-tasks/heavy.sh'):
            f=root/rel;f.parent.mkdir(parents=True,exist_ok=True);f.write_text('fixture '+rel)
        bundle_fixture(root)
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
        text=SOURCE.read_text().split('while :; do\n  self_update')[0]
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
        self.assertEqual(r.returncode,0,r.stdout+r.stderr);self.assertIn('fixture codex-tasks/devtools/gate_dart_refs.dart',r.stdout)

    def test_f200_inventory_covers_extensionless_hooks_units_and_js_helpers(self):
        r=self.run_sync('''ap3_sync_code || exit
for f in baloot-autopilot3/hooks/prepare-commit-msg baloot-autopilot3/sup/git-bin/git baloot-autopilot3/units/worker.service codex-tasks/devtools/gate_import_refs.cjs codex-tasks/devtools/lib-docs.mjs; do
  cat "${d%/codex-tasks}/$f" || exit
done
''')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        for name in ('prepare-commit-msg','sup/git-bin/git','worker.service','gate_import_refs.cjs','lib-docs.mjs'): self.assertIn(name,r.stdout)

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
        text=SOURCE.read_text()
        enable=text.split('    ap3-enable)',1)[1].split('    ap3-disable)',1)[0]
        self.assertIn('worker_runtime',enable)
        self.assertLess(enable.index('worker_runtime'),enable.index('enable --now'))
        self.assertIn('.npm-global/bin',text)

if __name__=='__main__': unittest.main()
