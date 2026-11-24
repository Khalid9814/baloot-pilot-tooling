"""Adoption refresh regression for the initial-publication fixtures."""
import json
import os
from pathlib import Path
import subprocess
import textwrap

ROOT=Path(__file__).resolve().parents[3]
SUP=ROOT/'sup'
class ClaimRefreshBehavior:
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
