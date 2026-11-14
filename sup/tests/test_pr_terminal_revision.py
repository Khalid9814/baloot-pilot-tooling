"""F17: terminal task holds affect only their bound PR revision."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from state_generation import snapshot,pr_revision


class TerminalRevision(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.state=Path(self.temp.name)
        for d in ('task-terminal','task-leases'):(self.state/d).mkdir()
        for sid,pr in (('A',7),('B',8)):
            (self.state/'task-leases'/(sid+'.json')).write_text(json.dumps(dict(task_code=sid,pr=pr,phase='terminal-held')))
            (self.state/'task-terminal'/(sid+'.json')).write_text(json.dumps(dict(task_code=sid,holds={'packet':{'reason':'held'}})))

    def revision(self,pr=7):return pr_revision(snapshot(self.state),pr)

    def test_unrelated_terminal_update_and_delete_leave_revision_unchanged(self):
        before=self.revision();p=self.state/'task-terminal/B.json'
        p.write_text('new hold');self.assertEqual(self.revision(),before)
        p.unlink();self.assertEqual(self.revision(),before)

    def test_bound_terminal_content_presence_and_deletion_invalidate_revision(self):
        before=self.revision();p=self.state/'task-terminal/A.json'
        p.write_text('new hold');changed=self.revision();self.assertNotEqual(changed,before)
        p.unlink();self.assertNotEqual(self.revision(),changed)
        p.write_text('new hold');self.assertEqual(self.revision(),changed)

    def test_task_rebinding_changes_both_affected_pr_revisions(self):
        before7,before8=self.revision(),self.revision(8)
        (self.state/'task-leases/A.json').write_text(json.dumps(dict(task_code='A',pr=8,phase='terminal-held')))
        self.assertNotEqual(self.revision(),before7);self.assertNotEqual(self.revision(8),before8)

    def test_unpublished_task_is_not_global_pr_authority(self):
        before=self.revision()
        (self.state/'task-leases/C.json').write_text(json.dumps(dict(task_code='C',pr=None)))
        (self.state/'task-terminal/C.json').write_text('held unpublished task')
        self.assertEqual(self.revision(),before)

    def test_invalid_binding_is_not_silently_ignored(self):
        (self.state/'task-leases/A.json').write_text('{bad')
        with self.assertRaises(ValueError):self.revision()


if __name__=='__main__':unittest.main()
