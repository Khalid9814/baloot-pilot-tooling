"""Postmerge evidence is retained and never certified after archive loss."""
from pathlib import Path
import shutil
import unittest
from sup.tests import test_audit8_b9_shell as previous


class Evidence(unittest.TestCase):
    def fixture(self):
        f=previous.Postmerge(); f.setUp(); self.addCleanup(f.doCleanups)
        # Model the real gate's per-command evidence, without running a gate.
        (f.root/'gate.py').write_text('''from pathlib import Path
import sys
root=Path(sys.argv[1]).parent
(root/'gate-fixture-logs').mkdir()
(root/'gate-fixture-logs'/'command.log').write_text('full output')
(root/'gate-fixture.md').write_text('full report')
print('gate completed')
''')
        f.stub('mktemp', 'exec /usr/bin/mktemp -d '+str(f.root/'postmerge.XXXX')+'\n')
        return f

    def test_g100_copy_failure_cannot_publish_pass_or_destroy_source(self):
        f=self.fixture(); f.stub('cp','exit 1\n')
        result=f.run_()
        self.assertNotEqual(result.returncode,0)
        self.assertFalse((f.state/'heavy-gate-pass.tsv').exists())
        self.assertIn('retained',result.stderr)
        self.assertTrue(any((p/'gate-fixture-logs/command.log').is_file() for p in f.root.glob('postmerge.*')))

    def test_g100_silent_archive_corruption_is_not_pass(self):
        f=self.fixture()
        f.stub('cp','/bin/cp "$@" || exit $?\nfind "${@: -1}" -name command.log -exec sh -c \'echo corrupted > "$1"\' _ {} \\;\n')
        result=f.run_()
        self.assertNotEqual(result.returncode,0)
        self.assertFalse((f.state/'heavy-gate-pass.tsv').exists())

    def test_g100_verified_full_archive_preserves_pass(self):
        f=self.fixture(); result=f.run_()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(next((f.state/'gate-logs').glob('*/gate-fixture-logs/command.log')).read_text(),'full output')
