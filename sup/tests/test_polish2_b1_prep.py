"""Offline behavioral probes; never execute the live pilot entry point."""
from sup.tests.support.prep_source import read_prep
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from sup.tests.c2_fixture_runtime import prefix,install

ROOT = Path(__file__).resolve().parents[2]
PREP = Path(os.environ.get('POLISH2_B1_PREP', ROOT / 'prep.sh'))


def function(name):
    match = re.search(r'^' + re.escape(name) + r'\(\) \{.*?^\}', read_prep(PREP), re.M | re.S)
    if match:
        return prefix(name,read_prep(PREP))+match.group(0)
    # Relocated old entry blocks allow a true behavioral red run against 539e9b1.
    source = read_prep(PREP)
    if name == 'c21_review':
        start = source.index('    local lfile="/home/khalid/work/codex-tasks/pr$pr-luna-prereview.md"')
        end = source.index('\n  fi\n  log "PR #$pr pre-review model=', start)
        block = source[start:end].replace('/home/khalid/work/codex-tasks/pr$pr-luna-prereview.md', '$W/old-review.md')
        return 'c21_review() { local pr=$1 review_head=$2;\n' + block + '\n}'
    if name == 'la_load_pr':
        return 'la_load_pr() { local fixpr=$1; LA_TC=$(la_get "by-pr/$fixpr" | head -1 | tr -cd "A-Za-z0-9._-"); if [ -n "$LA_TC" ] && la_get "$LA_TC/latest.md" > ".autopilot/$LA_TC-libadmit.md" && [ -s ".autopilot/$LA_TC-libadmit.md" ]; then :; fi; }'
    return f'{name}() {{ echo missing-{name} >&2; return 99; }}' 


def section(start, end):
    source = read_prep(PREP)
    return source[source.index(start):source.index(end, source.index(start))]


class Prep(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for directory in ('state', 'work', 'repo/.autopilot', 'tools/sup', 'archive/by-pr', 'bin', 'tools/rules'):
            (self.root / directory).mkdir(parents=True)
        for name in ('reuse-before-invent.md', 'library-docs.md', 'before-push.md', 'heavy-check-lock.md', 'standing-lessons.md'):
            (self.root / 'tools/rules' / name).touch()
        self.repo = self.root / 'repo'
        (self.root / 'work/repo').symlink_to(self.repo)
        install(self.root/'tools/sup')
        (self.root/'tools/sup/queue_readiness.py').write_text('raise SystemExit(0)\n') # other cases exercise reservation lifetime; c3 covers the full readiness evaluator
        self.sh('git init -q; git config user.email fixture@example.invalid; git config user.name Fixture; '
                'echo initial > source; git add source; git commit -qm initial; '
                'git update-ref refs/remotes/origin/main HEAD')

    def sh(self, script, **env):
        pre = '''set -uo pipefail
S="$CASE/state"; W="$CASE/work"; D="$CASE/tools"; LA_ARCH="$CASE/archive"
SLOT=2; R=fixture; MODEL=fixture; DOCS_FLAGS=(); KW_SSH=false
log(){ echo "$*" >> "$S/events"; }
wake_sup(){ echo "wake $*" >> "$S/events"; }
gh(){ echo "gh $*" >> "$S/events"; case "$*" in *"--json title,body,headRefName"*) printf '[]';; esac; }
'''
        return subprocess.run(['bash', '-c', pre + script], cwd=self.repo, capture_output=True, text=True,
                              env=dict(os.environ, CASE=str(self.root), **env))

    def funcs(self, *names):
        return '\n'.join(function(name) for name in names) + '\n'

    def events(self):
        path = self.root / 'state/events'
        return path.read_text() if path.exists() else ''

    def test_G016_failed_launch_cannot_reuse_old_review(self):
        (self.root / 'work/old-review.md').write_text('NO FINDINGS\n')
        p = self.sh(self.funcs('c21_review') + '''
timeout(){ return 9; }
c21_review 7 "$(git rev-parse HEAD)"
''')
        self.assertNotEqual(p.returncode, 0)
        self.assertNotIn('recorded', self.events())
        self.assertIn('infra', self.events().lower())

    def test_G016_completed_review_is_bound_to_head_and_unique(self):
        accounting = self.root / 'tools/sup/launch_accounting.py'
        accounting.write_text((ROOT / 'sup/launch_accounting.py').read_text())
        p = self.sh(self.funcs('c21_review') + '''
timeout(){
  local out= arg
  while [ "$#" -gt 0 ]; do
    if [ "$1" = -o ]; then shift; out=$1; fi
    shift
  done
  printf 'NO FINDINGS\\n' > "$out"; echo 'session id: current'
}
c21_review 7 "$(git rev-parse HEAD)" || exit 1
first=$RB_LUNA
c21_review 7 "$(git rev-parse HEAD)" || exit 2
[ "$first" != "$RB_LUNA" ] || exit 3
[ "$(cat "$RB_LUNA.head")" = "$(git rev-parse HEAD)" ]
''')
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_G016_head_movement_and_missing_launch_evidence_refuse_review(self):
        (self.root / 'tools/sup/launch_accounting.py').write_text((ROOT / 'sup/launch_accounting.py').read_text())
        for command in (':', "git commit --allow-empty -qm moved; echo 'session id: current'"):
            with self.subTest(command=command):
                p = self.sh(self.funcs('c21_review') + '''
timeout(){ while [ "$1" != -o ]; do shift; done; shift; echo 'NO FINDINGS' > "$1";
''' + command + '''
}
c21_review 7 "$(git rev-parse HEAD)"
''')
                self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_G016_internal_review_switch_cannot_skip_required_c21(self):
        (self.repo / 'scripts').mkdir()
        (self.repo / 'scripts/verify-fixture.py').write_text('changed')
        (self.root / 'state/internal-review-off').touch()
        self.sh('git add scripts; git commit -qm verifier; git update-ref refs/remotes/origin/master HEAD')
        review = function('prereview').replace('/home/khalid/work/baloot-autopilot3/baloot-state/internal-review-off', '$S/internal-review-off')
        p = self.sh(review + r'''
author_selfcheck(){ :; }; publication_gate(){ :; }; published_head_matches(){ :; }
pilot_patch_id(){ echo aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa; }
rb_start(){ :; }; c21_review(){ return 2; }; standing_guidance(){ return 1; }
gpush(){ :; }; REVIEW_MODEL=fixture
codex_run(){ echo 'VERDICT: APPROVE' > "$3"; }
prereview 7
''')
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertFalse((self.root / 'state/approved-7').exists())

    def test_G019_modern_missing_mapping_stops_before_writer(self):
        p = self.sh(self.funcs('la_get', 'la_load_pr') + '''
gh(){ echo '2026-11-12T00:00:00Z'; }
la_load_pr 7 || exit 1
echo WRITER
''')
        self.assertNotIn('WRITER', p.stdout)
        self.assertNotEqual(p.returncode, 0)

    def test_G019_explicit_legacy_and_valid_modern_record(self):
        p = self.sh(self.funcs('la_get', 'la_load_pr') + '''
gh(){ echo '2026-11-09T00:00:00Z'; }
la_load_pr 7 || exit 1
[ -s "$W/admission-legacy-7" ]
''')
        self.assertEqual(p.returncode, 0, p.stderr)
        task = self.root / 'archive/TASK-7'
        task.mkdir()
        content = b'NONE: fixture\n'
        (task / 'latest.md').write_bytes(content)
        (task / 'latest.meta').write_text('task_code: TASK-7\nsha256: ' + hashlib.sha256(content).hexdigest() + '\n')
        (self.root / 'archive/by-pr/7').write_text('TASK-7\n')
        script = self.funcs('la_get', 'la_load_pr') + '''
gh(){ echo '2026-11-12T00:00:00Z'; }
la_load_pr 7 || exit 1
[ "$LA_TC" = TASK-7 ] && cmp "$LA_ARCH/TASK-7/latest.md" .autopilot/TASK-7-libadmit.md
'''
        p = self.sh(script)
        self.assertEqual(p.returncode, 0, p.stderr)
        (task / 'latest.md').write_text('corrupt\n')
        self.assertNotEqual(self.sh(script).returncode, 0)

    def test_G019_archive_outage_is_never_legacy_eligibility(self):
        p = self.sh(self.funcs('la_load_pr') + '''
gh(){ echo '2026-11-09T00:00:00Z'; }; la_get(){ return 255; }
la_load_pr 7
''')
        self.assertNotEqual(p.returncode, 0)
        self.assertFalse((self.root / 'work/admission-legacy-7').exists())

    def test_G019_mapping_publication_failure_cannot_handoff(self):
        flow = section('if [ -n "${LA_SHA:-}" ]; then  # lesson 209: map the PR', '\nlog "opened draft ${url##*/}; pre-reviewing"')
        p = self.sh('''
LA_SHA=abc; LA_TC=TASK-7; newpr=7; LA_HEAD=$(git rev-parse HEAD)
la_put(){ return 255; }; la_publish(){ echo PUBLISHED; }
publish_attempt() {
''' + flow + '\necho HANDOFF\n}\npublish_attempt\n')
        self.assertNotIn('HANDOFF', p.stdout)
        self.assertNotIn('PUBLISHED', p.stdout)

    def test_G023_pause_read_failure_and_malformed_answer_block_claims(self):
        flow = section('paused=$(', '\n# claim.sh owns')
        for body in ('return 9', 'echo nonsense', 'echo 1', 'echo 0'):
            with self.subTest(body=body):
                p = self.sh('gh(){ ' + body + '; };\n' + flow + '\necho CLAIM\n')
                self.assertEqual('CLAIM' in p.stdout, body == 'echo 0', p.stderr)

    def test_G024_revoked_light_authority_invalidates_gate_cache(self):
        p = self.sh(self.funcs('publication_gate') + '''
setup_tree(){ :; }; record_gate_pass(){ :; }
gate_light_authorized(){ [ ! -e "$S/revoked" ]; }
local_gate(){ if gate_light_authorized; then echo light >> "$S/gates"; else echo heavy >> "$S/gates"; fi; }
publication_gate || exit 1
publication_gate || exit 2
touch "$S/revoked"
publication_gate || exit 3
cat "$S/gates"
''')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.splitlines(), ['light', 'heavy'])

    def test_G024_authority_changes_during_gate_cannot_cache_a_pass(self):
        p = self.sh(self.funcs('publication_gate') + '''
setup_tree(){ :; }; record_gate_pass(){ :; }
gate_light_authorized(){ [ ! -e "$S/revoked" ]; }
local_gate(){ touch "$S/revoked"; }
publication_gate
''')
        self.assertNotEqual(p.returncode, 0)
        self.assertFalse((self.root / 'work/publication-gate-head').exists())

    def test_G024_selfcheck_cache_still_checks_publication_authority(self):
        p = self.sh(self.funcs('nochange_snapshot_tree', 'author_selfcheck_key', 'author_selfcheck_once') + '''
publication_gate(){ [ ! -e "$S/revoked" ]; }
python3(){ :; }; timeout(){ shift; "$@"; }
author_selfcheck_once packet body admission || exit 1
touch "$S/revoked"
author_selfcheck_once packet body admission
''')
        self.assertNotEqual(p.returncode, 0)

    def test_G075_terminal_decision_precedes_partial_a1_and_compatibility(self):
        flow = section('if [ -e .autopilot/NO_TASK.md ]; then\n  echo', '\nif [ -z "$(git status --porcelain)" ]')
        packet = self.root / 'packet.md'
        packet.write_text('# task\nTASK_CODE: TASK-7\n')
        for state in ('DEPENDENCY_REQUEST', 'SCOPE_UPDATE_REQUIRED', 'AUTHORITY', 'NEEDS_SUPERVISOR'):
            with self.subTest(state=state):
                (self.repo / '.autopilot/NO_TASK.md').write_text(f'STATE: {state}\nPARTIAL A1-12 compatibility PR #1234\n')
                p = self.sh(self.funcs('queue_publish', 'rq_dir', 'task_incident') +
                            'PRIO_TAKEN="$CASE/packet.md"; PRIO_FILE=$PRIO_TAKEN\n' + flow)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertFalse(list((self.root / 'state/priority-queue').glob('*.md')))
                self.assertTrue(list((self.root / 'state').glob('ESCALATE-*')))

    def test_G076_queue_routing_uses_final_admission_for_direct_and_queued_packets(self):
        packet = self.root / 'state/priority-queue/task.md'
        packet.parent.mkdir()
        packet.write_text('TASK_CODE: TASK-7\n')
        (self.root / 'state/priority-task.md').write_text('TASK_CODE: TASK-8\n')
        (self.root / 'state/choose-notask.key').touch()
        flow = section('QIDLE=0', '\n# deep review 2026-11-08: fix slots')
        for admitted in (False, True):
            p = self.sh('QUEUE_SLOT=2; packet_admit(){ echo checked >> "$S/admitted"; return ' +
                        str(int(not admitted)) + '; };\n' + flow + '\necho "$QIDLE"\n')
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(p.stdout.strip(), '0' if admitted else '1')
            self.assertTrue((self.root / 'state/admitted').exists())

    def test_G076_routing_probe_cannot_modify_queued_packet(self):
        packet = self.root / 'state/priority-queue/task.md'
        packet.parent.mkdir()
        packet.write_text('TASK_CODE: TASK-7\n')
        (self.root / 'state/choose-notask.key').touch()
        flow = section('QIDLE=0', '\n# deep review 2026-11-08: fix slots')
        p = self.sh('''
QUEUE_SLOT=2; packet_admit(){ echo mutated > "$1"; return 1; }
''' + flow)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(packet.read_text(), 'TASK_CODE: TASK-7\n')

    def test_G077_incidents_preserve_complete_work_and_are_idempotent(self):
        packet = self.root / 'packet.md'
        packet.write_text('TASK_CODE: TASK-7\n')
        p = self.sh(self.funcs('task_incident') + '''
PRIO_TAKEN="$CASE/packet.md"; TASK_START_HEAD=$(git rev-parse HEAD)
echo committed > source; git add source; git commit -qm repair
echo unstaged >> source; echo untracked > new-file
echo failed > "$W/gate.log"
task_incident gate-failed "$TASK_START_HEAD" || exit 1
task_incident second-call "$TASK_START_HEAD" || exit 2
''')
        self.assertEqual(p.returncode, 0, p.stderr)
        incidents = list((self.root / 'state').glob('task-incident-*'))
        self.assertEqual(len(incidents), 1)
        incident = incidents[0]
        self.assertIn('committed', (incident / 'work.patch').read_text())
        self.assertIn('unstaged', (incident / 'work.patch').read_text())
        self.assertEqual((incident / 'packet.md').read_text(), packet.read_text())
        self.assertTrue((incident / 'history.bundle').exists())
        self.assertIn('host: khalidWorks', (incident / 'incident').read_text())
        self.assertTrue((incident / 'logs/gate.log').exists())
        self.assertEqual(len(list((self.root / 'state').glob('ESCALATE-task-*'))), 1)
        self.assertIn('wake', self.events())

    def test_G077_every_unpublished_task_exit_has_a_durable_incident(self):
        trap = next(line for line in read_prep(PREP).splitlines() if line.startswith("trap '") and 'release_pr' in line)
        p = self.sh(self.funcs('task_incident') + '''
pg_stop(){ :; }; release_pr(){ :; }
TASK_START_HEAD=$(git rev-parse HEAD); echo repair > source
''' + trap + '\nexit 0\n')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(list((self.root / 'state').glob('ESCALATE-task-*')))

    def test_G077_published_task_does_not_create_an_incident(self):
        trap = next(line for line in read_prep(PREP).splitlines() if line.startswith("trap '") and 'release_pr' in line)
        p = self.sh(self.funcs('task_incident') + '''
pg_stop(){ :; }; release_pr(){ :; }
TASK_START_HEAD=$(git rev-parse HEAD); newpr=7
''' + trap + '\nexit 0\n')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse(list((self.root / 'state').glob('ESCALATE-task-*')))

    def test_G078_incomplete_run_keeps_committed_delta_and_escalates(self):
        p = self.sh(self.funcs('task_incident', 'codex_run') + '''
# This probe isolates incomplete-session custody; admission is covered by
# test_polish4_c1_execution's actual append/archive/frozen mutation fixture.
writer_admission_before(){ :; }; writer_admission_after(){ :; }
TASK_START_HEAD=$(git rev-parse HEAD)
echo prompt > "$W/task.md"
timeout(){ echo committed > source; git add source; git commit -qm model-repair; return 124; }
codex_run "$PWD" "$W/task.md" "$W/task.out"
echo PUBLISHED
''')
        self.assertNotIn('PUBLISHED', p.stdout)
        incidents = list((self.root / 'state').glob('task-incident-*'))
        self.assertEqual(len(incidents), 1, p.stderr)
        self.assertIn('committed', (incidents[0] / 'work.patch').read_text())
        self.assertIn('model-incomplete-rc-124',(incidents[0]/'incident').read_text())
        self.assertIn('wake', self.events())

    def test_G087_pause_exception_is_per_packet_at_reservation(self):
        source = self.root / 'state/priority-task.md'
        source.write_text('TASK_CODE: TASK-7\n')
        (self.root / 'state/pause-new-prs').touch()
        p = self.sh(self.funcs('packet_reserve', 'queue_publish', 'rq_dir') + '''
packet_admit(){ :; }
packet_reserve "$S/priority-task.md"
''')
        self.assertNotEqual(p.returncode, 0)
        self.assertTrue(source.exists())
        exempt = self.root / 'state/priority-queue/00-exempt.md'
        exempt.parent.mkdir()
        exempt.write_text('TASK_CODE: TASK-8\n')
        p = self.sh(self.funcs('packet_reserve', 'queue_publish', 'rq_dir') + '''
packet_admit(){ :; }
packet_reserve "$S/priority-queue/00-exempt.md"
''')
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_G087_exempt_packet_survives_real_final_admission(self):
        packet = self.root / 'state/priority-queue/00-exempt.md'
        packet.parent.mkdir()
        packet.write_text('TASK_CODE: TASK-7\n')
        (self.root / 'state/pause-new-prs').touch()
        p = self.sh(self.funcs('packet_admit', 'packet_reserve', 'queue_publish', 'rq_dir') + r'''
bash(){ return 0; }
packet_reserve "$S/priority-queue/00-exempt.md"
''')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(Path(p.stdout.strip()).exists())

    def test_G087_concurrent_reservations_consume_a_packet_once(self):
        (self.root / 'state/packet.md').write_text('TASK_CODE: TASK-7\n')
        p = self.sh(self.funcs('packet_admit', 'packet_reserve', 'queue_publish', 'rq_dir') + r'''
bash(){ return 0; }
(packet_reserve "$S/packet.md" > "$W/one"; echo $? > "$W/one.rc") &
(packet_reserve "$S/packet.md" > "$W/two"; echo $? > "$W/two.rc") &
wait
cat "$W/one.rc" "$W/two.rc"
''')
        self.assertEqual(sorted(p.stdout.splitlines()), ['0', '1'], p.stderr)
        self.assertEqual(len(list((self.root / 'state').glob('priority-task.inflight-*'))), 1)

    def test_G087_blocked_exception_cannot_open_autonomous_work(self):
        (self.root / 'state/pause-new-prs').touch()
        flow = section('\nelse\n  # Roadmap admission' if '\nelse\n  # Roadmap admission' in read_prep(PREP) else '\nelse\n  [ -z "$(find "$S/pause-new-prs"', '\nif [ -e .autopilot/NO_TASK.md ] || [ ! -s .autopilot/chosen-item.txt ]; then')
        p = self.sh('nice(){ echo CHOOSE >> "$S/choose"; return 1; };\nif false; then :\n' + flow)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse((self.root / 'state/choose').exists())

    def test_G088_full_guidance_reaches_writer_and_reviewer(self):
        directive = 'EARLY BINDING DIRECTIVE\n'
        (self.root / 'state/guidance-used-7-1.md').write_text(directive + ('x' * 20000))
        (self.root / 'state/guidance-7.md').write_text('Later unrelated directive\n')
        flow = next(line for line in read_prep(PREP).splitlines() if line.strip().startswith('standing_guidance "$pr"'))
        p = self.sh(self.funcs('standing_guidance') + '''
pr=7; standing_guidance 7 "$W/writer.md" || exit 1
''' + flow + '\n')
        self.assertEqual(p.returncode, 0, p.stderr)
        writer = (self.root / 'work/writer.md').read_text()
        reviewer = (self.root / 'work/review.md').read_text()
        self.assertIn(directive, writer)
        self.assertIn(writer, reviewer)

    def test_G090_one_and_two_heavy_locks_follow_allocator_configuration(self):
        flow = section('if [ "${BALOOT_HOST:-khalidWorks}" = khalidWorks ] && [ -n "$ORDERED" ]; then', '\nfor cand in $ORDERED; do')
        (self.root / 'state/sknana-working.txt').write_text('')
        (self.root / 'state/sknana-log.txt').write_text('[governor] load level green -> green (slots 4\n')
        for count, busy in ((1, 1), (2, 1), (2, 2)):
            p = self.sh(f'ORDERED=7; BALOOT_HEAVY_LOCKS={count};\n' + '''
flock(){ case "$*" in *lock.2*) return SECOND;; *) return 75;; esac; }
'''.replace('SECOND', '75' if busy == 2 else '0') + flow + '\necho "$ORDERED"\n')
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(p.stdout.strip(), '7' if count > busy else '')

    def test_G090_lock_observation_error_cannot_defer_work(self):
        (self.root / 'state/sknana-working.txt').touch()
        (self.root / 'state/sknana-log.txt').write_text('slots 4')
        flow = section('if [ "${BALOOT_HOST:-khalidWorks}" = khalidWorks ] && [ -n "$ORDERED" ]; then', '\nfor cand in $ORDERED; do')
        p = self.sh('ORDERED=7; flock(){ return 66; };\n' + flow + '\necho "$ORDERED"\n')
        self.assertEqual(p.stdout.strip(), '7', p.stderr)

    def test_G091_sdk_survives_effective_agent_path(self):
        sdk = self.root / 'home/development/flutter'
        (sdk / 'bin/cache/dart-sdk/bin').mkdir(parents=True)
        for path in (sdk / 'bin/flutter', sdk / 'bin/cache/dart-sdk/bin/dart'):
            path.write_text('#!/bin/sh\nexit 0\n')
            path.chmod(0o755)
        source = read_prep(PREP)
        flow = source[min(source.index('export PATH=${BALOOT_BIN_DIR'), source.index('# Supervisor 2026-11-08 (root fix, #1659)')):source.index('# Lesson 301')]
        p = self.sh('HOME="$CASE/home"\n' + flow + '\ncommand -v flutter; command -v dart\n')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(str(sdk), p.stdout)

    def test_G162_prep_does_not_repair_labels_outside_claim_transaction(self):
        flow = section('# Watchdog: a PR labelled', '# Baloot port (one pilot, two hosts): an atomic cross-host PR claim.')
        p = self.sh('''
gh(){ case "$*" in *'pr list'*) echo 7;; *'pr view'*labels*index*) echo true;; *'pr view'*) echo false;; *) echo MUTATION >> "$S/mutations";; esac; }
bash(){ :; }; kill(){ return 1; }
''' + flow)
        self.assertFalse((self.root / 'state/mutations').exists(), p.stderr)


if __name__ == '__main__':
    unittest.main()
