"""One authoritative full-head bot attempt; real shell consumer, fake GitHub."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from merge_producer import BOT, source_pass

HEAD = 'a' * 40


def comment(status, findings=None, receipt=True, head=HEAD, cid=2, stamp='2026-11-12T00:02:00Z'):
    body = '<!-- codex-review-state:v1 ' + json.dumps(dict(code_review=dict(
        commit_sha=HEAD, status=status, has_unresolved_findings=findings))) + ' -->\n'
    if receipt:
        body += '<!-- codex-review-receipt:v1 -->\n**Reviewed commit:** `' + head + '`\nI did not find any major issues.'
    return dict(id=cid, body=body, user=dict(login=BOT), created_at=stamp, updated_at=stamp)


class BotAttempt(unittest.TestCase):
    def shell(self, comments):
        # Cloud caller sets A, not D: shared bot adjudication resolves its own source.
        script = '''set -u
A="$1"; unset D; R=fixture
gh() { cat "$BOT_COMMENTS"; }
source "$A/mergegate.sh"
bot_state 7 "$2"
'''
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'comments.json'; path.write_text(json.dumps([comments]))
            r = subprocess.run(['bash', '-c', script, '_', str(SUP.parent), HEAD],
                env=dict(os.environ, BOT_COMMENTS=str(path)), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def test_a1_10_pending_never_falls_back_to_same_body_old_receipt(self):
        c = comment('in_progress')
        self.assertFalse(source_pass(c, HEAD, 'Codex'))
        self.assertEqual(self.shell([c]), 'none')

    def test_a1_10_completed_receipt_requires_full_head_and_attempt(self):
        for c in (comment('completed', head=HEAD[:8]),
                  dict(comment('completed'), body=comment('completed')['body'].split('-->\n', 1)[1])):
            with self.subTest(c=c):
                self.assertFalse(source_pass(c, HEAD, 'Codex'))
                self.assertEqual(self.shell([c]), 'none')
        for findings in (False, None):
            c = comment('completed', findings)
            self.assertTrue(source_pass(c, HEAD, 'Codex'))
            self.assertEqual(self.shell([c]), 'clean')
        self.assertEqual(self.shell([comment('completed', True)]), 'findings')

    def test_a1_10_edited_pending_summary_revokes_newer_created_old_receipt(self):
        pending = comment('in_progress', cid=1)
        pending['created_at'] = '2026-11-12T00:00:00Z'
        old = comment('completed', False, cid=2, stamp='2026-11-12T00:01:00Z')
        self.assertEqual(self.shell([pending, old]), 'none')

    def test_completed_null_state_accepts_only_later_full_head_receipt(self):
        state=comment('completed',receipt=False,cid=1)
        receipt=comment('completed',cid=2,stamp='2026-11-12T00:03:00Z')
        receipt['body']=receipt['body'].split('-->\n',1)[1]
        self.assertEqual(self.shell([state,receipt]),'clean')
        self.assertTrue(source_pass(state,HEAD,'Codex',[state,receipt]))
        receipt['body']=receipt['body'].replace(HEAD,HEAD[:8])
        self.assertEqual(self.shell([state,receipt]),'none')

    def test_a1_10_receipt_before_latest_state_cannot_certify_it(self):
        old = comment('completed')['body']
        c = comment('completed', receipt=False)
        c['body'] = old + '\n' + c['body']
        self.assertFalse(source_pass(c, HEAD, 'Codex'))
        self.assertEqual(self.shell([c]), 'none')
