"""Normal Baloot review applicability and applicable checker failure."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class Review(unittest.TestCase):
    def test_G121_actual_review_skips_foreign_contract_but_keeps_applicable_failure(self):
        for applicable in (False, True):
            with self.subTest(applicable=applicable), tempfile.TemporaryDirectory() as td:
                root = Path(td); pilot = root/'pilot'; repo = root/'repo'
                (pilot/'sup').mkdir(parents=True); (pilot/'baloot-state').mkdir(); repo.mkdir(); (root/'bin').mkdir()
                for name in ('review.sh', 'patch-id.sh'):
                    shutil.copyfile(ROOT/'sup'/name, pilot/'sup'/name)
                checker = pilot/'sup/provchk.py'
                checker.write_text('from pathlib import Path\nPath('+repr(str(root/'checker-ran'))+').touch()\nraise SystemExit(7)\n')
                for name in ('removed-tests.py', 'removed-refs.py', 'proven-kept.py', 'diff-hygiene.py', 'pr-size.py'):
                    (pilot/name).write_text('')
                gh = root/'bin/gh'; gh.write_text('#!/bin/bash\nexit 0\n'); gh.chmod(0o755)
                env = dict(os.environ, PATH=str(root/'bin')+':'+os.environ['PATH'], REVIEW_REPO=str(repo),
                           GIT_AUTHOR_NAME='fixture', GIT_AUTHOR_EMAIL='fixture@local', GIT_COMMITTER_NAME='fixture', GIT_COMMITTER_EMAIL='fixture@local')
                def git(*args):
                    return subprocess.check_output(['git', '-C', str(repo), *args], env=env, text=True).strip()
                git('init', '-q', '-b', 'main'); (repo/'file').write_text('base\n')
                if applicable:
                    (repo/'contracts').mkdir(); (repo/'contracts/state_machine_test_bindings.json').write_text('{}\n')
                git('add', '.'); git('commit', '-qm', 'base'); git('checkout', '-qb', 'topic')
                (repo/'file').write_text('changed\n'); git('commit', '-qam', 'topic')
                git('update-ref', 'refs/pull/7/head', 'HEAD'); git('remote', 'add', 'origin', str(repo))
                result = subprocess.run(['bash', str(pilot/'sup/review.sh'), '7'], env=env, capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn('OK   proven bindings kept', result.stdout)
                if applicable:
                    self.assertTrue((root/'checker-ran').exists())
                    self.assertIn('FAIL provchk', result.stdout)
                else:
                    self.assertFalse((root/'checker-ran').exists())
                    self.assertIn('NOT_APPLICABLE', result.stdout)
                    self.assertNotIn('FAIL provchk', result.stdout)


if __name__ == '__main__': unittest.main()
