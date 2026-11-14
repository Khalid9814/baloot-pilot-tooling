"""Execute the slot's real shell functions with only transport calls stubbed."""
import json; from sup.checks.baloot_source import read_baloot
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
H1='a'*40; H2='b'*40; MERGE='c'*40


def source(): return (Path(os.environ['B6_SLOT_SOURCE']).read_text() if 'B6_SLOT_SOURCE' in os.environ else read_baloot(ROOT/'baloot.sh'))
def function(name):
    match=re.search(r'^'+re.escape(name)+r'\(\).*?\n}\n',source(),re.M|re.S)
    if not match: raise AssertionError('missing real function '+name)
    return match[0]


def shell(d,code,functions=(),env=None):
    root=Path(d);(root/'sup').mkdir(exist_ok=True);(root/'sup/gh-status.sh').write_text('exit 1\n')
    from sup.tests.c2_fixture_runtime import install
    install(root/'sup')
    for helper in ('publication_fence.py','primary_evidence.py'):(root/'sup'/helper).write_bytes((ROOT/'sup'/helper).read_bytes())
    (root/'bin').mkdir(exist_ok=True)
    command=root/'bin/gh'
    command.write_text('#!/bin/bash\nif [[ "$*" == api*pulls/7 ]]; then echo \'{"state":"open","head":{"sha":"'+H1+'"}}\'; else echo "$*" >> "$CASE/mutations"; [[ "$*" != "pr edit "* ]] || touch "$CASE/label"; fi\n');command.chmod(0o755)
    pre='S='+repr(d)+'; D=$S; R=fixture/repo; pr=7; W=$S; LOG=$S/log; log() { echo "$*" >> "$LOG"; };\n'
    return subprocess.run(['bash','-c',pre+'\n'.join(function(n) for n in functions)+'\n'+code],text=True,capture_output=True,env=dict(os.environ,CASE=d,PATH=str(root/"bin")+":"+os.environ["PATH"],**(env or {})),timeout=8)


class Slot(unittest.TestCase):
    def test_f032_stale_sendback_has_no_disposition_or_cancellation(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'current').write_text('7 work');(root/'input').write_text('old failure')
            code='''gh() { if [[ "$*" == *headRefOid* ]]; then echo '''+H2+'''; else echo "$*" >> "$S/mutations"; fi; }
send_back checks "$S/input" '''+H1+'\n'
            p=shell(d,code,['send_back']);self.assertEqual(p.returncode,0,p.stderr)
            self.assertFalse((root/'mutations').exists());self.assertTrue((root/'current').exists())
            self.assertFalse((root/'evidence-7.md').exists())

    def test_f032_missing_judged_head_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            code='gh() { echo "$*" >> "$S/mutations"; }; send_back review "$S/input"\n'
            p=shell(d,code,['send_back']);self.assertNotEqual(p.returncode,0);self.assertFalse(Path(d,'mutations').exists())

    def test_f032_matching_head_retains_normal_sendback(self):
        with tempfile.TemporaryDirectory() as d:
            # G012: slot retirement is bound to the matching PR custody.
            root=Path(d);(root/'current').write_text('7 run\n');(root/'input').write_text('failure')
            code='''gh() { if [[ "$*" == *isDraft,headRefOid,labels* ]]; then [ -f "$S/draft" ] && [ -f "$S/label" ] && echo true || echo false; elif [[ "$*" == *headRefOid* ]]; then echo '''+H1+'''; elif [[ "$*" == *isDraft* ]]; then echo false; elif [[ "$*" == api*actions/runs* ]]; then echo 42; else echo "$*" >> "$S/mutations"; case "$*" in 'pr ready '*) touch "$S/draft";; 'pr edit '*) touch "$S/label";; esac; fi; }
send_back checks "$S/input" '''+H1+'\n'
            p=shell(d,code,['send_back']);self.assertEqual(p.returncode,0,p.stderr)
            mutations=(root/'mutations').read_text();self.assertIn('pr ready',mutations);self.assertIn('run cancel 42',mutations);self.assertIn('autopilot:needs-fix',mutations)
            self.assertFalse((root/'current').exists())

    def test_f028_discovered_sdk_stays_on_path(self):
        text=source();start=text.index('for _fr in ');end=text.index('\ndone',start)+5
        # Include the base PATH assignment wherever it is relative to discovery.
        baseline='export PATH=/home/khalid/.npm-global/bin:/usr/local/bin:/usr/bin:/bin'
        pos=text.index(baseline);snippet=(baseline+'\n'+text[start:end] if pos<start else text[start:end]+'\n'+baseline)
        with tempfile.TemporaryDirectory() as d:
            sdk=Path(d,'development/flutter/bin');sdk.mkdir(parents=True)
            for name in ['flutter','dart']:
                (sdk/name).write_text('#!/bin/sh\nexit 0\n');(sdk/name).chmod(0o755)
            p=subprocess.run(['bash','-c',snippet+'\ncommand -v flutter; command -v dart'],env=dict(os.environ,HOME=d),text=True,capture_output=True)
            self.assertEqual(p.returncode,0,p.stderr);self.assertIn(str(sdk/'flutter'),p.stdout)

    def test_f019_unrunnable_priority_does_not_exclude_prepared_fallback(self):
        text=source();start=text.index('for cand in $_ordered; do');end=text.index('\ndone',start)+5
        loop=text[start:end]
        with tempfile.TemporaryDirectory() as d:
            Path(d,'autoreview').mkdir();Path(d,'autoreview/PAUSE').touch()
            code='''_ordered="7 8"; prio=7; _main_health=green; next=""
python3() { return 0; }
bot_state() { echo none; }
gh() { if [[ "$*" == *"--json labels"* ]]; then [ "$3" = 8 ] && echo true || echo false; elif [[ "$*" == *"--json files"* ]]; then echo false; elif [[ "$*" == *headRefOid* ]]; then echo '''+H1+'''; fi; }
'''+loop+'\nprintf "next=%s\\n" "$next"\n'
            p=shell(d,code,['slot_blocker','slot_clear_blocker']);self.assertEqual(p.returncode,0,p.stderr);self.assertIn('next=8',p.stdout)

    def test_f029_intent_recovers_lost_response_and_repairs_only_its_alert(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);alert=root/'enforcement-outside-merges.json'
            alert.write_text(json.dumps(dict(main=MERGE,commits=[MERGE,H2])))
            pr=dict(number=7,merged=True,head={'sha':H1},merge_commit_sha=MERGE)
            code='gh() { printf "%s\\n" "$PR_JSON"; }; slot_merge_intent 7 '+H1+'; slot_merge_reconcile\n'
            p=shell(d,code,['slot_merge_intent','slot_merge_record','slot_merge_reconcile'],{'PR_JSON':json.dumps(pr)})
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual((root/'slot-merged-heads').read_text().split(),[MERGE,'7',H1])
            self.assertEqual(json.loads(alert.read_text())['commits'],[H2])
            self.assertFalse((root/'slot-merge-intent-7.json').exists())

    def test_f029_actual_lost_put_response_repairs_journal_before_freeing_slot(self):
        text=source();start=text.index('  if (\n    flock -x 7',text.index('# Final guard refreshes'))
        end=text.index('\n  exit 0\nfi',start)+len('\n  exit 0')
        actual=text[start:end]
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'current').write_text('7 work')
            payload=dict(number=7,merged=True,head={'sha':H1},merge_commit_sha=MERGE)
            code='''D="$PILOT"
GATE_SHA='''+H1+'''
gh() { if [[ "$*" == *"-X PUT"* ]]; then return 1; elif [[ "$*" == *"--jq .merged"* ]]; then echo true; else echo "$PR_JSON"; fi; }
'''+actual
            names=[n for n in ('slot_merge_intent','slot_merge_record','slot_merge_reconcile') if n+'()' in text]
            p=shell(d,code,names,{'PR_JSON':json.dumps(payload),'PILOT':str(ROOT)})
            self.assertEqual(p.returncode,0,p.stderr)
            # F14 retains the slot until the ordinary merged-PR accounting tick.
            self.assertEqual((root/'current').read_text(), '7 work')
            self.assertTrue((root/'slot-merged-heads').exists())
            self.assertEqual((root/'slot-merged-heads').read_text().split(),[MERGE,'7',H1])

    def test_f029_changed_pr_head_cannot_satisfy_old_intent(self):
        with tempfile.TemporaryDirectory() as d:
            pr=dict(number=7,merged=True,head={'sha':H2},merge_commit_sha=MERGE)
            code='gh() { printf "%s\\n" "$PR_JSON"; }; slot_merge_intent 7 '+H1+'; slot_merge_reconcile\n'
            p=shell(d,code,['slot_merge_intent','slot_merge_record','slot_merge_reconcile'],{'PR_JSON':json.dumps(pr)})
            self.assertEqual(p.returncode,0,p.stderr);self.assertFalse(Path(d,'slot-merged-heads').exists())
            self.assertTrue(Path(d,'slot-merge-intent-7.json').exists())

    def test_f029_unknown_transport_retains_intent_and_does_not_gate_tick(self):
        with tempfile.TemporaryDirectory() as d:
            code='gh() { return 3; }; slot_merge_intent 7 '+H1+'; slot_merge_reconcile; echo tick-continues\n'
            p=shell(d,code,['slot_merge_intent','slot_merge_record','slot_merge_reconcile'])
            self.assertEqual(p.returncode,0,p.stderr);self.assertIn('tick-continues',p.stdout)
            self.assertTrue(Path(d,'slot-merge-intent-7.json').exists());self.assertFalse(Path(d,'slot-merged-heads').exists())

    def test_f029_intent_precedes_put_and_recovery_precedes_observer(self):
        text=source()
        self.assertLess(text.index('slot_merge_intent "$pr" "$GATE_SHA"'), text.index('gh api -X PUT'))
        self.assertLess(text.index('slot_merge_reconcile\n'),text.index('merge_enforcement.py" observe'))


if __name__=='__main__': unittest.main()
