"""Heartbeat cleanup regression mixed into the initial publication entry tests."""
import json
import os
from pathlib import Path
import subprocess
import textwrap
import time

ROOT=Path(__file__).resolve().parents[3]
SUP=ROOT/'sup'
CLAIM=SUP/'claim.sh'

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

class ClaimRefreshBehavior:
    def test_sknana_renew_accepts_live_publication(self):
        env = dict(os.environ, BALOOT_STATE=str(self.state))
        def run(*args, **kwargs):
            return subprocess.run(['bash', str(CLAIM), *args], env=env,
                                  capture_output=True, text=True, timeout=20, **kwargs)
        claim = run('claim-repair-leased-v1', '7', 'sknana', '4321', 'remote-boot', '123.0')
        self.assertEqual(claim.returncode, 0, claim.stderr)
        lease = json.loads(claim.stdout)
        identity = json.loads((self.state/'claimlock-7/identity.json').read_bytes())
        generation = lease['holder']['claim_generation']
        publication = dict(host='sknana', generation=generation, identity=identity)
        (self.state/'publication-7.json').write_text(json.dumps(publication))
        census = dict(complete=True, generated=time.time(), boot='remote-boot', processes={'4321': 123.0})
        (self.state/'sknana-working.json').write_text(json.dumps(census))
        renewed = run('renew', '7', 'sknana', '4321', generation, input=lease['token'])
        self.assertEqual(renewed.returncode, 0, renewed.stderr)
    def test_adopt_refresh_installs_exact_central_bytes_before_label(self):
        worker = b'central worker bytes\nwith exact newline\n'
        snapshot = self.root/'central-snapshot.json'
        snapshot.write_text(json.dumps(dict(pr='7', sha256='0'*64, records={}), sort_keys=True)+'\n')
        events = self.root/'refresh-events'
        fake_ssh = self.root/'fake-ssh'
        fake_ssh.write_text('#!/bin/sh\ncat "$CENTRAL_SNAPSHOT"\n')
        fake_ssh.chmod(0o755)
        region = (SUP/'prep/select-work.sh').read_text()
        start = region.index('if [ -n "$adopt" ] && ! claim_pr "$adopt"; then')
        end = region.index('\nfi\n[ -z "$INITIAL_PENDING"', start)+3
        shell = textwrap.dedent('''\
            source "$PILOT/sup/prep/claims.sh"
            claim_pr() { return 0; }
            claim_fence() {
              return 0
            }
            gh() { printf 'label\\n' >> "$REFRESH_EVENTS"; }
            python3() {
              if [ "$2" = baseline ]; then
                printf '%s\\n' "$BASELINE"
              elif [ "$2" = install-if-current ]; then
                [ "$(cat "$6")" = "$BASELINE" ] && cmp "$3" "$CENTRAL_SNAPSHOT" || return 1
                printf 'central worker bytes\\nwith exact newline\\n' > "$4/evidence-$5.md"
                printf 'install\\n' >> "$REFRESH_EVENTS"
              elif [ "$1" = - ]; then
                return 0
              else
                command python3 "$@"
              fi
            }
            if [ "$SLOT" != "$QUEUE_SLOT" ] || [ "$QIDLE" = 1 ]; then
        ''')+region[start:end]
        baseline = json.dumps(dict(version=1, pr='7', members={}, revision='0'*64))
        result = subprocess.run(
            ['bash', '-c', shell], env=dict(
                os.environ, PILOT=str(ROOT), D=str(self.root), S=str(self.state),
                KW_S=str(self.state), BALOOT_HOST='sknana', adopt='7', fixpr='',
                CLAIM_GENERATION='d', SLOT='1', QUEUE_SLOT='6', QIDLE='1',
                CENTRAL_SNAPSHOT=str(snapshot), REFRESH_EVENTS=str(events), KW_SSH=str(fake_ssh), BASELINE=baseline),
            capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.state/'evidence-7.md').read_bytes(), worker)
        rows = events.read_text().splitlines()
        self.assertLess(rows.index('install'), rows.index('label'))
