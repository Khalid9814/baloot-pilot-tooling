"""Characterize the final GitHub readback performed by unhold.sh."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from sup.tests.test_audit8_b9_shell import Unhold


class ReleasePostcondition(Unhold):
    def fresh_root(self):
        self.tmp.cleanup()
        self.setUp()

    def configure_readback(self, snapshot, *, change_generation=False):
        gh = self.root/'bin/gh'
        initial = {'state': 'OPEN', 'labels': [{'name': 'autopilot:needs-fix'}]}
        gh.write_text('''#!/bin/bash
printf '%s\\n' "$*" >> "'''+str(self.root/'baloot-state/calls')+'''"
if [[ "$*" == *"pr view"* ]]; then
  n=0; [ ! -f "'''+str(self.root/'baloot-state/view-count')+'''" ] || read -r n < "'''+str(self.root/'baloot-state/view-count')+'''"
  n=$((n+1)); printf '%s\\n' "$n" > "'''+str(self.root/'baloot-state/view-count')+'''"
  if [ "$n" -eq 1 ]; then printf '%s\\n' '''+repr(json.dumps(initial))+''';
  else printf '%s\\n' "$TEST_FINAL_READBACK"; fi
elif [[ "$*" == *"pr edit"* ]] && [ "${TEST_CHANGE_GENERATION:-0}" = 1 ]; then
  printf '\\n# fixture generation change\\n' >> "'''+str(self.root/'unhold.sh')+'''"
fi
''')
        gh.chmod(0o755)
        self.final = json.dumps(snapshot)
        self.change_generation = change_generation

    def run_release(self, bound=False):
        env = dict(os.environ,
                   PATH=str(self.root/'bin')+':'+os.environ['PATH'],
                   TEST_TARGET_STATE='needs-fix', TEST_FINAL_READBACK=self.final,
                   TEST_CHANGE_GENERATION='1' if self.change_generation else '0',
                   BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0')
        args = ['7', 'needs-fix']
        if bound:
            state = self.root/'baloot-state'
            raw = b'7 SCOPE_UPDATE_REQUIRED scripts/a.py\n'
            (state/'ESCALATE-7').write_bytes(raw)
            handled = 'ESCALATE-7.handled-telegram-10'
            (state/'owner-scope-7').write_text(json.dumps(dict(operation='scope', repo='Khalid9814/baloot-platform', pr=7, paths=['scripts/a.py'], evidence_url='fixture')))
            (state/'owner-grants').mkdir(exist_ok=True)
            grant = 'a'*64
            marker = dict(operation='scope', repo='Khalid9814/baloot-platform', pr=7, paths=['scripts/a.py'], evidence_url='fixture')
            (state/'owner-grants'/f'scope-7-{grant}.json').write_text(json.dumps(marker))
            digest = hashlib.sha256(raw).hexdigest()
            from pr_lifecycle import save_release
            save_release(state, 7, dict(operation='scope', paths=['scripts/a.py'], grant=grant, epoch='', escalation_sha256=digest, handled=handled, phase='prepared'))
            args += [grant, '', handled, digest, 'scope', '__SOURCE_GENERATION__']
        with patch.dict(os.environ, env):
            return self.run_(*args)

    def test_bound_and_unbound_reject_invalid_final_readbacks(self):
        bad = [
            ({'state': 'CLOSED', 'labels': [{'name': 'autopilot:needs-fix'}]},
             'release PR is not open and schedulable'),
            ({'state': 'OPEN', 'labels': []}, 'release labels not confirmed'),
            ({'state': 'OPEN', 'labels': [{'name': 'autopilot:prepared'},
                                          {'name': 'autopilot:needs-fix'}]},
             'release labels not confirmed'),
        ]
        for bound in (False, True):
            for snapshot, refusal in bad:
                with self.subTest(bound=bound, snapshot=snapshot):
                    self.fresh_root()
                    self.configure_readback(snapshot)
                    result = self.run_release(bound)
                    self.assertNotEqual(result.returncode, 0, result.stdout+result.stderr)
                    self.assertEqual(result.stderr.strip().splitlines()[-1], f'ValueError: {refusal}')
                    if bound:
                        from pr_lifecycle import release_record
                        self.assertNotEqual(release_record(self.root/'baloot-state', 7)['phase'], 'completed')

    def test_bound_and_unbound_accept_exact_open_target(self):
        for bound in (False, True):
            with self.subTest(bound=bound):
                self.fresh_root()
                self.configure_readback({'state': 'OPEN', 'labels': [{'name': 'autopilot:needs-fix'}]})
                result = self.run_release(bound)
                self.assertEqual(result.returncode, 0, result.stderr)
                if bound:
                    from pr_lifecycle import release_record
                    self.assertEqual(release_record(self.root/'baloot-state', 7)['phase'], 'completed')

    def test_generation_change_during_release_is_refused(self):
        self.fresh_root()
        self.configure_readback({'state': 'OPEN', 'labels': [{'name': 'autopilot:needs-fix'}]}, change_generation=True)
        result = self.run_release()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('tooling generation changed during release', result.stderr)


if __name__ == '__main__':
    unittest.main()
