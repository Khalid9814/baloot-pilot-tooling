"""External commit statuses join the real check adjudicator's inventory."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]


class CommitStatuses(unittest.TestCase):
    def judge(self, rows, failed=False):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); (root / 'data').write_text(json.dumps(rows))
            gh = root / 'gh'; gh.write_text('#!'+sys.executable+'\n'+r'''
import json,os,subprocess,sys
args=sys.argv[1:]; path=args[1]
if '/statuses?' in path:
 if os.environ.get('FAIL_STATUSES')=='1':sys.exit(1)
 data=json.load(open(os.environ['STATUS_DATA']))
elif '/actions/runs?' in path:data={'workflow_runs':[]}
elif '/check-runs?' in path:data={'check_runs':[]}
else:sys.exit('unexpected endpoint '+path)
query=args[args.index('--jq')+1]
r=subprocess.run(['jq','-r',query],input=json.dumps(data),text=True)
sys.exit(r.returncode)
'''); gh.chmod(0o755)
            return subprocess.run(['bash', str(SUP / 'checks-judge.sh'), 'a'*40], env=dict(os.environ, PATH=str(root)+':'+os.environ['PATH'], STATUS_DATA=str(root / 'data'), FAIL_STATUSES=str(int(failed))), capture_output=True, text=True)

    def row(self, state, context='external', stamp='2026-11-12T10:00:00Z', ident=1):
        return dict(state=state, context=context, created_at=stamp, id=ident, creator={'login':'ci-bot'}, target_url='https://ci.local/result')

    def test_F014_failed_pending_success_and_error_statuses_are_visible(self):
        rows = [self.row(state, state) for state in ['failure', 'pending', 'success', 'error']]
        result = self.judge(rows)
        self.assertEqual(result.returncode, 0, result.stderr)
        output = {cols[0]: cols[1:] for cols in (line.split('\t') for line in result.stdout.splitlines())}
        self.assertEqual(set(output), {'ci-bot / '+state for state in ['failure', 'pending', 'success', 'error']})
        self.assertEqual(output['ci-bot / failure'][:2], ['completed', 'failure'])
        self.assertEqual(output['ci-bot / error'][:2], ['completed', 'failure'])
        self.assertEqual(output['ci-bot / pending'][:2], ['pending', ''])
        self.assertEqual(output['ci-bot / success'][:2], ['completed', 'success'])

    def test_F014_newest_status_is_selected_with_id_tiebreak(self):
        result = self.judge([self.row('success', ident=1), self.row('pending', ident=2)])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('\tpending\t\t', result.stdout)
        self.assertEqual(len(result.stdout.splitlines()), 1)

    def test_F014_status_api_failure_is_not_an_empty_success(self):
        self.assertEqual(self.judge([], failed=True).returncode, 2)


if __name__ == '__main__':
    unittest.main()
