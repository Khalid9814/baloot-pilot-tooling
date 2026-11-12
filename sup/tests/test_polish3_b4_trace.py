"""Trace handoff and process signal audit controls."""
from pathlib import Path
import sys
import tempfile
import unittest
from sup.tests import test_isolation_setup as setup
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from isolation_audit import access_events

class Trace(unittest.TestCase):
    def fixture(self):
        f=setup.SetupTests();f.setUp();self.addCleanup(f.doCleanups);return f
    def test_G050_argv_mention_cannot_replace_successful_marker_open(self):
        f=self.fixture();text=f.agent.read_text()
        f.agent.write_text('\n'.join(l for l in text.splitlines() if '/run/iso-agent-start' not in l)+'\n')
        self.assertFalse(access_events(f.root,f.config,'prove')[1])
        f.agent.write_text(text.replace('= 3</run/iso-agent-start>','= -1 ENOENT (No such file)'))
        self.assertFalse(access_events(f.root,f.config,'prove')[1])
        f.agent.write_text(text)
        events,complete=access_events(f.root,f.config,'prove');self.assertTrue(complete)
        self.assertEqual(len([e for e in events if e.get('phase')=='bwrap-setup']),2)
    def test_G050_declared_setup_only_and_agent_newroot_access_denied(self):
        f=self.fixture();f.insert(f.agent,'2.000 openat(AT_FDCWD, "/newroot/usr", O_RDONLY|O_CLOEXEC|O_PATH) = 4</newroot/usr>')
        f.setup.write_text(f.setup.read_text().replace('/newroot/usr','/newroot/undeclared'))
        events,complete=access_events(f.root,f.config,'prove');self.assertTrue(complete)
        self.assertTrue(next(e for e in events if e['time']=='1.200')['would_deny'])
        self.assertTrue(next(e for e in events if e['time']=='2.000')['would_deny'])

if __name__=='__main__':unittest.main()
