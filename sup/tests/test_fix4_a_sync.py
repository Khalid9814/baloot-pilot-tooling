"""New sync regression tests; every shell runs in two disposable host roots."""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from state_generation import exchange, install, revision, snapshot, pr_revision, escalation_revision
from sync_result import publish
from sup.tests.test_audit8_b4_sync import SyncTests


def record(values):
    import hashlib
    files = {name: dict(data=base64.b64encode(raw).decode(), sha256=hashlib.sha256(raw).hexdigest())
             for name, raw in values.items()}
    return dict(version=1, files=files, revision=revision(files))


class StateSync(unittest.TestCase):
    def test_central_epoch_transaction_is_replicated_during_worker_custody(self):
        # prep.lifecycle() executes on central even for sknana slots. Neither
        # the epoch nor its compatibility count is an output of the local slot.
        for marker in ('claimlock-1726', 'working-1726'):
            with self.subTest(marker=marker), tempfile.TemporaryDirectory() as d:
                state = Path(d)
                (state/marker).mkdir()
                (state/'pr-lifecycle-1726.json').write_text('old epoch')
                (state/'nochange-count-1726').write_text('3\n')
                (state/'evidence-1726.md').write_text('worker evidence')
                before = snapshot(state)
                incoming = record({'pr-lifecycle-1726.json': b'continued epoch',
                                   'nochange-count-1726': b'0\n',
                                   'evidence-1726.md': b'central evidence'})
                install(state, incoming, before)
                self.assertEqual((state/'pr-lifecycle-1726.json').read_bytes(), b'continued epoch')
                self.assertEqual((state/'nochange-count-1726').read_bytes(), b'0\n')
                self.assertEqual((state/'evidence-1726.md').read_text(), 'worker evidence')
                self.assertEqual(json.loads((state/'state-generation.json').read_text())['deferred'],
                                 ['evidence-1726.md'])

    def test_central_epoch_deletion_and_destination_race_keep_existing_guards(self):
        for name in ('pr-lifecycle-1726.json', 'nochange-count-1726'):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as d:
                state = Path(d); (state/'claimlock-1726').mkdir()
                path = state/name; path.write_bytes(b'old')
                before = snapshot(state)
                path.write_bytes(b'concurrent central replica')
                with self.assertRaisesRegex(ValueError, 'destination revision changed during transfer: '+name):
                    install(state, record({name: b'new'}), before, exact_pr=1726)
                self.assertEqual(path.read_bytes(), b'concurrent central replica')
                before = snapshot(state)
                install(state, dict(record({}), deleted=[name]), before, exact_pr=1726)
                self.assertFalse(path.exists())
                self.assertTrue((state/'claimlock-1726').is_dir())

    def test_retained_1726_exact_revision_hash_fixture(self):
        # Hash inventory retained with the failing 78164784... request. Only
        # replacing the lifecycle hash with the pre-L3000 bytes yields 97ed2488....
        hashes = {
            'evidence-1726.md': '14fe90a1f54f038adfce998ea5aa8a58203f3db02bb678fe3a9233eede119a53',
            'fix-round-limit': 'f0b5c2c2211c8d67ed15e75e656c7862d086e9245420892a7de62cd9ec582a06',
            'fixcount-1726': '917df3320d778ddbaa5c5c7742bc4046bf803c36ed2b050f30844ed206783469',
            'focus-only.txt': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
            'github-ci-only-1726': '1ba00c2d6d087128893fee9a3aa0d4c76a377fb75db3caacc1686d13869330dd',
            'guidance-1726.md': '50d45a85c347170707fab4255a11dd925c0de3f7ce248b8356750716c18cf3ee',
            'last-block-1726.md': 'e5cbd686510023e9d112d0f4a8b2cc219a18a66d98b82c3723b74d320fca93f1',
            'no-light-gate-codes': 'ac9a5a3db26d697db0785625767c56907e717173311dca12306c1eaba81e7e26',
            'nochange-count-1726': '9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa',
            'nochange-real-1726': '9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa',
            'nochange-sig-1726': '83c9e3064dff73a9573f022fd8c4740e828fdcc98c261323ebea9e35ebcbee24',
            'owner-continue-1726': 'dcc8a89bc0bb7d52259b39c9c609738c9a223ba3b4509177961704fe46ea6274',
            'owner-grants/continue-1726-22ecaeb9ec4feead753eda289f3d9f1043ab22f314727c16d626e9ae212d3aee.json': 'dcc8a89bc0bb7d52259b39c9c609738c9a223ba3b4509177961704fe46ea6274',
            'owner-grants/continue-1726-97c18af9fb67487d9c1b51bf62939e0b2086ec466ee8b3a69af00056b9cc8488.json': 'd318c0587bc22cc31deb86f3eaf393189f6efd6912b1886a119221d7aea80930',
            'owner-grants/scope-1726-89041542a32d658812686037c2900e0ee93907c57e862ef37cba1e49867ca47d.json': 'd63120c3af4fe11e88584bea6b2475ea2ff5fea86d5f538fe03045856efafdd3',
            'owner-grants/scope-1726-d01aed2d17d86aacc438ce22f0733207a49e880b683e6862f55fdec56c30482d.json': 'd4f4e31117a5ac96b414702b906373e39a7de629090535d6edfb7fc0cdbf40e2',
            'owner-preapproved-github.tsv': '059de8e4941fd1e07371d5698ea9f9d79f3584361ef325ad528e672790e8085f',
            'owner-scope-1726': 'd63120c3af4fe11e88584bea6b2475ea2ff5fea86d5f538fe03045856efafdd3',
            'pr-lifecycle-1726.json': 'b0bdabae0d14ee7a5ad6c413864c220e95a9c9879e9acd98d93fad9da4eae5aa',
        }
        retained = dict(files={n: dict(sha256=digest) for n, digest in hashes.items()})
        self.assertEqual(pr_revision(retained, 1726), '78164784ce9bb5640f4842ccfb19744b5a85be42c4e717422bf7a4fa294338c4')
        retained['files']['pr-lifecycle-1726.json']['sha256'] = '803c122133be73c6a859c4d3b48e5cfaf74acd2627692497a32dfa8a5441180d'
        self.assertEqual(pr_revision(retained, 1726), '97ed2488658cb96448d21ef596378cee2b75c997870c317bdf118f0e3198067f')

    def test_release_revision_excludes_bookkeeping_and_other_pr_grants(self):
        base = record({'evidence-1726.md': b'evidence', 'owner-continue-1726': b'grant'})
        expected = pr_revision(base, 1726)
        for name in ('owner-telegram-state.json', 'owner-telegram.audit.jsonl',
                     'owner-continue-ask-1726-abc.json', 'owner-request.json',
                     'lastclaim-1726', 'review-batch-1726-abc', 'decision-inventory.json',
                     'owner-continue-1727', 'owner-grants/continue-1727-'+('a'*64)+'.json'):
            with self.subTest(name=name):
                changed = record({'evidence-1726.md': b'evidence', 'owner-continue-1726': b'grant', name: b'new bookkeeping'})
                self.assertEqual(pr_revision(changed, 1726), expected)

    def test_release_revision_tracks_source_authority_content_and_deletion(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d)
            for name in ('evidence-1726.md', 'guidance-1726.md', 'owner-scope-1726',
                         'owner-continue-1726', 'pr-lifecycle-1726.json', 'fixcount-1726',
                         'fix-round-limit', 'focus-only.txt',
                         'github-ci-only-1726', 'owner-approved-github-1726',
                         'owner-approval-mode', 'no-light-gate-codes',
                         'owner-grants/continue-1726-'+('a'*64)+'.json'):
                with self.subTest(name=name):
                    path = state/name; path.parent.mkdir(exist_ok=True); path.write_text('first')
                    initial = pr_revision(snapshot(state), 1726)
                    path.write_text('second')
                    self.assertNotEqual(pr_revision(snapshot(state), 1726), initial)
                    path.unlink()
                    self.assertNotEqual(pr_revision(snapshot(state), 1726), initial)

    def test_central_escalation_guard_tracks_open_and_archived_incidents_separately(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d); before = escalation_revision(state, 1726)
            path = state/'ESCALATE-1726'; path.write_text('incident')
            self.assertNotEqual(escalation_revision(state, 1726), before)
            opened = escalation_revision(state, 1726)
            path.write_text('new incident')
            self.assertNotEqual(escalation_revision(state, 1726), opened)
            path.rename(state/'ESCALATE-1726.handled-old')
            self.assertNotEqual(escalation_revision(state, 1726), before)
            # The worker sync digest cannot certify local escalation archives.
            self.assertEqual(pr_revision(snapshot(state), 1726), pr_revision(record({}), 1726))

    def test_decision_inventory_refresh_after_new_grant_does_not_change_release_revision(self):
        from decision_inventory import snapshot as decisions, reconcile
        with tempfile.TemporaryDirectory() as d:
            state = Path(d); (state/'owner-continue-1726').write_text('old grant')
            reconcile(state, decisions(state))
            (state/'owner-continue-1726').write_text('L3000 grant')
            before = snapshot(state)
            reconcile(state, decisions(state))
            after = snapshot(state)
            changed = {n for n in before['files'] | after['files'] if before['files'].get(n) != after['files'].get(n)}
            self.assertEqual(changed, {'decision-inventory.json'})
            self.assertEqual(pr_revision(before, 1726), pr_revision(after, 1726))

    def test_first_exchange_uses_central_guidance_and_claim_stamps(self):
        local = record({'guidance-7.md': b'old', 'lastclaim-7': b'999'})
        central = record({'guidance-7.md': b'new', 'lastclaim-7': b'100'})
        self.assertEqual(exchange(local, central)['pull']['files'], central['files'])

    def test_two_way_evidence_conflicts_preserve_both(self):
        for name in ('evidence-7.md', 'last-block-7', 'fixcount-7'):
            local, central = record({name: b'worker'}), record({name: b'central'})
            with self.assertRaisesRegex(ValueError, name):
                exchange(local, central)
            previous = {name: central['files'][name]['sha256']}
            self.assertEqual(exchange(local, central, previous)['push']['files'], local['files'])

    def test_runtime_directories_are_pruned_before_walk_and_read(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d)
            for name in ('isolation/run/proxy.jsonl', 'gh/cache.json', 'gate-logs/x.out',
                         'git-config-guards/run/config', 'sknana-working.json', 'host-deps-sknana.txt'):
                p = state/name; p.parent.mkdir(parents=True, exist_ok=True); p.write_text('runtime')
            (state/'guidance-7.md').write_text('shared')
            real_walk = os.walk
            visited = []
            def walk(*args, **kwargs):
                for parent, dirs, files in real_walk(*args, **kwargs):
                    visited.append(Path(parent).relative_to(state).as_posix())
                    yield parent, dirs, files
            with patch('state_generation.os.walk', side_effect=walk):
                row = snapshot(state)
            self.assertEqual(set(row['files']), {'guidance-7.md'})
            self.assertEqual(visited, ['.'])

    def test_unchanged_files_are_not_replaced_or_fsynced_and_deletions_still_work(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d); p = state/'lastclaim-7'; p.write_text('100')
            before = snapshot(state); inode = p.stat().st_ino
            with patch('state_generation.tempfile.mkstemp', wraps=__import__('tempfile').mkstemp) as stage, \
                    patch('state_generation.snapshot', wraps=snapshot) as scan:
                install(state, before, before)
            self.assertFalse(any(k.get('prefix') == '.state-stage-' for _, k in stage.call_args_list))
            self.assertEqual(scan.call_count, 1)
            self.assertEqual(p.stat().st_ino, inode)
            pulled = exchange(snapshot(state), record({}), {p.name: before['files'][p.name]['sha256']})['pull']
            install(state, pulled, snapshot(state))
            self.assertFalse(p.exists())

    def test_failed_receipt_has_reason_even_if_snapshot_fails(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(publish(d, 'failed', 'unknown')['reason'])
            with patch('state_generation.snapshot', side_effect=ValueError('source state changed: evidence-7.md')):
                row = publish(d, 'failed', 'unknown', 'state pull failed rc=17')
            self.assertEqual(row['status'], 'failed')
            self.assertIn('evidence-7.md', row['reason'])
            self.assertEqual(json.loads((Path(d)/'sync-result.json').read_text()), row)

    def test_symlink_destination_is_refused_and_mode_does_not_change_content_identity(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d); p = state/'guidance-7.md'; p.write_text('old')
            before = snapshot(state); p.chmod(0o600)
            self.assertEqual(snapshot(state), before)
            p.unlink(); p.symlink_to(state/'outside')
            with self.assertRaisesRegex(ValueError, 'symlink'):
                install(state, record({p.name: b'new'}), before)
            self.assertFalse((state/'outside').exists())

    def test_shared_source_mutation_and_corrupt_content_name_the_member(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d); p = state/'evidence-7.md'; p.write_text('before')
            before = snapshot(state); read = Path.read_bytes
            def changing(path):
                raw = read(path)
                if path == p: path.write_text('concurrent bytes')
                return raw
            with patch.object(Path, 'read_bytes', changing):
                with self.assertRaisesRegex(ValueError, 'changed during snapshot: evidence-7.md'):
                    snapshot(state)
            incoming = record({p.name: b'new'})
            incoming['files'][p.name]['sha256'] = '0'*64
            with self.assertRaisesRegex(ValueError, 'hash differs: evidence-7.md'):
                install(state, incoming, before)
            self.assertEqual(p.read_text(), 'concurrent bytes')
            self.assertFalse(list(state.glob('.state-stage-*')))


class ShellSync(unittest.TestCase):
    def fixture(self, d):
        root = Path(d); script = SyncTests().fixture(root)
        env = dict(os.environ, PATH=str(root/'bin')+':'+os.environ['PATH'],
                   LOCAL_WORK=str(root/'local'), REMOTE_WORK=str(root/'remote'))
        return root, script, env

    def exact_fixture(self, d):
        from code_generation import source_generation
        root, script, env = self.fixture(d)
        central = root/'remote/baloot-autopilot3/baloot-state'
        worker = root/'local/baloot-autopilot3/baloot-state'
        for name in ('evidence-7.md', 'guidance-7.md', 'owner-continue-7',
                     'github-ci-only-7', 'owner-approved-github-7', 'no-light-gate-codes'):
            (central/name).write_text('central authority')
            (worker/name).write_text('stale worker authority')
        (central/'owner-approved-github-7').unlink()
        (worker/'owner-scope-7').write_text('absent centrally')
        (worker/'owner-grants').mkdir()
        (worker/('owner-grants/continue-7-'+('a'*64)+'.json')).write_text('obsolete grant')
        (worker/'ESCALATE-7').write_text('host-local incident')
        (worker/'guidance-8.md').write_text('other PR')
        requested = pr_revision(snapshot(central), 7)
        generation = source_generation(root/'remote')['generation']
        return root, script, env, central, worker, requested, generation

    def test_exact_release_installs_requested_central_authority_then_attests(self):
        with tempfile.TemporaryDirectory() as d:
            root, script, env, central, worker, requested, generation = self.exact_fixture(d)
            r = subprocess.run(['bash', '-c', script+f'\nrun_handler "ap3-sync 7 {requested} {generation}"'],
                               env=env, capture_output=True, text=True, timeout=20)
            self.assertEqual(r.returncode, 0, r.stdout+r.stderr)
            row = json.loads((worker/'sync-result.json').read_text())
            self.assertEqual(row['status'], 'ok')
            self.assertEqual(row['pr_revisions']['7'], requested)
            self.assertEqual(pr_revision(snapshot(worker), 7), requested)
            self.assertEqual(pr_revision(snapshot(central), 7), requested)
            self.assertEqual(row['code_generation'], generation)
            self.assertFalse((worker/'owner-scope-7').exists())
            self.assertFalse((worker/'owner-approved-github-7').exists())
            self.assertFalse(list((worker/'owner-grants').iterdir()))
            self.assertEqual((worker/'ESCALATE-7').read_text(), 'host-local incident')
            self.assertEqual((worker/'guidance-8.md').read_text(), 'other PR')
            self.assertEqual(json.loads((central/'sync-result.json').read_text()), row)
            self.assertIn('SYNC-VERIFY OK', r.stdout)

    def test_retained_1726_epoch_mismatch_installs_during_worker_custody(self):
        # Retained u1794520891215085769.out: 78164784... versus 97ed2488...,
        # differing only in this pre-L3000 lifecycle. Keep the real JSON bytes;
        # unrelated authority uses the small two-host fixture's bytes.
        old = b'{"count": 3, "epoch": 0, "grant": "", "incident_sha256": "5f48cb3249071d92aadcac96c1082ae8ed26c4377e6102ac68f24b7aa6480125", "regate": "", "signature": "", "stopped": true}'
        new = b'{"count": 0, "epoch": 1, "grant": "22ecaeb9ec4feead753eda289f3d9f1043ab22f314727c16d626e9ae212d3aee", "incident_sha256": "5f48cb3249071d92aadcac96c1082ae8ed26c4377e6102ac68f24b7aa6480125", "regate": "", "signature": "", "stopped": false}'
        for marker in ('claimlock-1726', 'working-1726'):
            with self.subTest(marker=marker), tempfile.TemporaryDirectory() as d:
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
                requested = pr_revision(snapshot(central), 1726)
                self.assertNotEqual(pr_revision(snapshot(worker), 1726), requested)
                self.assertTrue(selected('pr-lifecycle-1726.json'))
                self.assertTrue(authoritative('pr-lifecycle-1726.json', 1726))
                generation = source_generation(root/'remote')['generation']
                r = subprocess.run(['bash', '-c', script+f'\nrun_handler "ap3-sync 1726 {requested} {generation}"'],
                                   env=env, capture_output=True, text=True, timeout=20)
                self.assertEqual(r.returncode, 0, r.stdout+r.stderr)
                self.assertEqual((worker/'pr-lifecycle-1726.json').read_bytes(), new)
                self.assertTrue((worker/marker).is_dir())
                self.assertEqual(pr_revision(snapshot(worker), 1726), requested)
                row = json.loads((worker/'sync-result.json').read_text())
                self.assertEqual(row['status'], 'ok')
                self.assertEqual(row['pr_revisions']['1726'], requested)
                self.assertEqual(json.loads((central/'sync-result.json').read_text()), row)

    def test_lifecycle_rewrite_after_exact_install_still_fails_with_its_name(self):
        with tempfile.TemporaryDirectory() as d:
            root, script, env, central, worker, _, generation = self.exact_fixture(d)
            (central/'pr-lifecycle-7.json').write_text('central epoch')
            requested = pr_revision(snapshot(central), 7)
            script += '''
eval "$(declare -f ap3_exact_state | sed '1s/ap3_exact_state/ap3_real_exact_state/')"
ap3_exact_state() {
  ap3_real_exact_state "$@" || return
  printf 'different epoch' > "$LOCAL_WORK/baloot-autopilot3/baloot-state/pr-lifecycle-7.json"
}
'''
            r = subprocess.run(['bash', '-c', script+f'\nrun_handler "ap3-sync 7 {requested} {generation}"'],
                               env=env, capture_output=True, text=True, timeout=20)
            self.assertNotEqual(r.returncode, 0, r.stdout+r.stderr)
            row = json.loads((worker/'sync-result.json').read_text())
            self.assertEqual(row['status'], 'failed')
            self.assertIn('differing files: pr-lifecycle-7.json', row['reason'])
            self.assertNotEqual(row['pr_revisions']['7'], requested)
            self.assertNotIn('SYNC-VERIFY OK', r.stdout)

    def test_exact_release_recomputes_worker_revision_after_install_and_names_difference(self):
        with tempfile.TemporaryDirectory() as d:
            root, script, env, central, worker, requested, generation = self.exact_fixture(d)
            # Alter one installed member immediately before receipt publication.
            script += '''
eval "$(declare -f ap3_exact_state | sed '1s/ap3_exact_state/ap3_real_exact_state/')"
ap3_exact_state() {
  ap3_real_exact_state "$@" || return
  printf 'concurrent worker bytes' > "$LOCAL_WORK/baloot-autopilot3/baloot-state/evidence-7.md"
}
'''
            r = subprocess.run(['bash', '-c', script+f'\nrun_handler "ap3-sync 7 {requested} {generation}"'],
                               env=env, capture_output=True, text=True, timeout=20)
            self.assertNotEqual(r.returncode, 0, r.stdout+r.stderr)
            row = json.loads((worker/'sync-result.json').read_text())
            self.assertEqual(row['status'], 'failed')
            self.assertIn('differing files: evidence-7.md', row['reason'])
            self.assertNotEqual(row['pr_revisions']['7'], requested)
            self.assertNotIn('SYNC-VERIFY OK', r.stdout)
            self.assertNotIn('"status": "ok"', r.stdout)
            self.assertEqual((central/'evidence-7.md').read_text(), 'central authority')

    def test_exact_release_refuses_stale_worker_generation_or_authority_rules(self):
        for failure in ('generation', 'authority'):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as d:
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
                r = subprocess.run(['bash', '-c', script+f'\nrun_handler "ap3-sync 7 {requested} {generation}"'],
                                   env=env, capture_output=True, text=True, timeout=20)
                self.assertNotEqual(r.returncode, 0, r.stdout+r.stderr)
                row = json.loads((worker/'sync-result.json').read_text())
                self.assertEqual(row['status'], 'failed')
                self.assertIn('code generation mismatch' if failure == 'generation' else 'state_generation.py authority code mismatch', row['reason'])
                self.assertEqual((worker/'evidence-7.md').read_text(), 'stale worker authority')
                self.assertNotIn('SYNC-VERIFY OK', r.stdout)

    def test_plain_periodic_sync_keeps_two_way_evidence_exchange(self):
        with tempfile.TemporaryDirectory() as d:
            root, script, env = self.fixture(d)
            worker = root/'local/baloot-autopilot3/baloot-state'
            central = root/'remote/baloot-autopilot3/baloot-state'
            (worker/'evidence-7.md').write_text('new worker evidence')
            r = subprocess.run(['bash', '-c', script+'\nrun_handler ap3-sync'], env=env,
                               capture_output=True, text=True, timeout=20)
            self.assertEqual(r.returncode, 0, r.stdout+r.stderr)
            self.assertEqual((central/'evidence-7.md').read_text(), 'new worker evidence')
            self.assertEqual(json.loads((worker/'sync-result.json').read_text())['status'], 'ok')

    def test_exact_release_preserves_active_worker_custody_and_reports_differences(self):
        for marker in ('claimlock-7', 'working-7'):
            with self.subTest(marker=marker), tempfile.TemporaryDirectory() as d:
                root, script, env, central, worker, requested, generation = self.exact_fixture(d)
                (worker/marker).write_text('active worker')
                r = subprocess.run(['bash', '-c', script+f'\nrun_handler "ap3-sync 7 {requested} {generation}"'],
                                   env=env, capture_output=True, text=True, timeout=20)
                self.assertNotEqual(r.returncode, 0, r.stdout+r.stderr)
                row = json.loads((worker/'sync-result.json').read_text())
                self.assertEqual(row['status'], 'failed')
                self.assertIn('differing files:', row['reason'])
                self.assertIn('evidence-7.md', row['reason'])
                self.assertEqual((worker/'evidence-7.md').read_text(), 'stale worker authority')
                self.assertTrue((worker/'owner-scope-7').exists())
                self.assertEqual((worker/marker).read_text(), 'active worker')
                self.assertNotIn('SYNC-VERIFY OK', r.stdout)

    def test_every_failed_phase_publishes_precise_reason(self):
        for phase in ('pack', 'snapshot', 'exchange', 'install', 'receive', 'decision_inventory.py', 'receipt'):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as d:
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
if [ "$FAIL_PHASE" = install ] && [[ "$cmd" == *state_generation.py*"snapshot"* ]]; then
  printf 'concurrent write' > "$LOCAL_WORK/baloot-autopilot3/baloot-state/guidance-7-fixture.md"
fi
bash -c "$cmd"
''')
                env['FAIL_PHASE'] = phase
                r = subprocess.run(['bash', '-c', script+'\nrun_handler ap3-sync'], env=env,
                                   capture_output=True, text=True, timeout=20)
                self.assertNotEqual(r.returncode, 0, r.stdout+r.stderr)
                row = json.loads((root/'local/baloot-autopilot3/baloot-state/sync-result.json').read_text())
                self.assertEqual(row['status'], 'failed')
                self.assertIn('fixture', row['reason'])
                self.assertIn('rc=', row['reason'])
                self.assertIn('SYNC-RESULT: ', r.stdout)

    def test_invalid_request_and_silent_transport_have_failure_receipts(self):
        for command, silent in (('run_handler "ap3-sync 7 invalid invalid"', False),
                                ('run_handler ap3-sync', True)):
            with self.subTest(silent=silent), tempfile.TemporaryDirectory() as d:
                root, script, env = self.fixture(d)
                if silent: (root/'bin/ssh').write_text('#!/bin/bash\nexit 17\n')
                r = subprocess.run(['bash', '-c', script+'\n'+command], env=env,
                                   capture_output=True, text=True, timeout=20)
                self.assertNotEqual(r.returncode, 0)
                row = json.loads((root/'local/baloot-autopilot3/baloot-state/sync-result.json').read_text())
                self.assertEqual(row['status'], 'failed')
                self.assertIn('code transfer/install failed (rc=17)' if silent else 'invalid exact sync request', row['reason'])
                self.assertIn('SYNC-RESULT: ', r.stdout)

    def test_repeat_sync_with_many_claim_stamps_preserves_inodes_and_host_data(self):
        with tempfile.TemporaryDirectory() as d:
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
            r = subprocess.run(['bash', '-c', script+code], env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stdout+r.stderr)
            for host in ('local', 'remote'):
                s = root/host/'baloot-autopilot3/baloot-state'
                self.assertEqual((s/'sknana-working.json').read_text(), host)
                self.assertEqual((s/'lastclaim-7').read_text(), 'remote')

    def test_code_generation_matches_source_despite_writer_temps(self):
        from code_generation import source_generation
        with tempfile.TemporaryDirectory() as d:
            root, script, env = self.fixture(d)
            for name in ('.lesson-random', 'sup/helper.py.tmp', 'sup/.writer.tmp.random'):
                p = root/'remote/baloot-autopilot3'/name; p.write_text('changing writer temp')
            expected = source_generation(root/'remote')['generation']
            r = subprocess.run(['bash', '-c', script+'\nap3_sync_code'], env=env,
                               capture_output=True, text=True, timeout=20)
            self.assertEqual(r.returncode, 0, r.stdout+r.stderr)
            pointer = json.loads((root/'local/codex-tasks/.ap3-current.json').read_text())
            self.assertEqual(pointer['generation'], expected)


class UnholdSync(unittest.TestCase):
    def test_exact_sync_refusal_explains_mismatch_without_labels_or_raw_receipt(self):
        from sup.tests.c2_fixture_runtime import install as runtime
        for failure in ('revision', 'generation', 'stale', 'failed', 'duplicate', 'malformed'):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as d:
                root = Path(d); pilot = root/'baloot-autopilot3'; state = pilot/'baloot-state'
                state.mkdir(parents=True); runtime(pilot/'sup')
                (state/'evidence-7.md').write_text('unchanged authoritative evidence')
                commands = root/'codex-tasks/sknana-cmd'; commands.mkdir(parents=True)
                bins = root/'bin'; bins.mkdir()
                for name, body in {'git': 'echo aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n',
                                   'gh': 'touch "$TEST_LABEL_WRITES"\n'}.items():
                    p = bins/name; p.write_text('#!/bin/bash\n'+body); p.chmod(0o755)
                sleeper = bins/'sleep'
                sleeper.write_text('#!'+sys.executable+'\n'+'''import json,os,time
from pathlib import Path
failure=os.environ['TEST_FAILURE']
for command in Path(os.environ['TEST_COMMANDS']).glob('*.cmd'):
    _,pr,revision,generation=command.read_text().split()
    row=dict(version=1,status='ok',observed=time.time(),state_revision='a'*64,
             code_generation=generation,pr_revisions={pr:revision},reason='PRIVATE_RECEIPT_TEXT')
    if failure=='revision':row['pr_revisions'][pr]='b'*64
    elif failure=='generation':row['code_generation']='c'*64
    elif failure=='stale':row['observed']-=601
    elif failure=='failed':row['status']='failed'
    line='SYNC-RESULT: '+json.dumps(row)+'\\n'
    if failure=='duplicate':line+=line
    elif failure=='malformed':line='SYNC-RESULT: {\\n'
    command.with_suffix('.out').write_text(line)
'''); sleeper.chmod(0o755)
                script = root/'unhold.sh'
                script.write_text((SUP/'unhold.sh').read_text().replace('/home/khalid/work', str(root)))
                env = dict(os.environ, PATH=str(bins)+':'+os.environ['PATH'], TEST_COMMANDS=str(commands),
                           TEST_FAILURE=failure, TEST_LABEL_WRITES=str(root/'labels'))
                r = subprocess.run(['bash', str(script), '7'], env=env, capture_output=True, text=True, timeout=15)
                self.assertEqual(r.returncode, 3, r.stdout+r.stderr)
                self.assertFalse((root/'labels').exists())
                self.assertIn('release deferred', r.stderr)
                self.assertNotIn('PRIVATE_RECEIPT_TEXT', r.stderr)
                if failure in ('duplicate', 'malformed'):
                    self.assertIn('sync exact snapshot unavailable or malformed', r.stderr)
                else:
                    self.assertIn('sync exact snapshot refused for PR #7', r.stderr)
                    request = next(commands.glob('*.cmd')).read_text().split()
                    self.assertIn('expected_revision='+request[2], r.stderr)
                    self.assertIn('expected_generation='+request[3], r.stderr)
                    if failure=='revision': self.assertIn('received_revision='+('b'*64), r.stderr)
                    elif failure=='generation': self.assertIn('received_generation='+('c'*64), r.stderr)
                    elif failure=='stale': self.assertIn('required 0..600', r.stderr)
                    else: self.assertIn('status=failed', r.stderr)

    def test_release_lock_timeout_has_diagnostic(self):
        from sup.tests.test_audit8_b9_shell import Unhold as Fixture
        fixture = Fixture(); fixture.setUp()
        try:
            flock = fixture.root/'bin/flock'; flock.write_text('#!/bin/bash\nexit 1\n'); flock.chmod(0o755)
            r = fixture.run_('7', 'prepared')
            self.assertEqual(r.returncode, 3, r.stdout+r.stderr)
            self.assertIn('prep claim lock timeout; release deferred', r.stderr)
            self.assertFalse((fixture.root/'calls').exists())
        finally: fixture.doCleanups()

    def test_bound_release_rejects_changes_even_before_first_sync_revision(self):
        import hashlib
        from sup.tests.test_audit8_b9_shell import Unhold as Fixture
        for change in ('grant', 'epoch', 'open-incident', 'handled-bytes'):
            with self.subTest(change=change):
                fixture = Fixture(); fixture.setUp()
                try:
                    state = fixture.root/'baloot-state'; identity = 'a'*64
                    row = dict(epoch=1, count=0, signature='', regate='', stopped=False, grant=identity)
                    handled = state/'ESCALATE-7.handled-telegram-10'; handled.write_text('approved incident')
                    digest = hashlib.sha256(handled.read_bytes()).hexdigest()
                    if change == 'grant': row['grant'] = 'b'*64
                    elif change == 'epoch': row['epoch'] = 2
                    elif change == 'open-incident': (state/'ESCALATE-7').write_text('new incident')
                    else: handled.write_text('new archived incident')
                    (state/'pr-lifecycle-7.json').write_text(json.dumps(row))
                    r = fixture.run_('7', 'needs-fix', identity, '1', handled.name, digest)
                    self.assertEqual(r.returncode, 3, r.stdout+r.stderr)
                    self.assertIn('continuation release binding changed', r.stderr)
                    self.assertFalse((fixture.root/'calls').exists())
                finally: fixture.doCleanups()

    def test_github_exit_3_after_mutation_boundary_is_uncertain_not_retryable(self):
        from sup.tests.test_audit8_b9_shell import Unhold as Fixture
        fixture = Fixture(); fixture.setUp()
        try:
            gh = fixture.root/'bin/gh'; gh.write_text('#!/bin/bash\nexit 3\n')
            r = fixture.run_('7', 'prepared')
            self.assertEqual(r.returncode, 1, r.stdout+r.stderr)
        finally: fixture.doCleanups()

    def test_exact_sync_still_defers_real_authority_race_but_allows_bookkeeping(self):
        from sup.tests.c2_fixture_runtime import install as runtime
        for mutation, expected in (('evidence-7.md', 3), ('guidance-7.md', 3),
                                   ('pr-lifecycle-7.json', 3), ('ESCALATE-7', 3),
                                   ('owner-telegram-state.json', 0), ('decision-inventory.json', 0),
                                   ('lastclaim-7', 0)):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as d:
                root = Path(d); pilot = root/'baloot-autopilot3'; state = pilot/'baloot-state'
                state.mkdir(parents=True); runtime(pilot/'sup')
                commands = root/'codex-tasks/sknana-cmd'; commands.mkdir(parents=True)
                bins = root/'bin'; bins.mkdir()
                for name, body in {'git': 'echo aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n',
                                   'gh': 'touch "$TEST_LABEL_WRITES"\n'}.items():
                    p = bins/name; p.write_text('#!/bin/bash\n'+body); p.chmod(0o755)
                sleeper = bins/'sleep'
                sleeper.write_text('#!'+sys.executable+'\n'+'''import json,os,time
from pathlib import Path
for command in Path(os.environ['TEST_COMMANDS']).glob('*.cmd'):
    _,pr,revision,generation=command.read_text().split()
    row=dict(version=1,status='ok',observed=time.time(),state_revision='a'*64,code_generation=generation,pr_revisions={pr:revision})
    command.with_suffix('.out').write_text('SYNC-RESULT: '+json.dumps(row)+'\\n')
path=Path(os.environ['TEST_STATE'])/os.environ['TEST_MUTATION']
if path.name.startswith('pr-lifecycle'):
    path.write_text(json.dumps(dict(epoch=1,count=0,signature='',regate='',stopped=False,grant='')))
else:path.write_text('changed during sync')
'''); sleeper.chmod(0o755)
                (state/'evidence-7.md').write_text('original')
                script = root/'unhold.sh'
                script.write_text((SUP/'unhold.sh').read_text().replace('/home/khalid/work', str(root)))
                env = dict(os.environ, PATH=str(bins)+':'+os.environ['PATH'], TEST_COMMANDS=str(commands),
                           TEST_STATE=str(state), TEST_MUTATION=mutation, TEST_LABEL_WRITES=str(root/'labels'))
                r = subprocess.run(['bash', str(script), '7'], env=env, capture_output=True, text=True, timeout=15)
                self.assertEqual(r.returncode, expected, r.stdout+r.stderr)
                self.assertEqual((root/'labels').exists(), expected == 0)
                if expected: self.assertIn('PR state changed during sync; release deferred', r.stderr)

    def test_generic_success_cannot_release_a_pr_without_exact_receipt(self):
        from sup.tests.c2_fixture_runtime import install as runtime
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); pilot = root/'baloot-autopilot3'; state = pilot/'baloot-state'
            state.mkdir(parents=True); runtime(pilot/'sup')
            commands = root/'codex-tasks/sknana-cmd'; commands.mkdir(parents=True)
            bin_dir = root/'bin'; bin_dir.mkdir()
            for name, body in {
                'git': 'echo aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n',
                'gh': 'touch "$TEST_LABEL_WRITES"\n',
                'sleep': '''[ ! -e "$TEST_SLEEP_SEEN" ] || exit 7
touch "$TEST_SLEEP_SEEN"
for p in "$TEST_COMMANDS"/*.cmd; do printf 'SYNC-VERIFY OK\\n' > "${p%.cmd}.out"; done
''',
            }.items():
                p = bin_dir/name; p.write_text('#!/bin/bash\n'+body); p.chmod(0o755)
            (state/'evidence-7.md').write_text('exact evidence')
            script = root/'unhold.sh'
            script.write_text((SUP/'unhold.sh').read_text().replace('/home/khalid/work', str(root)))
            env = dict(os.environ, PATH=str(bin_dir)+':'+os.environ['PATH'], TEST_COMMANDS=str(commands),
                       TEST_SLEEP_SEEN=str(root/'polled'), TEST_LABEL_WRITES=str(root/'labels'))
            r = subprocess.run(['bash', str(script), '7'], env=env, capture_output=True, text=True, timeout=10)
            self.assertNotEqual(r.returncode, 0, r.stdout+r.stderr)
            self.assertFalse((root/'labels').exists())
            rows = list(commands.glob('*.cmd')); self.assertEqual(len(rows), 1)
            request = rows[0].read_text().split()
            self.assertEqual(request[:2], ['ap3-sync', '7'])
            self.assertEqual(len(request), 4)
            self.assertTrue(all(len(digest) == 64 for digest in request[2:]))


if __name__ == '__main__': unittest.main()
