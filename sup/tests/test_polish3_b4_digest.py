"""Digest observer failures retain unacknowledged private-state events."""
import os
from pathlib import Path
import unittest
from sup.tests import test_audit8_b7_digest as fixtures

class Digest(unittest.TestCase):
    setUp=fixtures.Digest.setUp
    run_digest=fixtures.Digest.run_digest
    def test_G108_lost_work_failure_is_visible_and_does_not_acknowledge(self):
        (self.pilot/'sup/lost-work.py').write_text('raise RuntimeError("observer failed")\n')
        (self.pilot/'baloot-log.txt').write_text('2026-11-12T12:00:00Z PR #42 merged (ok)\n')
        r=self.run_digest();self.assertNotEqual(r.returncode,0)
        self.assertIn('lost-work',r.stderr)
        self.assertEqual((self.d/'log-offset').read_text(),'0\n')
    def test_G108_failed_queue_read_never_populates_readiness_cache(self):
        (self.state/'priority-queue/a.md').write_text('GATE-MERGED: 7\n')
        gh=self.root/'bin/gh';gh.write_text('#!/bin/bash\ncase " $* " in *" pr view "*) echo API-unavailable >&2; exit 2;; esac\n')
        r=self.run_digest();self.assertNotEqual(r.returncode,0)
        self.assertIn('queue',r.stderr)
        self.assertFalse((self.d/'queue-ready').exists());self.assertFalse((self.d/'queue-key').exists())
        self.assertEqual((self.d/'log-offset').read_text(),'0\n')
    def test_G109_more_than_fifty_and_independent_old_slot_are_reported(self):
        gh=self.root/'bin/gh';gh.write_text('#!/bin/bash\ncase " $* " in *" pr view "*) printf "%s" "${SLOT_ROW:-}";; *" --limit 50 "*) printf "%s" "$PR_ROWS" | head -50;; *) printf "%s" "$PR_ROWS";; esac\n')
        rows=''.join(f'{n} {fixtures.H} prepared title-{n}\n' for n in range(100,49,-1))
        r=self.run_digest(PR_ROWS=rows);self.assertEqual(r.returncode,0,r.stderr)
        self.assertIn('REVIEW #50 ',r.stdout);self.assertIn('open 51 ',r.stdout)
        (self.state/'current').write_text('7\n')
        r=self.run_digest(PR_ROWS=rows,SLOT_ROW=f'7 {fixtures.H} autopilot old-slot\n')
        self.assertEqual(r.returncode,0,r.stderr);self.assertIn('REVIEW #7 ',r.stdout)
        r=self.run_digest(PR_ROWS=rows,SLOT_ROW='')
        self.assertNotEqual(r.returncode,0);self.assertIn('slot',r.stderr)

if __name__=='__main__':unittest.main()
