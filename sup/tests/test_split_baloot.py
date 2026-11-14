"""S2 closure and byte proof; fixture-only runtime coverage belongs to hosted CI."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from sup.checks.baloot_source import read_baloot
from sup.checks.verify_baloot_extraction import verify
from sup.tests.test_split_prep_proof import ROOT, SNAP, writable_remove


class BalootSplit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.manifest = (ROOT/'sup/baloot/closure.json').read_bytes()
        for name in ['baloot.sh','sup/baloot/closure.json',*json.loads(self.manifest)['files']]:
            path = self.root/name
            path.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(ROOT/name,path)
        retirement = patch.object(SNAP,'retire_snapshots')
        retirement.start(); self.addCleanup(retirement.stop)

    def test_exact_parent_byte_map_and_all_modules_expand(self):
        self.assertEqual(verify(ROOT)['reconstruction'],'PASS')
        self.assertEqual(verify(ROOT)['modules'],12)
        text = read_baloot(ROOT/'baloot.sh')
        self.assertIn('slot_merge_intent() {',text)
        self.assertIn('slot_checks() {',text)
        self.assertNotIn('. "$BALOOT_SOURCE_ROOT/sup/baloot/',text)

    def test_missing_changed_unreadable_and_bad_syntax_refuse_before_snapshot(self):
        path = self.root/'sup/baloot/active-slot.sh'
        original = path.read_bytes()
        for kind in ('missing','changed','unreadable','syntax'):
            with self.subTest(kind=kind):
                data = json.loads(self.manifest)
                path.write_bytes(original); path.chmod(0o600)
                if kind == 'missing':path.unlink()
                elif kind == 'unreadable':path.chmod(0)
                else:
                    path.write_text('if broken\n' if kind=='syntax' else 'echo changed\n')
                    if kind=='syntax':data['files']['sup/baloot/active-slot.sh']=hashlib.sha256(path.read_bytes()).hexdigest()
                with patch.object(SNAP.tempfile,'mkdtemp',side_effect=AssertionError('snapshot allocated')):
                    with self.assertRaises((OSError,ValueError)):
                        SNAP.pin(self.root/'baloot.sh',json.dumps(data).encode())
                if path.exists():path.chmod(0o600)

    def test_real_entry_refuses_bad_closure_even_with_supplied_marker(self):
        (self.root/'sup/baloot/evidence.sh').write_text('echo changed\n')
        result = subprocess.run(['bash',str(self.root/'baloot.sh')],
            env=dict(os.environ,BALOOT_SNAPSHOT=str(self.root/'baloot.sh')),
            capture_output=True,text=True,timeout=10)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('snapshot refused',result.stderr)
        self.assertFalse((self.root/'baloot-state').exists())

    def test_pinned_sources_survive_replacement_and_reentry(self):
        snap = Path(SNAP.pin(self.root/'baloot.sh',self.manifest))
        self.addCleanup(writable_remove,snap)
        old = (snap/'sup/baloot/evidence.sh').read_bytes()
        (self.root/'sup/baloot/evidence.sh').write_text('echo new generation\n')
        self.assertEqual((snap/'sup/baloot/evidence.sh').read_bytes(),old)
        with patch.dict(os.environ,BALOOT_SNAPSHOT=str(snap/'baloot.sh')):
            self.assertEqual(SNAP.pin(snap/'baloot.sh',self.manifest),str(snap))
        for path in [snap,*snap.rglob('*')]:
            self.assertFalse(path.stat().st_mode & 0o222,str(path))
        self.assertIn(b'"$D"',(snap/'mergegate.sh').read_bytes())
        self.assertIn(b'"$BALOOT_SOURCE_ROOT/gate-summary.sh"',(snap/'mergegate.sh').read_bytes())

    def test_entry_lease_and_landed_fence_precede_bootstrap(self):
        entry=(ROOT/'baloot.sh').read_text()
        self.assertLess(entry.index('/sup/landed_entry.py'),entry.index('_baloot_root=$(python3'))
        self.assertLess(entry.index('flock -s "$BALOOT_SNAPSHOT_FD"'),entry.index('_baloot_root=$(python3'))
        self.assertLess(entry.index('_baloot_root=$(python3'),entry.index('source "$BALOOT_SOURCE_ROOT/sup/patch-id.sh"'))

    def test_worker_generation_relocation_keeps_the_complete_closure(self):
        sys.path.insert(0,str(ROOT/'sup'));self.addCleanup(sys.path.remove,str(ROOT/'sup'))
        from code_generation import source_payload, materialize
        stage=self.root/'stage';pilot=stage/'baloot-autopilot3'
        names=['baloot.sh','sup/baloot/closure.json',*json.loads(self.manifest)['files']]
        for name in names:
            target=pilot/name;target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(ROOT/name,target)
        contents,commit,modes,types=source_payload(stage,commit='a'*40,qualified=True)
        self.assertEqual(set(contents),{'baloot-autopilot3/'+name for name in names})
        installed=materialize(self.root/'worker',contents,commit,modes,types)/'baloot-autopilot3'
        snap=Path(SNAP.pin(installed/'baloot.sh',self.manifest,installed))
        self.addCleanup(writable_remove,snap)
        self.assertEqual((snap/'baloot.sh').read_bytes(),(installed/'baloot.sh').read_bytes())
        self.assertIn(str(installed).encode(),(snap/'sup/baloot/runtime.sh').read_bytes())
        with patch.dict(os.environ,BALOOT_SNAPSHOT=str(snap/'baloot.sh')):
            self.assertEqual(SNAP.pin(snap/'baloot.sh',self.manifest,installed),str(snap))
