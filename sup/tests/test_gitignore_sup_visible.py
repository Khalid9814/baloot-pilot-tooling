from pathlib import Path
import subprocess
import tempfile
import unittest


class SupVisibilityTests(unittest.TestCase):
    def test_sup_subpackage_is_visible_despite_shared_exclude(self):
        source_ignore = Path(__file__).parents[2] / '.gitignore'
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary)
            subprocess.run(['git', 'init', '-q', str(repo)], check=True)
            (repo / '.gitignore').write_bytes(source_ignore.read_bytes())
            (repo / '.git' / 'info' / 'exclude').write_text('sup/newpkg/\n')
            package = repo / 'sup' / 'newpkg'
            cache = package / '__pycache__'
            cache.mkdir(parents=True)
            (package / 'mod.py').write_text('value = 1\n')
            (cache / 'x.pyc').write_bytes(b'cache')

            status = subprocess.run(
                ['git', 'status', '--porcelain', '--untracked-files=all'],
                cwd=repo, check=True, capture_output=True, text=True,
            ).stdout

        self.assertIn('sup/newpkg/mod.py', status)
        self.assertNotIn('sup/newpkg/__pycache__/x.pyc', status)


if __name__ == '__main__':
    unittest.main()
