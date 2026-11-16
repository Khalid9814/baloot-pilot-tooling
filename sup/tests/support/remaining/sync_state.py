"""StateSync: sync state methods; dependencies resolve through the public entry."""


class SyncStateMethods:
    def test_central_epoch_transaction_is_replicated_during_worker_custody(self):
        # prep.lifecycle() executes on central even for sknana slots. Neither
        # the epoch nor its compatibility count is an output of the local slot.
        for marker in ('claimlock-1726', 'working-1726'):
            with self.subTest(marker=marker), self._test_api.tempfile.TemporaryDirectory() as d:
                state = self._test_api.Path(d)
                (state/marker).mkdir()
                (state/'pr-lifecycle-1726.json').write_text('old epoch')
                (state/'nochange-count-1726').write_text('3\n')
                (state/'evidence-1726.md').write_text('worker evidence')
                before = self._test_api.snapshot(state,'sknana')
                incoming = self._test_api.record({'pr-lifecycle-1726.json': b'continued epoch',
                                   'nochange-count-1726': b'0\n',
                                   'evidence-1726.md': b'central evidence'})
                self._test_api.install(state, incoming, before)
                self.assertEqual((state/'pr-lifecycle-1726.json').read_bytes(), b'continued epoch')
                self.assertEqual((state/'nochange-count-1726').read_bytes(), b'0\n')
                self.assertEqual((state/'evidence-1726.md').read_text(), 'worker evidence')
                self.assertEqual(self._test_api.json.loads((state/'state-generation.json').read_text())['deferred'],
                                 ['evidence-1726.md'])

    def test_central_epoch_deletion_and_destination_race_keep_existing_guards(self):
        for name in ('pr-lifecycle-1726.json', 'nochange-count-1726'):
            with self.subTest(name=name), self._test_api.tempfile.TemporaryDirectory() as d:
                state = self._test_api.Path(d); (state/'claimlock-1726').mkdir()
                path = state/name; path.write_bytes(b'old')
                before = self._test_api.snapshot(state,'sknana')
                path.write_bytes(b'concurrent central replica')
                with self.assertRaisesRegex(ValueError, 'destination revision changed during transfer: '+name):
                    self._test_api.install(state, self._test_api.record({name: b'new'}), before, exact_pr=1726)
                self.assertEqual(path.read_bytes(), b'concurrent central replica')
                before = self._test_api.snapshot(state,'sknana')
                self._test_api.install(state, dict(self._test_api.record({}), deleted=[name]), before, exact_pr=1726)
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
        self.assertEqual(self._test_api.pr_revision(retained, 1726), '78164784ce9bb5640f4842ccfb19744b5a85be42c4e717422bf7a4fa294338c4')
        retained['files']['pr-lifecycle-1726.json']['sha256'] = '803c122133be73c6a859c4d3b48e5cfaf74acd2627692497a32dfa8a5441180d'
        self.assertEqual(self._test_api.pr_revision(retained, 1726), '97ed2488658cb96448d21ef596378cee2b75c997870c317bdf118f0e3198067f')

    def test_release_revision_excludes_bookkeeping_and_other_pr_grants(self):
        base = self._test_api.record({'evidence-1726.md': b'evidence', 'owner-continue-1726': b'grant'})
        expected = self._test_api.pr_revision(base, 1726)
        for name in ('owner-telegram-state.json', 'owner-telegram.audit.jsonl',
                     'owner-continue-ask-1726-abc.json', 'owner-request.json',
                     'lastclaim-1726', 'review-batch-1726-abc', 'decision-inventory.json',
                     'owner-continue-1727', 'owner-grants/continue-1727-'+('a'*64)+'.json'):
            with self.subTest(name=name):
                changed = self._test_api.record({'evidence-1726.md': b'evidence', 'owner-continue-1726': b'grant', name: b'new bookkeeping'})
                self.assertEqual(self._test_api.pr_revision(changed, 1726), expected)

    def test_release_revision_tracks_source_authority_content_and_deletion(self):
        with self._test_api.tempfile.TemporaryDirectory() as d:
            state = self._test_api.Path(d)
            for name in ('evidence-1726.md', 'guidance-1726.md', 'owner-scope-1726',
                         'owner-continue-1726', 'pr-lifecycle-1726.json', 'fixcount-1726',
                         'fix-round-limit', 'focus-only.txt',
                         'github-ci-only-1726', 'owner-approved-github-1726',
                         'owner-approval-mode', 'no-light-gate-codes',
                         'owner-grants/continue-1726-'+('a'*64)+'.json'):
                with self.subTest(name=name):
                    path = state/name; path.parent.mkdir(exist_ok=True); path.write_text('first')
                    initial = self._test_api.pr_revision(self._test_api.snapshot(state), 1726)
                    path.write_text('second')
                    self.assertNotEqual(self._test_api.pr_revision(self._test_api.snapshot(state), 1726), initial)
                    path.unlink()
                    self.assertNotEqual(self._test_api.pr_revision(self._test_api.snapshot(state), 1726), initial)

    def test_central_escalation_guard_tracks_open_and_archived_incidents_separately(self):
        with self._test_api.tempfile.TemporaryDirectory() as d:
            state = self._test_api.Path(d); before = self._test_api.escalation_revision(state, 1726)
            path = state/'ESCALATE-1726'; path.write_text('incident')
            self.assertNotEqual(self._test_api.escalation_revision(state, 1726), before)
            opened = self._test_api.escalation_revision(state, 1726)
            path.write_text('new incident')
            self.assertNotEqual(self._test_api.escalation_revision(state, 1726), opened)
            path.rename(state/'ESCALATE-1726.handled-old')
            self.assertNotEqual(self._test_api.escalation_revision(state, 1726), before)
            # The worker sync digest cannot certify local escalation archives.
            self.assertEqual(self._test_api.pr_revision(self._test_api.snapshot(state), 1726), self._test_api.pr_revision(self._test_api.record({}), 1726))

    def test_decision_inventory_refresh_after_new_grant_does_not_change_release_revision(self):
        from decision_inventory import snapshot as decisions, reconcile
        with self._test_api.tempfile.TemporaryDirectory() as d:
            state = self._test_api.Path(d); (state/'owner-continue-1726').write_text('old grant')
            reconcile(state, decisions(state))
            (state/'owner-continue-1726').write_text('L3000 grant')
            before = self._test_api.snapshot(state)
            reconcile(state, decisions(state))
            after = self._test_api.snapshot(state)
            changed = {n for n in before['files'] | after['files'] if before['files'].get(n) != after['files'].get(n)}
            self.assertEqual(changed, {'decision-inventory.json'})
            self.assertEqual(self._test_api.pr_revision(before, 1726), self._test_api.pr_revision(after, 1726))

    def test_first_exchange_uses_central_guidance_and_claim_stamps(self):
        local = self._test_api.record({'guidance-7.md': b'old', 'lastclaim-7': b'999'})
        central = self._test_api.record({'guidance-7.md': b'new', 'lastclaim-7': b'100'})
        self.assertEqual(self._test_api.exchange(local, central)['pull']['files'], central['files'])

    def test_two_way_evidence_conflicts_preserve_both(self):
        # Every ambiguous two-way record fails closed per PR, while unrelated
        # state continues through the same exchange.
        for name in ('last-block-7',):
            local, central = self._test_api.record({name: b'worker'}), self._test_api.record({name: b'central'})
            self.assertIn(name, self._test_api.exchange(local, central)['pull']['record_conflicts'])
            previous = {name: central['files'][name]['sha256']}
            self.assertEqual(self._test_api.exchange(local, central, previous)['push']['files'], local['files'])
        # Repair charges are central authority, including on first exchange and
        # when the worker claims a formerly matching baseline; never two-way.
        # This is a reviewed central account, not authority inferred from a bare
        # scalar. Its adoption covers the exact private worker's losing bytes.
        from sup.tests.test_repair_counter_projection import adopted
        with self._test_api.tempfile.TemporaryDirectory() as d:
            root=self._test_api.Path(d); worker=root/'worker'; central=root/'central'
            worker.mkdir(); central.mkdir()
            (worker/'fixcount-7').write_bytes(b'0'); (central/'fixcount-7').write_bytes(b'5')
            adopted(central,baseline=5,worker=worker)
            local=self._test_api.snapshot(worker,'sknana')
            central=self._test_api.snapshot(central,'khalidWorks')
        for previous in (None, {'fixcount-7': central['files']['fixcount-7']['sha256']}):
            repair = self._test_api.exchange(local, central, previous)
            self.assertEqual(repair['pull']['files'], central['files'])
            self.assertNotIn('fixcount-7', repair['push']['files'])
            self.assertNotIn('fixcount-7', repair['pull']['record_conflicts'])
        local, central = self._test_api.record({'evidence-7.md': b'worker'}), self._test_api.record({'evidence-7.md': b'central'})
        result = self._test_api.exchange(local, central)
        self.assertIsNone(result['pull']['evidence_conflicts']['7']['winner'])
        self.assertEqual(result['pull']['evidence_conflicts']['7']['versions'],
                         dict(local=local['files'], remote=central['files']))
        self.assertNotIn('evidence-7.md', result['pull']['files'])
        self.assertNotIn('evidence-7.md', result['push']['files'])

    def test_runtime_directories_are_pruned_before_walk_and_read(self):
        with self._test_api.tempfile.TemporaryDirectory() as d:
            state = self._test_api.Path(d)
            for name in ('isolation/run/proxy.jsonl', 'gh/cache.json', 'gate-logs/x.out',
                         'git-config-guards/run/config', 'sknana-working.json', 'host-deps-sknana.txt'):
                p = state/name; p.parent.mkdir(parents=True, exist_ok=True); p.write_text('runtime')
            (state/'guidance-7.md').write_text('shared')
            real_walk = self._test_api.os.walk
            visited = []
            def walk(*args, **kwargs):
                for parent, dirs, files in real_walk(*args, **kwargs):
                    visited.append(self._test_api.Path(parent).relative_to(state).as_posix())
                    yield parent, dirs, files
            with self._test_api.patch('state_generation.os.walk', side_effect=walk):
                row = self._test_api.snapshot(state)
            self.assertEqual(set(row['files']), {'guidance-7.md'})
            self.assertEqual(visited, ['.'])

    def test_unchanged_files_are_not_replaced_or_fsynced_and_deletions_still_work(self):
        with self._test_api.tempfile.TemporaryDirectory() as d:
            state = self._test_api.Path(d); p = state/'lastclaim-7'; p.write_text('100')
            before = self._test_api.snapshot(state); inode = p.stat().st_ino
            with self._test_api.patch('state_generation.tempfile.mkstemp', wraps=__import__('tempfile').mkstemp) as stage, \
                    self._test_api.patch('state_generation.snapshot', wraps=self._test_api.snapshot) as scan:
                self._test_api.install(state, dict(version=1,files=before['files']), before)
            self.assertFalse(any(k.get('prefix') == '.state-stage-' for _, k in stage.call_args_list))
            self.assertEqual(scan.call_count, 1)
            self.assertEqual(p.stat().st_ino, inode)
            pulled = self._test_api.exchange(self._test_api.snapshot(state), self._test_api.record({}), {p.name: before['files'][p.name]['sha256']})['pull']
            self._test_api.install(state, pulled, self._test_api.snapshot(state))
            self.assertFalse(p.exists())

    def test_failed_receipt_has_reason_even_if_snapshot_fails(self):
        with self._test_api.tempfile.TemporaryDirectory() as d:
            self.assertTrue(self._test_api.publish(d, 'failed', 'unknown')['reason'])
            with self._test_api.patch('state_generation.snapshot', side_effect=ValueError('source state changed: evidence-7.md')):
                row = self._test_api.publish(d, 'failed', 'unknown', 'state pull failed rc=17')
            self.assertEqual(row['status'], 'failed')
            self.assertIn('evidence-7.md', row['reason'])
            self.assertEqual(self._test_api.json.loads((self._test_api.Path(d)/'sync-result.json').read_text()), row)

    def test_symlink_destination_is_refused_and_mode_does_not_change_content_identity(self):
        with self._test_api.tempfile.TemporaryDirectory() as d:
            state = self._test_api.Path(d); p = state/'guidance-7.md'; p.write_text('old')
            before = self._test_api.snapshot(state); p.chmod(0o600)
            self.assertEqual(self._test_api.snapshot(state), before)
            p.unlink(); p.symlink_to(state/'outside')
            with self.assertRaisesRegex(ValueError, 'symlink'):
                self._test_api.install(state, self._test_api.record({p.name: b'new'}), before)
            self.assertFalse((state/'outside').exists())

    def test_shared_source_mutation_and_corrupt_content_name_the_member(self):
        with self._test_api.tempfile.TemporaryDirectory() as d:
            state = self._test_api.Path(d); p = state/'evidence-7.md'; p.write_text('before')
            before = self._test_api.snapshot(state); read = self._test_api.Path.read_bytes
            def changing(path):
                raw = read(path)
                if path == p: path.write_text('concurrent bytes')
                return raw
            with self._test_api.patch.object(self._test_api.Path, 'read_bytes', changing):
                with self.assertRaisesRegex(ValueError, 'changed during snapshot: evidence-7.md'):
                    self._test_api.snapshot(state)
            incoming = self._test_api.record({p.name: b'new'})
            incoming['files'][p.name]['sha256'] = '0'*64
            with self.assertRaisesRegex(ValueError, 'hash differs: evidence-7.md'):
                self._test_api.install(state, incoming, before)
            self.assertEqual(p.read_text(), 'concurrent bytes')
            self.assertFalse(list(state.glob('.state-stage-*')))
