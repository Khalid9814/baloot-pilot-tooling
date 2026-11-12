"""Private Git index refusal/recovery and preservation of unrelated staging."""
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('b5_index', ROOT/'sup/tooling-index.py')
index = importlib.util.module_from_spec(spec); spec.loader.exec_module(index)


class Tooling(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name); self.tree = self.root/'tree'; self.tree.mkdir()
        self.gd = self.root/'git'
        subprocess.run(['git', 'init', '--bare', '-q', str(self.gd)], check=True)
        self.git('config', 'user.name', 'fixture'); self.git('config', 'user.email', 'fixture@local')
        self.git('config', 'commit.gpgsign', 'false')
        self.source = self.tree/'source'; self.source.write_text('safe initial bytes\n')
        index.snapshot(self.tree, self.gd, 'base', only=['source'])

    def git(self, *args):
        return subprocess.run(['git', '--git-dir='+str(self.gd), '--work-tree='+str(self.tree), *args],
                              capture_output=True, text=True, check=True).stdout

    def test_G106_refused_transaction_discards_staging_and_real_retry_succeeds(self):
        original = (self.gd/'index').read_bytes()
        self.source.write_text('safe candidate bytes\n')
        scan = index.secret_reason
        def mutate(raw):
            reason = scan(raw)
            if raw == b'safe candidate bytes\n': self.source.write_text('ghp_'+'x'*36)
            return reason
        with patch.object(index, 'secret_reason', side_effect=mutate):
            with self.assertRaisesRegex(ValueError, 'staged credential'):
                index.snapshot(self.tree, self.gd, 'refuse', only=['source'])
        self.assertEqual((self.gd/'index').read_bytes(), original)
        self.source.write_text('corrected bytes\n')
        index.snapshot(self.tree, self.gd, 'retry', only=['source'])
        self.assertEqual(self.git('show', 'HEAD:source'), 'corrected bytes\n')
        self.assertEqual(self.git('diff', '--cached'), '')

    def test_G106_preserves_preexisting_stage_on_success_and_failure(self):
        other = self.tree/'other'; other.write_text('another author\n'); self.git('add', 'other')
        original = (self.gd/'index').read_bytes()
        self.source.write_text('new scanned bytes\n')
        index.snapshot(self.tree, self.gd, 'candidate', only=['source'])
        self.assertEqual((self.gd/'index').read_bytes(), original)
        self.assertEqual(self.git('ls-tree', '--name-only', 'HEAD'), 'source\n')
        self.source.write_text('ghp_'+'x'*36)
        with self.assertRaisesRegex(ValueError, 'credential'):
            index.snapshot(self.tree, self.gd, 'refuse', only=['source'])
        self.assertEqual((self.gd/'index').read_bytes(), original)

    def test_G106_full_snapshot_late_refusal_also_recovers_without_shared_staging(self):
        (self.tree/'sup').mkdir()
        (self.gd/'tooling-policy.json').write_text(json.dumps(dict(
            directories=['.'], prune=['__pycache__'], deny=[], allow=['source', 'sup/**'])))
        self.source.write_text('safe full snapshot candidate\n')
        original = (self.gd/'index').read_bytes()
        execute = subprocess.run
        def mutate(argv, **kwargs):
            if 'add' in argv:
                self.source.write_text('ghp_'+'x'*36)
            return execute(argv, **kwargs)
        with patch.object(index.subprocess, 'run', side_effect=mutate):
            with self.assertRaisesRegex(ValueError, 'staged credential'):
                index.snapshot(self.tree, self.gd, 'refused full snapshot')
        self.assertEqual((self.gd/'index').read_bytes(), original)
        self.source.write_text('corrected full snapshot\n')
        index.snapshot(self.tree, self.gd, 'recovered full snapshot')
        self.assertEqual(self.git('show', 'HEAD:source'), 'corrected full snapshot\n')

    def test_G106_concurrent_shared_index_writer_is_not_overwritten(self):
        other = self.tree/'other'; other.write_text('concurrent author\n')
        self.source.write_text('candidate bytes\n')
        execute = subprocess.run; concurrent = []
        def interleave(argv, **kwargs):
            result = execute(argv, **kwargs)
            if 'commit' in argv:
                execute(['git', '--git-dir='+str(self.gd), '--work-tree='+str(self.tree), 'add', 'other'], check=True)
                concurrent.append((self.gd/'index').read_bytes())
            return result
        with patch.object(index.subprocess, 'run', side_effect=interleave):
            index.snapshot(self.tree, self.gd, 'candidate', only=['source'])
        self.assertEqual(len(concurrent), 1)
        self.assertEqual((self.gd/'index').read_bytes(), concurrent[0])
        self.assertEqual(self.git('ls-tree', '--name-only', 'HEAD'), 'source\n')


if __name__ == '__main__': unittest.main()
