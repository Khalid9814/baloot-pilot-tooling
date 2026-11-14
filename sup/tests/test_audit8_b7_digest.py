"""Digest must consume exact evidence and acknowledge only reported events."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[2]
LIVE='/home/khalid/work/baloot-autopilot3'
H='a'*40
PID='b'*40

class Digest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='b7-digest-');self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.pilot=self.root/'pilot';(self.pilot/'sup').mkdir(parents=True)
        from sup.tests.health_fixture import install_health
        install_health(self.pilot)
        self.state=self.pilot/'baloot-state';self.d=self.state/'sup-digest';self.d.mkdir(parents=True);(self.state/'priority-queue').mkdir()
        self.repo=self.root/'repo';self.repo.mkdir();bins=self.root/'bin';bins.mkdir()
        source=(ROOT/'sup/digest.sh').read_text().replace(LIVE,str(self.pilot)).replace('/home/khalid/work/baloot-platform',str(self.repo))
        self.script=self.pilot/'sup/digest.sh';self.script.write_text(source);shutil.copy2(ROOT/'sup/patch-id.sh',self.pilot/'sup/patch-id.sh')
        (self.pilot/'deferred-release.sh').write_text('exit 0\n')
        (self.pilot/'sup/review-evidence.py').write_text('import os,sys\nsys.exit(int(os.environ.get("EVIDENCE_RC","1")))\n')
        (self.pilot/'sup/lost-work.py').write_text('import sys\nfrom pathlib import Path\nPath(__file__).with_name("lost-argument").write_text(sys.argv[1])\nif "2026-11-12T12:34:20Z" > sys.argv[1]: print("LOST acknowledged claim")\n')
        for name,text in {'gh':'#!/bin/bash\n[ "${GH_FAIL:-0}" = 1 ] && exit 1\nprintf "%s" "${PR_ROWS:-}"\n',
                          'git':'#!/bin/bash\ncase "$1" in merge-base) echo '+H+' ;; diff) echo patch ;; patch-id) cat >/dev/null; echo "'+PID+' head" ;; esac\n'}.items():
            f=bins/name;f.write_text(text);f.chmod(0o755)
        self.env=dict(os.environ,PATH=str(bins)+':'+os.environ['PATH'],DIGEST_REPO=str(self.repo),DIGEST_STATE=str(self.state))
        (self.pilot/'baloot-log.txt').write_text('');(self.d/'log-offset').write_text('0\n')
        (self.state/'lost-ack').write_text('2026-11-12T12:34:56Z')
    def run_digest(self,**kw):return subprocess.run(['bash',str(self.script)],env=dict(self.env,**kw),capture_output=True,text=True,timeout=30)
    def test_F121_never_carries_patch_equality_or_trusts_head_only(self):
        for old in ['c'*40,H]:
            row=f'7 {old} {PID} https://github.com/review 9 2026-11-12T00:00:00Z\n'
            (self.state/'sup-reviewed').write_text(row)
            r=self.run_digest(PR_ROWS=f'7 {H} prepared title\n')
            self.assertEqual(r.returncode,0,r.stderr);self.assertEqual((self.state/'sup-reviewed').read_text(),row)
            self.assertIn('REVIEW #7',r.stdout);self.assertNotIn('AUTO-OK',r.stdout)
    def test_F134_collection_failure_keeps_cursor(self):
        (self.pilot/'baloot-log.txt').write_text('2026-11-12T12:00:00Z PR #1 merged (ok)\n')
        r=self.run_digest(GH_FAIL='1');self.assertNotEqual(r.returncode,0)
        self.assertEqual((self.d/'log-offset').read_text(),'0\n')
    def test_F134_burst_reports_every_event_before_acknowledging(self):
        log=''.join(f'2026-11-12T12:00:00Z PR #{n} merged (ok)\n' for n in range(1,31))
        (self.pilot/'baloot-log.txt').write_text(log);r=self.run_digest()
        self.assertEqual(r.returncode,0,r.stderr)
        for n in range(1,31):self.assertIn(f'PR #{n} merged (',r.stdout)
        self.assertEqual(int((self.d/'log-offset').read_text()),len(log.encode()))
    def test_F134_output_failure_keeps_cursor_and_followups(self):
        (self.pilot/'baloot-log.txt').write_text('2026-11-12T12:00:00Z PR #1 merged (ok)\n')
        with open('/dev/full','w') as full:
            r=subprocess.run(['bash',str(self.script)],env=self.env,stdout=full,stderr=subprocess.PIPE,text=True,timeout=30)
        self.assertNotEqual(r.returncode,0)
        self.assertEqual((self.d/'log-offset').read_text(),'0\n')
        self.assertIn('MERGED #1',self.run_digest().stdout)
    def test_F138_preserves_full_acknowledgement_timestamp(self):
        r=self.run_digest();self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual((self.pilot/'sup/lost-argument').read_text(),'2026-11-12T12:34:56Z')
        self.assertNotIn('LOST acknowledged',r.stdout)
    def test_F134_partial_append_stays_pending_until_complete(self):
        log=self.pilot/'baloot-log.txt'
        log.write_text('2026-11-12T12:00:00Z PR #42 merg')
        r=self.run_digest();self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual((self.d/'log-offset').read_text(),'0\n')
        with log.open('a') as f:f.write('ed (ok)\n')
        r=self.run_digest();self.assertEqual(r.returncode,0,r.stderr)
        self.assertIn('PR #42 merged (',r.stdout)
        self.assertEqual(int((self.d/'log-offset').read_text()),log.stat().st_size)
