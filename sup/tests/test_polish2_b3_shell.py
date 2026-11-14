"""Execute B3 shell paths with fixture-only transports, retaining real policy."""
import json; from sup.checks.baloot_source import read_baloot
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
HEAD = 'a'*40


def function(name):
    match = re.search(r'^'+re.escape(name)+r'\(\).*?\n}\n', read_baloot(ROOT/'baloot.sh'), re.M|re.S)
    return match[0] if match else ''


class SlotEvidence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def shell(self, code, env=None):
        prefix = f'D={ROOT}; W={self.root}; S={self.root}; R=Khalid9814/baloot-platform; pr=7; log() {{ echo "$*" >&2; }};\n'
        return subprocess.run(['bash', '-c', prefix+code], text=True, capture_output=True, timeout=10,
                              env=dict(os.environ, **(env or {})))

    def test_g062_early_judgment_uses_the_same_attempt_inventory_as_final(self):
        sup = self.root/'tools/sup'
        sup.mkdir(parents=True)
        (sup/'checks-judge.sh').write_text('printf "%s" "$CHECKS"\n')
        # The real early path must ignore its stale failed GraphQL rollup.
        text = read_baloot(ROOT/'baloot.sh')
        start = text.index('  # Supervisor 2026-10-30 (root fix, #1761') if '  # Supervisor 2026-10-30 (root fix, #1761' in text else text.index('  _ci=$(slot_checks')
        stop = text.index('  fixes=$(cat "$S/fix"', start)
        block = text[start:stop]
        code = function('slot_checks')+f'''
esha={HEAD}; REQ='["quality"]'
info='{{"headRefOid":"{HEAD}","statusCheckRollup":[{{"name":"quality","status":"COMPLETED","conclusion":"FAILURE"}}]}}'
# Keep the real Python helper import while stubbing only the inventory transport.
bash() {{ if [[ "$1" == */checks-judge.sh ]]; then printf '%s' "$CHECKS"; else command bash "$@"; fi; }}
'''+block+'\nprintf "%s %s\\n" "$failed" "$green"\n'
        from sup.tests.ci_fixture import install
        checks=install(self.root,HEAD)
        p = self.shell(code, dict(CHECKS=checks))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), '0 true')

    def test_g070_paginate_before_filter_and_use_that_inventory_for_evidence(self):
        pages = [[dict(id=i, original_commit_id='b'*40, body='old', path='old.txt') for i in range(100)],
                 [dict(id=101, original_commit_id=HEAD, body='AssertionError: later-page finding', path='src/a.ts', line=4)]]
        env = dict(PAGES=json.dumps(pages))
        code = function('slot_findings_inventory')+function('slot_findings_evidence')+f'''
gh() {{ [[ "$*" == *--paginate* && "$*" == *--slurp* ]] || return 88; printf '%s' "$PAGES"; }}
slot_findings_inventory 7 {HEAD} "$W/findings.json" || exit $?
test "$(jq length "$W/findings.json")" = 1 || exit 89
slot_findings_evidence 7 {HEAD} "$W/findings.json"
'''
        p = self.shell(code, env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('later-page finding', p.stdout)
        self.assertIn('src/a.ts:4', p.stdout)
        self.assertIn('pulls/comments/101', p.stdout)
        self.assertNotIn('old.txt', p.stdout)

    def test_g070_truncation_keeps_each_finding_id_and_retrieval(self):
        rows = [dict(id=i, original_commit_id=HEAD, body='long assertion '+('x'*13000), path=f'src/{i}.ts', line=i) for i in (101, 102)]
        (self.root/'findings.json').write_text(json.dumps(rows))
        p = self.shell(function('slot_findings_evidence')+f'\nslot_findings_evidence 7 {HEAD} "$W/findings.json"\n')
        self.assertEqual(p.returncode, 0, p.stderr)
        for i in (101, 102):
            self.assertIn(f'src/{i}.ts', p.stdout)
            self.assertIn(f'pulls/comments/{i}', p.stdout)
        self.assertLess(len(p.stdout), 14000)

    def test_g070_real_draft_sendback_retains_later_page_finding_and_releases_slot(self):
        text = read_baloot(ROOT/'baloot.sh')
        start = text.index('        # Fresh findings') if '        # Fresh findings' in text else text.index('        fresh_out=')
        stop = text.index('        send_back review "$W/bot-findings.txt" "$dsha"; exit 0 ;;', start)
        block = text[start:stop]+'        send_back review "$W/bot-findings.txt" "$dsha"; exit 0\n'
        (self.root/'sup').mkdir()
        (self.root/'current').write_text('7 work\n')
        pages = [[dict(id=i, original_commit_id='b'*40, body='old', path='old.ts') for i in range(100)],
                 [dict(id=101, original_commit_id=HEAD, body='AssertionError: actual later-page repair', path='src/new.ts', line=4)]]
        (self.root/'bin').mkdir()
        gh=self.root/'bin/gh'
        gh.write_text('''#!/bin/bash
case "$*" in
  api*) echo '{"state":"open","head":{"sha":"'''+HEAD+'''"}}';;
  'pr edit '*) touch "$FIXTURE/label"; echo "$*" >> "$FIXTURE/mutations";;
  *) exit 88;;
esac
''')
        gh.chmod(0o755)
        code = function('send_back')+function('slot_findings_inventory')+function('slot_findings_evidence')+f'''
dsha={HEAD}
bash() {{ return 1; }} # outage observer's documented 1; no P2 deferral
gh() {{
  # G012: verify both remote mutations before releasing the slot.
  if [[ "$*" == *isDraft,headRefOid,labels* ]]; then [ -f "$W/draft" ] && [ -f "$W/label" ] && echo true || echo false
  elif [[ "$*" == *isDraft* ]]; then echo false
  elif [[ "$*" == 'pr ready '* ]]; then touch "$W/draft"; echo "$*" >> "$W/mutations"
  elif [[ "$*" == 'pr edit '* ]]; then touch "$W/label"; echo "$*" >> "$W/mutations"
  elif [[ "$*" == *headRefOid* ]]; then echo {HEAD}
  elif [[ "$*" == *pulls/7/comments* && "$*" == *--slurp* ]]; then echo "$PAGES"
  elif [[ "$*" == *pulls/7/comments* && "$*" == *--paginate* ]]; then echo 101
  elif [[ "$*" == *pulls/7/comments* || "$*" == *actions/runs* ]]; then :
  else echo "$*" >> "$W/mutations"; fi
}}
'''+block
        p = self.shell(code, dict(PAGES=json.dumps(pages),FIXTURE=str(self.root),PATH=str(self.root/'bin')+os.pathsep+os.environ['PATH']))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('actual later-page repair', (self.root/'evidence-7.md').read_text())
        self.assertIn('autopilot:needs-fix', (self.root/'mutations').read_text())
        self.assertFalse((self.root/'current').exists())

    def test_g009_shell_pins_judged_base_before_priority_recollection(self):
        text = read_baloot(ROOT/'baloot.sh')
        start = text.index('  _judged_base=') if '  _judged_base=' in text else text.index('  python3 "$D/sup/merge_enforcement.py" merge ')
        stop = text.index('  if (', start)
        code = f'''GATE_SHA={HEAD}; origin_base={'b'*40}
git() {{ echo "$origin_base"; }}
merge_slot_yield() {{ origin_base={'c'*40}; }}
python3() {{ if [[ "$*" == *merge_slot.py* ]]; then printf '%s\\n' "$*" > "$W/final-args"; fi; }}
'''+text[start:stop]
        p = self.shell(code)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('--base '+'b'*40, (self.root/'final-args').read_text())


if __name__ == '__main__': unittest.main()
