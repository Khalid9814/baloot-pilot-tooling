"""Local-mode safety, ownership and recovery without GitHub or model launches."""
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import time
import unittest
from sup.tests import test_polish2_b2_cloud as cloud_fixture
HEAD = cloud_fixture.HEAD

ROOT = Path(__file__).resolve().parents[2]
SOURCE = Path(os.environ.get('B2_LOCAL', ROOT/'baloot-autoreview.sh'))


class Local(unittest.TestCase):
    adapter = cloud_fixture.Cloud.adapter

    def setUp(self):
        cloud_fixture.Cloud.setUp(self)
        self.ar = self.root/'autoreview'
        (self.root/'baloot-cache').mkdir()
        (self.ar/'MODE').write_text('local')
        (self.ar/'review-prompt.md').write_text('Review @PR@ @SHA@ @FULLCHECK@')
        (self.root/'sup/fullcheck.sh').write_text('echo fullcheck >> "$FIXTURE/children"\n')
        (self.root/'sup/review-evidence.py').write_text('import os; print(os.environ.get("DURABLE", "CHANGES fixture"))\n')
        self.adapter('claude', '#!/bin/bash\necho model >> "$FIXTURE/children"\necho VERDICT CHANGES\n')
        # Keep baseline's unbounded capacity probe confined to its test process group.
        self.adapter('flock', '#!/bin/bash\nexec timeout 2 /usr/bin/flock "$@"\n')
        text = (ROOT/'baloot-autoreview-cloud.sh').read_text().replace('/home/khalid/work/baloot-autopilot3', str(self.root))
        (self.root/'baloot-autoreview-cloud.sh').write_text(text)

    def scan(self, **env):
        (self.root/'state.json').write_text(json.dumps(self.state))
        text = SOURCE.read_text().replace('/home/khalid/work/baloot-autopilot3', str(self.root))
        text = text.replace('/home/khalid/work/baloot-cache', str(self.root/'baloot-cache'))
        text = text.replace('/home/khalid/.npm-global/bin', str(self.root/'bin'))
        script = self.root/'local.sh'; script.write_text(text)
        child = subprocess.Popen(['bash', str(script)], env=dict(self.env, **env),
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                 start_new_session=True)
        self.addCleanup(self.cleanup_group, child.pid)
        out, err = child.communicate(timeout=10)
        # Legacy controller inherits the last loop condition's 1 on a clean scan.
        self.assertIn(child.returncode, (0, 1), out+err)
        # Wait for this scan's owned job, if any, to reach an observable terminal state.
        deadline = time.monotonic()+4
        while time.monotonic() < deadline:
            log = self.ar/'autoreview.log'
            text = log.read_text() if log.exists() else ''
            if 'launch review' not in text or any(x in text for x in ('done review', 'incomplete review', 'capacity deferred')):
                break
            time.sleep(.01)
        return out

    @staticmethod
    def cleanup_group(pid):
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def test_g034_shadow_and_dryrun_do_not_write_or_launch(self):
        for env in ({'BALOOT2_SHADOW':'1'}, {'DRYRUN':'1'}):
            with self.subTest(env=env):
                self.scan(**env)
                self.assertFalse((self.root/'children').exists())
                self.assertFalse((self.ar/'.scan.lock').exists())
                self.assertFalse((self.ar/'attempts').exists())

    def test_g114_changes_without_evidence_and_label_is_incomplete(self):
        self.scan()
        self.assertFalse((self.ar/f'done/7-{HEAD}').exists())
        self.assertTrue((self.ar/f'attempts/7-{HEAD}').exists())

    def test_g114_done_marker_rearms_when_receipt_is_no_longer_valid(self):
        (self.ar/'done').mkdir(exist_ok=True)
        (self.ar/f'done/7-{HEAD}').touch()
        self.scan()
        self.assertTrue((self.root/'children').exists(), 'review did not re-arm')
        self.assertIn('model', (self.root/'children').read_text())

    def test_g114_explicit_infra_retry_rearms_failed_attempt(self):
        (self.ar/'failed').mkdir(exist_ok=True)
        (self.ar/f'failed/7-{HEAD}').touch()
        (self.ar/f'retry-7-{HEAD}').write_text('supervisor retry')
        self.scan()
        self.assertTrue((self.root/'children').exists(), 'review did not re-arm')
        self.assertIn('model', (self.root/'children').read_text())

    def test_g115_held_capacity_defers_without_review_or_attempt(self):
        with (self.root/'baloot-cache/sup-ci-runner.lock').open('w') as holder:
            fcntl.flock(holder, fcntl.LOCK_EX)
            self.scan()
        self.assertFalse((self.root/'children').exists())
        self.assertFalse((self.ar/f'attempts/7-{HEAD}').exists())
        self.assertFalse((self.ar/f'done/7-{HEAD}').exists())

    def test_g115_old_but_live_owner_keeps_lock_and_prevents_duplicate(self):
        lock = self.ar/f'run-7-{HEAD}.lock'; lock.write_text('owned')
        with lock.open('r+') as holder:
            fcntl.flock(holder, fcntl.LOCK_EX)
            inode = lock.stat().st_ino
            os.utime(lock, (1,1))
            self.scan()
            self.assertTrue(lock.exists(), 'live lock path was unlinked')
            self.assertEqual(lock.stat().st_ino, inode)
            self.assertFalse((self.root/'children').exists())

    def test_g116_paginated_api_includes_old_merge_slot_candidate(self):
        self.state['saturated'] = True
        (self.s/'current').write_text('7')
        self.scan()
        self.assertTrue((self.root/'children').exists(), 'review did not re-arm')
        self.assertIn('model', (self.root/'children').read_text())
        calls = (self.root/'calls').read_text()
        self.assertIn('--paginate', calls)
        self.assertIn('repos/Khalid9814/baloot-platform/pulls/7', calls)


if __name__ == '__main__':
    unittest.main()
