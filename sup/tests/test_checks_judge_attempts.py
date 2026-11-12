"""Lesson 351: duplicate external check attempts are ambiguous only when they disagree."""
import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

JUDGE = Path(__file__).resolve().parents[1] / 'checks-judge.sh'


def run_judge(check_runs):
    d = Path(tempfile.mkdtemp())
    fake = d / 'gh'
    data = d / 'checks.json'
    data.write_text(json.dumps(check_runs))
    # Fake gh: no workflow runs, the given external check runs, no statuses.
    fake.write_text(f"""#!/bin/bash
case "$*" in
  *actions/runs*) [[ "$*" == *--jq* ]] && exit 0; echo '{{"workflow_runs":[]}}' ;;
  *check-runs*) cat {data} ;;
  *statuses*) exit 0 ;;
  *) exit 0 ;;
esac
""")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    env = dict(os.environ, PATH=f'{d}:{os.environ["PATH"]}', HOME=str(d))
    return subprocess.run(['bash', str(JUDGE), 'a' * 40], capture_output=True, text=True, env=env, timeout=60)


def run(app_id, name, status, conclusion, rid):
    return dict(id=rid, name=name, status=status, conclusion=conclusion, html_url='u%d' % rid,
                app=dict(id=app_id, slug='vercel'), check_suite=dict(id=rid + 1000))


class Attempts(unittest.TestCase):
    def test_identical_attempts_are_one_outcome(self):
        r = run_judge([run(8, 'Vercel Preview Comments', 'completed', 'success', 1),
                       run(8, 'Vercel Preview Comments', 'completed', 'success', 2)])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.count('Vercel Preview Comments'), 1)

    def test_disagreeing_attempts_fail_closed(self):
        r = run_judge([run(8, 'Vercel Preview Comments', 'completed', 'success', 1),
                       run(8, 'Vercel Preview Comments', 'completed', 'failure', 2)])
        self.assertEqual(r.returncode, 2)
        self.assertIn('ambiguous external check attempts', r.stderr)

    def test_pending_attempt_disagrees_with_completed(self):
        r = run_judge([run(8, 'X', 'completed', 'success', 1), run(8, 'X', 'in_progress', None, 2)])
        self.assertEqual(r.returncode, 2)


if __name__ == '__main__':
    unittest.main()
