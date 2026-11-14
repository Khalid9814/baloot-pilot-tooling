"""Loader probes, confined to disposable fixture roots and offline adapters."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from sup.tests import test_audit8_b2_cloud as fixture

ROOT = Path(__file__).resolve().parents[2]
MODULES = ('candidates', 'claims', 'publication', 'followups', 'collect-results', 'dispatch')


class Loader(unittest.TestCase):
    def copy(self, root):
        entry = root/'baloot-autoreview-cloud.sh'
        entry.write_text((ROOT/entry.name).read_text().replace('/home/khalid/work/baloot-autopilot3', str(root)))
        shutil.copytree(ROOT/'sup/cloud_review', root/'sup/cloud_review')
        return entry

    @staticmethod
    def inventory(root):
        return {str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()}

    def test_each_missing_or_invalid_module_refuses_before_effects(self):
        for module in MODULES:
            for defect in ('missing', 'invalid'):
                for mode in ('live', 'preview', 'source'):
                    with self.subTest(module=module, defect=defect, mode=mode), tempfile.TemporaryDirectory() as tmp:
                        root = Path(tmp)
                        entry = self.copy(root)
                        path = root/'sup/cloud_review'/(module+'.sh')
                        if defect == 'missing':
                            path.unlink()
                        else:
                            path.write_text('if\n')
                        before = self.inventory(root)
                        command = ['bash', str(entry)] if mode != 'source' else ['bash', '-c', '. "$1"', '_', str(entry)]
                        result = subprocess.run(command, capture_output=True, text=True,
                                                env=dict(os.environ, BALOOT2_SHADOW='1' if mode == 'preview' else '0'))
                        self.assertEqual(result.returncode, 1, result.stderr)
                        self.assertIn('missing or invalid module', result.stderr)
                        self.assertEqual(self.inventory(root), before)
                        self.assertFalse((root/'autoreview').exists())

    def test_source_only_helpers_and_entry_relative_loading(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = self.copy(root)
            decoy = root/'cwd/sup/cloud_review'
            decoy.mkdir(parents=True)
            (decoy/'candidates.sh').write_text('touch "'+str(root/'wrong-module')+'"\n')
            before = self.inventory(root)
            result = subprocess.run(['bash', '-c', '. "$1"; declare -F', '_', str(entry)],
                                    cwd=root/'cwd', capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            names = {line.split()[-1] for line in result.stdout.splitlines()}
            self.assertEqual(names, {'review_input', 'review_candidates', 'review_pass_ready'})
            self.assertEqual(self.inventory(root), before)
            self.assertFalse((root/'autoreview').exists())

    def test_collection_releases_session_before_dispatch_shortcut(self):
        case = fixture.Cloud()
        case.setUp()
        self.addCleanup(case.doCleanups)
        busy = case.busy()
        case.state['comments'] = [case.comment('PASS')]
        case.run_bridge(MARK_OK='1')
        self.assertFalse(busy.exists())
        self.assertEqual((case.root/'marks').read_text().splitlines(), ['7 --mark', '7 --mark'])
        log = (case.root/'autoreview/autoreview.log').read_text()
        self.assertLess(log.index('done review #7'), log.index('re-marked fetched PASS #7'))
        self.assertFalse((case.root/'dispatched').exists())


if __name__ == '__main__':
    unittest.main()
