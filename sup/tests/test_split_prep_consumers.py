"""Production selftest uses the same non-vacuous source reader as the proof."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from sup.checks.prep_source import read_prep

ROOT = Path(__file__).resolve().parents[2]


class PrepConsumers(unittest.TestCase):
    def test_standalone_smoke_import_with_only_sup_on_module_path(self):
        script = '''import sys
sys.path[:0] = sys.argv[1:3]
from support.prep_source import read_prep
assert 'pr-body-update.md' in read_prep(sys.argv[3])
'''
        result = subprocess.run(['python3', '-I', '-B', '-c', script,
                                 str(ROOT/'sup'), str(ROOT/'sup/tests'), str(ROOT/'prep.sh')],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_selftest_and_historical_generator_use_identical_grep_block(self):
        source = (ROOT/'sup/selftest.sh').read_text()
        block = source[source.index('_prep_text='):source.index('# 11. lesson 44')]
        self.assertIn(block, (ROOT/'sup/patch-selftest36.py').read_text())
        self.assertNotIn('grep -q', block.split('> "$_prep_text" || exit 1')[0])
        with tempfile.TemporaryDirectory() as temp:
            expanded = Path(temp)/'expanded.sh'; expanded.write_text(read_prep(ROOT/'prep.sh'))
            for line in block.splitlines():
                if not line.startswith('grep -q'):
                    continue
                command = line.removesuffix(' \\')
                result = subprocess.run(['bash', '-c', command],
                    env={'PATH':'/usr/bin:/bin', '_prep_text':str(expanded)})
                self.assertEqual(result.returncode, 0, line)
                expanded.write_text('')
                result = subprocess.run(['bash', '-c', command],
                    env={'PATH':'/usr/bin:/bin', '_prep_text':str(expanded)})
                self.assertNotEqual(result.returncode, 0, line)
                expanded.write_text(read_prep(ROOT/'prep.sh'))

    def test_every_prep_module_is_expanded_and_unreferenced_member_refused(self):
        manifest = json.loads((ROOT/'sup/prep/closure.json').read_text())
        expanded = read_prep(ROOT/'prep.sh')
        for name in manifest['files']:
            if name.startswith('sup/prep/') and name.endswith('.sh'):
                self.assertIn((ROOT/name).read_text(), expanded, name)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in ['prep.sh', 'sup/prep/closure.json', *manifest['files']]:
                dest = root/name; dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT/name, dest)
            entry = root/'prep.sh'
            entry.write_text(entry.read_text().replace('. "$PREP_SOURCE_ROOT/sup/prep/repair-existing.sh"\n', ''))
            with self.assertRaisesRegex(ValueError, 'unreferenced'):
                read_prep(entry)
