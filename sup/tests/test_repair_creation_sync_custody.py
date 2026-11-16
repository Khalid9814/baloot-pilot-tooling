"""Fresh-creation authority stays central and cannot become worker sync output."""
import base64
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import state_generation as sync


class CreationCustody(unittest.TestCase):
    def test_creation_journal_is_pruned_and_cannot_change_unrelated_revisions(self):
        with tempfile.TemporaryDirectory() as directory:
            state=Path(directory);before=sync.snapshot(state)
            journal=state/'pr-creations';journal.mkdir()
            (journal/'task-generation.json').write_text('{"phase":"sending"}\n')
            after=sync.snapshot(state)
            self.assertEqual(after['files'],before['files'])
            self.assertEqual(after['revision'],before['revision'])
            self.assertEqual(sync.pr_revision(after,7),sync.pr_revision(before,7))
            self.assertFalse(sync.selected('pr-creations/task-generation.json'))
            self.assertFalse(sync.two_way('pr-creations/task-generation.json'))
            exchanged=sync.exchange(before,after,None)
            self.assertNotIn('pr-creations/task-generation.json',exchanged['push']['files'])
            self.assertNotIn('pr-creations/task-generation.json',exchanged['pull']['files'])

    def test_forged_incoming_creation_journal_is_refused_for_general_and_exact_pr_install(self):
        raw=b'{"phase":"completed","pr":7}\n'
        name='pr-creations/task-generation.json'
        incoming=dict(version=1,files={name:dict(data=base64.b64encode(raw).decode(),
                                               sha256=hashlib.sha256(raw).hexdigest())})
        with tempfile.TemporaryDirectory() as directory:
            state=Path(directory);before=sync.snapshot(state)
            for pr in (None,7):
                with self.subTest(pr=pr):
                    with self.assertRaisesRegex(ValueError,'unsafe state member'):
                        sync.install(state,incoming,before,exact_pr=pr)
                    self.assertFalse((state/name).exists())
                    self.assertEqual(sync.snapshot(state)['files'],before['files'])
