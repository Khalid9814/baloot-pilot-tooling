"""Heartbeat cleanup regression mixed into the initial publication entry tests."""
import os
from pathlib import Path
import subprocess
import time

ROOT=Path(__file__).resolve().parents[3]


class InitialPublicationHeartbeat:
    def test_initial_disposition_stops_heartbeat_and_returns_without_waiting(self):
        claims=(ROOT/'sup/prep/claims.sh').read_text()
        claims=claims.replace('claim_pr() {','claim_pr_impl() {',1)
        publication=(ROOT/'sup/prep/initial-publication.sh').read_text()
        marker=self.state/('.claim-heartbeat-7-'+'a'*32+'.failed')
        pid_file=self.root/'heartbeat.pid'
        stdout_file=self.root/'heartbeat.stdout'
        stderr_file=self.root/'heartbeat.stderr'
        script='''
D="$DROOT"
S="$STATE"
BALOOT_HOST=khalidWorks
CLAIM_HEARTBEAT_SECONDS=30
CLAIM_GENERATION='aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
CLAIM_TOKEN='bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'
bash() {
  if [ "$1" = "$D/sup/claim.sh" ]; then
    shift
    case "$1" in
      claim-repair-leased-v1)
        printf '%s\\n' \
        '{"holder":{"claim_generation":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},"token":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}'
        return 0 ;;
      renew|release)
        return 0
        ;;
    esac
  fi
  return 2
}
'''+claims+'''
claim_pr() {
  if ! claim_pr_impl "$@"; then
    return
  fi
  printf '%s\\n' "$CLAIM_HEARTBEAT_PID" > "$PID_FILE"
  readlink "/proc/$CLAIM_HEARTBEAT_PID/fd/1" > "$STDOUT_FILE"
  readlink "/proc/$CLAIM_HEARTBEAT_PID/fd/2" > "$STDERR_FILE"
}
claim_fence() {
  return 0
}
gate_failed() {
  return 0
}
mark_prepared() {
  return 0
}
repair_round_complete() {
  return 0
}
'''+publication+'''
initial_pr_disposition 7 0
'''
        started = time.monotonic()
        result = subprocess.run(
            ['bash', '-c', script],
            cwd=self.repo,
            env=dict(
                self.env,
                DROOT=str(ROOT),
                STATE=str(self.state),
                PID_FILE=str(pid_file),
                STDOUT_FILE=str(stdout_file),
                STDERR_FILE=str(stderr_file),
            ),
            capture_output=True,
            text=True,
            timeout=4,
        )
        elapsed=time.monotonic()-started
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertLess(elapsed,3)
        pid=int(pid_file.read_text())
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        self.assertEqual(stdout_file.read_text().strip(),'/dev/null')
        self.assertEqual(stderr_file.read_text().strip(),'/dev/null')
        self.assertFalse(marker.exists())
        self.assertFalse(marker.with_suffix('.stop').exists())

    def test_all_prep_claim_release_paths_use_the_heartbeat_aware_releaser(self):
        claims=(ROOT/'sup/prep/claims.sh').read_text()
        start=claims.index('release_pr() {')
        end=claims.index('\n}',start)
        release=claims[start:end]
        self.assertIn('kill "$CLAIM_HEARTBEAT_PID"',release)
        self.assertIn('wait "$CLAIM_HEARTBEAT_PID"',release)
        self.assertIn('CLAIM_HEARTBEAT_STOP',release)
        self.assertIn('CLAIM_HEARTBEAT_FILE',release)
        claim=claims[claims.index('claim_pr() {'):claims.index('\nrelease_pr() {')]
        self.assertEqual(claim.count('release_pr "$1"'),2)
        initial=(ROOT/'sup/prep/initial-publication.sh').read_text()
        self.assertIn('release_pr "$pr" || rc=1',initial)
        for name in ('initial-publication.sh','select-work.sh','recover-publication.sh'):
            source=(ROOT/'sup/prep'/name).read_text()
            self.assertNotRegex(source,r'claim\.sh[" ]+release')
        select=(ROOT/'sup/prep/select-work.sh').read_text()
        recovery=(ROOT/'sup/prep/recover-publication.sh').read_text()
        self.assertIn('release_pr "${_initial_disposition_pr:-}"',select)
        self.assertIn('release_pr "${fixpr:-}"',recovery)
        self.assertIn('release_pr "${adopt:-}"',recovery)

