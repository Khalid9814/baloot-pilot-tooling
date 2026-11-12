"""Real review bridge blocks and generated policy; no actual reviewers or GitHub."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class ReviewFlow(unittest.TestCase):
    def test_a4_3_deferred_threads_stay_visible_in_actual_job_message(self):
        text = (ROOT / 'baloot-autoreview-cloud.sh').read_text()
        a = text.index('  jobmsg=$(printf'); b = text.index('\n  # Lesson 282', a)
        script = "n=7; h=" + 'a'*40 + "; rounds=4; _lhead=fixture; _lessons=fixture\n" + text[a:b] + '\nprintf "%s" "$jobmsg"\n'
        result = subprocess.run(['bash', '-c', script], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('MUST reply to and RESOLVE', result.stdout)
        self.assertIn('leave the thread OPEN', result.stdout)
        self.assertIn('both agents', result.stdout)

    def test_a4_4_mandatory_gates_are_exempt_from_convergence_in_permanent_policy(self):
        system = (ROOT / 'autoreview/cloud/system.md').read_text()
        self.assertIn('Mandatory gates always block', system)
        for gate in ('scope', 'size', 'freshness', 'CI consumer', 'governance'):
            self.assertIn(gate, system.split('Mandatory gates always block', 1)[1].split('\n', 1)[0])

    def test_a4_6_local_reviewer_selects_unlabelled_new_slot_head(self):
        text = (ROOT / 'baloot-autoreview.sh').read_text()
        start = text.index('  case ",$l,"'); end = text.index('  touch "$AR/run-', start)
        block = text[start:end]
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); (root / 'done').mkdir()
            script = '''AR="$1"; A="$1"; S="$1"; slot=7
bash() { return 1; }
while read -r n h l; do
''' + block + '\necho selected-$n; done <<< "7 ' + 'a'*40 + ' other"\n'
            result = subprocess.run(['bash', '-c', script, '_', d], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), 'selected-7')

    def test_a4_10_stale_changes_is_discarded_before_any_label_or_evidence_write(self):
        text = (ROOT / 'baloot-autoreview-cloud.sh').read_text()
        start = text.index('for b in "$C"/busy/*'); end = text.index('  v=$(printf', start)
        block = text[start:end]
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); (root / 'busy').mkdir(); (root / 'deferred').mkdir(); (root / 'done').mkdir()
            busy = root / 'busy/session'; busy.write_text('7 ' + 'a'*40 + ' 1\n')
            script = '''C="$1"; AR="$1"; R=fixture; now=2
log() { :; }
gh() { case "$*" in *comments*) printf '%s' '[[{"body":"Claude review CHANGES REQUESTED at head aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}]]';; *) printf '%s' '{"state":"closed","head":{"sha":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}}' | jq -r "${@: -1}";; esac; }
''' + block + '\necho APPLIED; done\n'
            result = subprocess.run(['bash', '-c', script, '_', d], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn('APPLIED', result.stdout)
            self.assertFalse(busy.exists())

    def test_a4_7_rejected_evidence_is_not_accepted_by_a_bare_cached_head(self):
        text = (ROOT / 'baloot-autoreview.sh').read_text()
        start = text.index('  case ",$l,"'); end = text.index('  touch "$AR/run-', start)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); (root / 'done').mkdir()
            (root / 'sup-reviewed').write_text('7 ' + 'a'*40 + ' legacy-cache\n')
            script = '''AR="$1"; A="$1"; S="$1"; slot=99
bash() { return 1; }
while read -r n h l; do
''' + text[start:end] + '\necho selected-$n; done <<< "7 ' + 'a'*40 + ' autopilot:prepared"\n'
            result = subprocess.run(['bash', '-c', script, '_', d], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), 'selected-7')
