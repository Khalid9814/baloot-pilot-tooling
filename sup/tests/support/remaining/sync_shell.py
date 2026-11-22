"""ShellSync: sync shell methods; dependencies resolve through the public entry."""


class SyncShellMethods:
    def test_periodic_1726_conflict_replay_resolves_custody_or_alerts_without_blocking(self):
        for owner in ('khalidWorks', 'sknana', None):
            with self.subTest(owner=owner), self._test_api.tempfile.TemporaryDirectory() as d:
                root, script, env = self.fixture(d)
                worker = root/'local/baloot-autopilot3/baloot-state'
                central = root/'remote/baloot-autopilot3/baloot-state'
                replay = root/'replay'
                w, c = self._test_api.EvidenceCustodySync().fixture(replay, owner or 'khalidWorks')
                import shutil
                for source, target in ((w, worker), (c, central)):
                    shutil.copytree(source, target, dirs_exist_ok=True)
                    runs = source.parent/'baloot-runs'
                    if runs.exists(): shutil.copytree(runs, target.parent/'baloot-runs')
                if owner is None: (central/'claimlock-1726/holder').unlink()
                # A real gh binary is never invoked by this replay.
                gh = root/'bin/gh'
                gh.write_text('#!/bin/bash\necho lookup >> "$TEST_GH_LOOKUPS"\nprintf "%s\\n" "'+self._test_api.EvidenceCustodySync.head+'"\n')
                gh.chmod(0o755)
                env.update(TEST_BIN=str(root/'bin'), TEST_GH_LOOKUPS=str(root/'gh-lookups'))
                originals = {state: (state/'evidence-1726.md').read_bytes() for state in (worker, central)}
                result = self._test_api.subprocess.run(['bash', '-c', script+'\nPATH="$TEST_BIN:$PATH"\nrun_handler ap3-sync'],
                                        env=env, text=True, capture_output=True, timeout=25)
                self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
                self.assertEqual('SYNC-VERIFY OK' in result.stdout, owner is not None)
                self.assertEqual('SYNC-DEFERRED' in result.stdout, owner is None)
                self.assertEqual((root/'gh-lookups').exists(), owner is not None)
                self.assertIn('STATE-EVIDENCE '+('resolved' if owner else 'quarantined'), result.stderr)
                self.assertEqual((worker/'guidance-1727.md').read_bytes(), b'unrelated release authority')
                for state in (worker, central):
                    expected = originals[state] if owner is None else originals[central if owner=='khalidWorks' else worker]
                    self.assertEqual((state/'evidence-1726.md').read_bytes(), expected)
                    self.assertEqual(self._test_api.json.loads((state/'sync-result.json').read_text())['status'], 'ok' if owner else 'deferred')
                    for raw in originals.values():
                        self.assertTrue(any(p.read_bytes()==raw for p in (state/'.state-conflicts').rglob('evidence-1726.md')))

    def test_exact_release_installs_requested_central_authority_then_attests(self):
        with self._test_api.tempfile.TemporaryDirectory() as d:
            root, script, env, central, worker, requested, generation = self.exact_fixture(d)
            r = self._test_api.subprocess.run(['bash', '-c', script+f'\nrun_handler "ap3-sync 7 {requested} {generation}"'],
                               env=env, capture_output=True, text=True, timeout=20)
            self.assertEqual(r.returncode, 0, r.stdout+r.stderr)
            row = self._test_api.json.loads((worker/'sync-result.json').read_text())
            self.assertEqual(row['status'], 'ok')
            self.assertEqual(row['pr_revisions']['7'], requested)
            self.assertEqual(self._test_api.pr_revision(self._test_api.snapshot(worker), 7), requested)
            self.assertEqual(self._test_api.pr_revision(self._test_api.snapshot(central), 7), requested)
            self.assertEqual(row['code_generation'], generation)
            self.assertFalse((worker/'owner-scope-7').exists())
            self.assertFalse((worker/'owner-approved-github-7').exists())
            self.assertFalse(list((worker/'owner-grants').iterdir()))
            self.assertEqual((worker/'ESCALATE-7').read_text(), 'host-local incident')
            self.assertEqual((worker/'guidance-8.md').read_text(), 'other PR')
            self.assertEqual(self._test_api.json.loads((central/'sync-result.json').read_text()), row)
            self.assertIn('SYNC-VERIFY OK', r.stdout)

    def test_retained_1726_epoch_mismatch_installs_during_worker_custody(self):
        # Retained u1794520891215085769.out: 78164784... versus 97ed2488...,
        # differing only in this pre-L3000 lifecycle. Keep the real JSON bytes;
        # unrelated authority uses the small two-host fixture's bytes.
        old = b'{"count": 3, "epoch": 0, "grant": "", "incident_sha256": "5f48cb3249071d92aadcac96c1082ae8ed26c4377e6102ac68f24b7aa6480125", "regate": "", "signature": "", "stopped": true}'
        new = b'{"count": 0, "epoch": 1, "grant": "22ecaeb9ec4feead753eda289f3d9f1043ab22f314727c16d626e9ae212d3aee", "incident_sha256": "5f48cb3249071d92aadcac96c1082ae8ed26c4377e6102ac68f24b7aa6480125", "regate": "", "signature": "", "stopped": false}'
        for marker in ('claimlock-1726', 'working-1726'):
            with self.subTest(marker=marker), self._test_api.tempfile.TemporaryDirectory() as d:
                from code_generation import source_generation
                from state_generation import authoritative, selected
                root, script, env = self.fixture(d)
                central = root/'remote/baloot-autopilot3/baloot-state'
                worker = root/'local/baloot-autopilot3/baloot-state'
                for state in (central, worker):
                    (state/'evidence-1726.md').write_text('same evidence')
                    (state/'owner-continue-1726').write_text('L3000 continuation')
                    (state/'nochange-count-1726').write_text('0\n')
                (worker/'focus-only.txt').write_bytes((central/'focus-only.txt').read_bytes())
                (central/'pr-lifecycle-1726.json').write_bytes(new)
                (worker/'pr-lifecycle-1726.json').write_bytes(old)
                (worker/marker).mkdir()
                requested = self._test_api.pr_revision(self._test_api.snapshot(central), 1726)
                self.assertNotEqual(self._test_api.pr_revision(self._test_api.snapshot(worker), 1726), requested)
                self.assertTrue(selected('pr-lifecycle-1726.json'))
                self.assertTrue(authoritative('pr-lifecycle-1726.json', 1726))
                generation = source_generation(root/'remote')['generation']
                r = self._test_api.subprocess.run(['bash', '-c', script+f'\nrun_handler "ap3-sync 1726 {requested} {generation}"'],
                                   env=env, capture_output=True, text=True, timeout=20)
                self.assertEqual(r.returncode, 0, r.stdout+r.stderr)
                self.assertEqual((worker/'pr-lifecycle-1726.json').read_bytes(), new)
                self.assertTrue((worker/marker).is_dir())
                self.assertEqual(self._test_api.pr_revision(self._test_api.snapshot(worker), 1726), requested)
                row = self._test_api.json.loads((worker/'sync-result.json').read_text())
                self.assertEqual(row['status'], 'ok')
                self.assertEqual(row['pr_revisions']['1726'], requested)
                self.assertEqual(self._test_api.json.loads((central/'sync-result.json').read_text()), row)

    def test_lifecycle_rewrite_after_exact_install_still_fails_with_its_name(self):
        with self._test_api.tempfile.TemporaryDirectory() as d:
            root, script, env, central, worker, _, generation = self.exact_fixture(d)
            (central/'pr-lifecycle-7.json').write_text('central epoch')
            requested = self._test_api.pr_revision(self._test_api.snapshot(central), 7)
            script += '''
eval "$(declare -f ap3_exact_state | sed '1s/ap3_exact_state/ap3_real_exact_state/')"
ap3_exact_state() {
  ap3_real_exact_state "$@" || return
  printf 'different epoch' > "$LOCAL_WORK/baloot-autopilot3/baloot-state/pr-lifecycle-7.json"
}
'''
            r = self._test_api.subprocess.run(['bash', '-c', script+f'\nrun_handler "ap3-sync 7 {requested} {generation}"'],
                               env=env, capture_output=True, text=True, timeout=20)
            self.assertNotEqual(r.returncode, 0, r.stdout+r.stderr)
            row = self._test_api.json.loads((worker/'sync-result.json').read_text())
            self.assertEqual(row['status'], 'failed')
            self.assertIn('differing files: pr-lifecycle-7.json', row['reason'])
            self.assertNotEqual(row['pr_revisions']['7'], requested)
            self.assertNotIn('SYNC-VERIFY OK', r.stdout)

    def test_exact_release_recomputes_worker_revision_after_install_and_names_difference(self):
        with self._test_api.tempfile.TemporaryDirectory() as d:
            root, script, env, central, worker, requested, generation = self.exact_fixture(d)
            # Alter one installed member immediately before receipt publication.
            script += '''
eval "$(declare -f ap3_exact_state | sed '1s/ap3_exact_state/ap3_real_exact_state/')"
ap3_exact_state() {
  ap3_real_exact_state "$@" || return
  printf 'concurrent worker bytes' > "$LOCAL_WORK/baloot-autopilot3/baloot-state/evidence-7.md"
}
'''
            r = self._test_api.subprocess.run(['bash', '-c', script+f'\nrun_handler "ap3-sync 7 {requested} {generation}"'],
                               env=env, capture_output=True, text=True, timeout=20)
            self.assertNotEqual(r.returncode, 0, r.stdout+r.stderr)
            row = self._test_api.json.loads((worker/'sync-result.json').read_text())
            self.assertEqual(row['status'], 'failed')
            self.assertIn('differing files: evidence-7.md', row['reason'])
            self.assertNotEqual(row['pr_revisions']['7'], requested)
            self.assertNotIn('SYNC-VERIFY OK', r.stdout)
            self.assertNotIn('"status": "ok"', r.stdout)
            self.assertEqual((central/'evidence-7.md').read_text(), 'central authority')

    def test_exact_release_refuses_stale_worker_generation_or_authority_rules(self):
        for failure in ('generation', 'authority'):
            with self.subTest(failure=failure), self._test_api.tempfile.TemporaryDirectory() as d:
                root, script, env, central, worker, requested, generation = self.exact_fixture(d)
                script += '\nap3_sync_code || exit\nap3_sync_code() { :; }\n'
                if failure == 'generation':
                    script += '''python3 - "$d/.ap3-current.json" <<'STALE'
import json,sys
from pathlib import Path
p=Path(sys.argv[1]);row=json.loads(p.read_text());row['generation']='0'*64;p.write_text(json.dumps(row))
STALE
'''
                else:
                    script += '''echo '# older authority rules' >> "$LOCAL_WORK/baloot-autopilot3/sup/state_generation.py"
'''
                r = self._test_api.subprocess.run(['bash', '-c', script+f'\nrun_handler "ap3-sync 7 {requested} {generation}"'],
                                   env=env, capture_output=True, text=True, timeout=20)
                self.assertNotEqual(r.returncode, 0, r.stdout+r.stderr)
                row = self._test_api.json.loads((worker/'sync-result.json').read_text())
                self.assertEqual(row['status'], 'failed')
                self.assertIn('code generation mismatch' if failure == 'generation' else 'state_generation.py authority code mismatch', row['reason'])
                self.assertEqual((worker/'evidence-7.md').read_text(), 'stale worker authority')
                self.assertNotIn('SYNC-VERIFY OK', r.stdout)

    def test_plain_periodic_sync_keeps_two_way_evidence_exchange(self):
        with self._test_api.tempfile.TemporaryDirectory() as d:
            root, script, env = self.fixture(d)
            worker = root/'local/baloot-autopilot3/baloot-state'
            central = root/'remote/baloot-autopilot3/baloot-state'
            (worker/'evidence-7.md').write_text('new worker evidence')
            r = self._test_api.subprocess.run(['bash', '-c', script+'\nrun_handler ap3-sync'], env=env,
                               capture_output=True, text=True, timeout=20)
            self.assertEqual(r.returncode, 0, r.stdout+r.stderr)
            self.assertEqual((central/'evidence-7.md').read_text(), 'new worker evidence')
            self.assertEqual(self._test_api.json.loads((worker/'sync-result.json').read_text())['status'], 'ok')

    def test_exact_release_preserves_active_worker_custody_and_reports_differences(self):
        for marker in ('claimlock-7', 'working-7'):
            with self.subTest(marker=marker), self._test_api.tempfile.TemporaryDirectory() as d:
                root, script, env, central, worker, requested, generation = self.exact_fixture(d)
                (worker/marker).write_text('active worker')
                r = self._test_api.subprocess.run(['bash', '-c', script+f'\nrun_handler "ap3-sync 7 {requested} {generation}"'],
                                   env=env, capture_output=True, text=True, timeout=20)
                self.assertNotEqual(r.returncode, 0, r.stdout+r.stderr)
                row = self._test_api.json.loads((worker/'sync-result.json').read_text())
                self.assertEqual(row['status'], 'failed')
                self.assertIn('differing files:', row['reason'])
                self.assertIn('evidence-7.md', row['reason'])
                self.assertEqual((worker/'evidence-7.md').read_text(), 'stale worker authority')
                self.assertTrue((worker/'owner-scope-7').exists())
                self.assertEqual((worker/marker).read_text(), 'active worker')
                self.assertNotIn('SYNC-VERIFY OK', r.stdout)

    def test_every_failed_phase_publishes_precise_reason(self):
        for phase in ('pack', 'snapshot', 'exchange', 'install', 'receive', 'decision_inventory.py', 'receipt'):
            with self.subTest(phase=phase), self._test_api.tempfile.TemporaryDirectory() as d:
                root, script, env = self.fixture(d)
                if phase in ('exchange', 'install'):
                    name = 'evidence-7-fixture.md' if phase == 'exchange' else 'guidance-7-fixture.md'
                    for host in ('local', 'remote'):
                        (root/host/'baloot-autopilot3/baloot-state'/name).write_text(host)
                ssh = root/'bin/ssh'
                ssh.write_text('''#!/bin/bash
cmd=${!#}; cmd=${cmd//"$LOCAL_WORK"/"$REMOTE_WORK"}
case "$FAIL_PHASE" in
  pack|snapshot|receive) [[ "$cmd" == *"$FAIL_PHASE"* ]] && { echo "fixture $FAIL_PHASE refused" >&2; exit 17; };;
  decision_inventory.py) [[ "$cmd" == *decision_inventory.py* ]] && { echo 'fixture decision pull refused' >&2; exit 18; };;
  receipt) [[ "$cmd" == *sync-result.json* ]] && { echo 'fixture receipt transport refused' >&2; exit 19; };;
esac
if [ "$FAIL_PHASE" = exchange ] && [[ "$cmd" == *state_generation.py*"snapshot"* ]]; then
  echo 'fixture exchange malformed manifest' >&2; echo '{'; exit 0
fi
if [ "$FAIL_PHASE" = install ] && [[ "$cmd" == *state_generation.py*"snapshot"* ]]; then
  printf 'concurrent write' > "$LOCAL_WORK/baloot-autopilot3/baloot-state/guidance-7-fixture.md"
fi
bash -c "$cmd"
''')
                env['FAIL_PHASE'] = phase
                r = self._test_api.subprocess.run(['bash', '-c', script+'\nrun_handler ap3-sync'], env=env,
                                   capture_output=True, text=True, timeout=20)
                self.assertNotEqual(r.returncode, 0, r.stdout+r.stderr)
                row = self._test_api.json.loads((root/'local/baloot-autopilot3/baloot-state/sync-result.json').read_text())
                self.assertEqual(row['status'], 'failed')
                self.assertIn('fixture', row['reason'])
                self.assertIn('rc=', row['reason'])
                self.assertIn('SYNC-RESULT: ', r.stdout)

    def test_invalid_request_and_silent_transport_have_failure_receipts(self):
        for command, silent in (('run_handler "ap3-sync 7 invalid invalid"', False),
                                ('run_handler ap3-sync', True)):
            with self.subTest(silent=silent), self._test_api.tempfile.TemporaryDirectory() as d:
                root, script, env = self.fixture(d)
                if silent: (root/'bin/ssh').write_text('#!/bin/bash\nexit 17\n')
                r = self._test_api.subprocess.run(['bash', '-c', script+'\n'+command], env=env,
                                   capture_output=True, text=True, timeout=20)
                self.assertNotEqual(r.returncode, 0)
                row = self._test_api.json.loads((root/'local/baloot-autopilot3/baloot-state/sync-result.json').read_text())
                self.assertEqual(row['status'], 'failed')
                self.assertIn('code transfer/install failed (rc=17)' if silent else 'invalid exact sync request', row['reason'])
                self.assertIn('SYNC-RESULT: ', r.stdout)

    def test_repeat_sync_with_many_claim_stamps_preserves_inodes_and_host_data(self):
        with self._test_api.tempfile.TemporaryDirectory() as d:
            root, script, env = self.fixture(d)
            for host in ('local', 'remote'):
                s = root/host/'baloot-autopilot3/baloot-state'
                (s/'sknana-working.json').write_text(host)
                for n in range(2000): (s/f'lastclaim-{n}').write_text(host)
            code = '''
ap3_sync || exit
inode=$(stat -c %i "$d/../baloot-autopilot3/baloot-state/lastclaim-7")
ap3_sync || exit
[ "$inode" = "$(stat -c %i "$d/../baloot-autopilot3/baloot-state/lastclaim-7")" ]
'''
            r = self._test_api.subprocess.run(['bash', '-c', script+code], env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stdout+r.stderr)
            for host in ('local', 'remote'):
                s = root/host/'baloot-autopilot3/baloot-state'
                self.assertEqual((s/'sknana-working.json').read_text(), host)
                self.assertEqual((s/'lastclaim-7').read_text(), 'remote')

    def test_code_generation_matches_source_despite_writer_temps(self):
        from code_generation import source_generation
        with self._test_api.tempfile.TemporaryDirectory() as d:
            root, script, env = self.fixture(d)
            for name in ('.lesson-random', 'sup/helper.py.tmp', 'sup/.writer.tmp.random'):
                p = root/'remote/baloot-autopilot3'/name; p.write_text('changing writer temp')
            expected = source_generation(root/'remote')['generation']
            r = self._test_api.subprocess.run(['bash', '-c', script+'\nap3_sync_code'], env=env,
                               capture_output=True, text=True, timeout=20)
            self.assertEqual(r.returncode, 0, r.stdout+r.stderr)
            pointer = self._test_api.json.loads((root/'local/codex-tasks/.ap3-current.json').read_text())
            self.assertEqual(pointer['generation'], expected)
