"""The final guard refreshes only the candidate and recorded owner holders."""
import os; from sup.checks.baloot_source import read_baloot
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
import merge_slot as m


class Budget(unittest.TestCase):
    def test_G056_one_global_scan_then_fresh_target_and_new_approval_holder(self):
        with tempfile.TemporaryDirectory() as td:
            state=Path(td)
            def row(n):return dict(number=n,head='a'*40,prepared=True,held=False,owner_merge=False,
                                   github=n==9,approved=n==9,no_red=True,review_pass=True,up_to_date=True)
            calls=[]
            def collect(repo,state,pr_number=None,early_ask=False):
                calls.append(pr_number)
                return [row(n) for n in ([7] if pr_number is None else [pr_number])]
            args=['--repo',str(state),'--state',str(state),'--pr','7']
            with patch.object(m,'collect',side_effect=collect),patch.object(m,'ruleset_execution',return_value=None),patch.object(m,'final_authorization'):
                self.assertEqual(m.main(['guard',*args]),0)
                # Added since the first scan: final targeted collection must see it.
                (state/'owner-approved-github-9').write_text('new approval')
                rc=m.main(['guard',*args,'--head','a'*40,'--base','b'*40])
                self.assertEqual(rc,12)
            self.assertEqual(calls,[None,7,9])

    def test_G056_final_shell_uses_one_guard_and_yield_on_priority_change(self):
        source=read_baloot(SUP.parent/'baloot.sh')
        start=source.index('  _judged_base=');end=source.index('  if (\n    flock -x 7',start)
        block=source[start:end]
        with tempfile.TemporaryDirectory() as td:
            for rc in (0,12,13,1):
                code=f'''S={td}; W={td}; D={SUP.parent}; pr=7; GATE_SHA={'a'*40}
git() {{ echo {'b'*40}; }}
log() {{ :; }}
merge_slot_yield() {{ echo global-scan; return 1; }}
python3() {{ echo target-guard; return {rc}; }}
'''+block
                r=subprocess.run(['bash','-c',code],text=True,capture_output=True,timeout=10)
                self.assertEqual(r.stdout.count('target-guard'),1,r.stdout+r.stderr)
                self.assertEqual(r.stdout.count('global-scan'),int(rc in (12,13)),r.stdout+r.stderr)
