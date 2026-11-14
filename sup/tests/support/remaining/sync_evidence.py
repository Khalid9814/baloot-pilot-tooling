"""EvidenceCustodySync: sync evidence methods; dependencies resolve through the public entry."""


class SyncEvidenceMethods:
    def test_1726_prep6_bound_custodian_wins_in_both_directions_with_backups(self):
        for owner in ('khalidWorks', 'sknana'):
            with self.subTest(owner=owner), self._test_api.tempfile.TemporaryDirectory() as d:
                worker, central = self.fixture(self._test_api.Path(d), owner)
                local, remote, result = self.reconcile(worker, central)
                winner = remote if owner == 'khalidWorks' else local
                names = ('evidence-1726.md', 'evidence-1726.md.identity.json')
                self.assertEqual(result['pull']['evidence_conflicts']['1726']['winner'],
                                 'remote' if owner == 'khalidWorks' else 'local')
                self._test_api.install(worker, result['pull'], local)
                self._test_api.install(central, result['push'], remote)
                for state in (worker, central):
                    for name in names:
                        self.assertEqual(self._test_api.snapshot(state)['files'][name], winner['files'][name])
                    for source in (local, remote):
                        for name in names:
                            if name not in source['files']: continue
                            raw = self._test_api.base64.b64decode(source['files'][name]['data'])
                            self.assertTrue(any(p.read_bytes() == raw for p in
                                                (state/'.state-conflicts').rglob(name)))
                    self.assertEqual(self._test_api.json.loads((state/'ALERTS-state-evidence-1726.json').read_text())['status'], 'resolved')
                self.assertEqual((worker/'guidance-1727.md').read_bytes(), b'unrelated release authority')

    def test_unknown_stale_or_contradictory_binding_quarantines_only_evidence(self):
        for fault in ('head-unavailable', 'old-head', 'bad-seal', 'missing-receipt',
                      'missing-claim', 'working-owner', 'different-lease-run', 'pre-claim-run',
                      'malformed-receipt', 'malformed-lease', 'symlink-receipt', 'working-symlink'):
            with self.subTest(fault=fault), self._test_api.tempfile.TemporaryDirectory() as d:
                worker, central = self.fixture(self._test_api.Path(d))
                heads = {'1726': self.head}
                if fault == 'head-unavailable': heads = {}
                elif fault == 'old-head': heads = {'1726': 'f'*40}
                elif fault == 'bad-seal': (central/'evidence-1726.md').write_bytes(b'changed after sealing')
                elif fault == 'missing-receipt': (central.parent/'baloot-runs/prep6.k1kB/gate-run.json').unlink()
                elif fault == 'missing-claim': (central/'claimlock-1726/holder').unlink()
                elif fault == 'working-owner': (central/'working-1726').write_text('456')
                elif fault == 'working-symlink': (central/'working-1726').symlink_to(central/'missing-working')
                elif fault == 'pre-claim-run': self._test_api.os.utime(central.parent/'baloot-runs/prep6.k1kB/gate-run.json', (99, 99))
                elif fault == 'malformed-receipt': (central.parent/'baloot-runs/prep6.k1kB/gate-run.json').write_text('[]')
                elif fault == 'symlink-receipt':
                    receipt = central.parent/'baloot-runs/prep6.k1kB/gate-run.json'
                    saved = receipt.with_suffix('.saved'); receipt.rename(saved); receipt.symlink_to(saved)
                else:
                    leases = central/'task-leases'; leases.mkdir()
                    (leases/'TASK.json').write_text('[]' if fault == 'malformed-lease' else
                        self._test_api.json.dumps(dict(pr=1726, host='khalidWorks', run='prep6.other', phase='bound',
                                        identity=dict(pid=123, boot='fixture-boot', created=50))))
                local, remote, result = self.reconcile(worker, central, heads)
                self.assertIsNone(result['pull']['evidence_conflicts']['1726']['winner'])
                for state, incoming, before in ((worker, result['pull'], local), (central, result['push'], remote)):
                    self._test_api.install(state, incoming, before)
                    self.assertEqual((state/'evidence-1726.md').read_bytes(), self._test_api.base64.b64decode(before['files']['evidence-1726.md']['data']))
                    self.assertEqual(self._test_api.json.loads((state/'ALERTS-state-evidence-1726.json').read_text())['status'], 'quarantined')
                    self.assertTrue(list((state/'.state-conflicts').rglob('evidence-1726.md')))
                self.assertTrue((worker/'guidance-1727.md').exists())

    def test_sidecar_conflict_is_never_installed_separately(self):
        with self._test_api.tempfile.TemporaryDirectory() as d:
            worker, central = self.fixture(self._test_api.Path(d))
            (worker/'evidence-1726.md').write_bytes((central/'evidence-1726.md').read_bytes())
            (worker/'evidence-1726.md.identity.json').write_text('{"run":"stale"}')
            local, remote, result = self.reconcile(worker, central)
            self.assertEqual(result['pull']['evidence_conflicts']['1726']['winner'], 'remote')
            self._test_api.install(worker, result['pull'], local)
            self.assertEqual((worker/'evidence-1726.md.identity.json').read_bytes(),
                             (central/'evidence-1726.md.identity.json').read_bytes())

    def test_stale_worker_never_overrides_bound_custody_using_old_baseline(self):
        with self._test_api.tempfile.TemporaryDirectory() as d:
            worker, central = self.fixture(self._test_api.Path(d))
            local, remote = self._test_api.snapshot(worker, 'sknana'), self._test_api.snapshot(central, 'khalidWorks')
            previous = {n:r['sha256'] for n,r in remote['files'].items()}
            result = self._test_api.exchange(local, remote, previous, {'1726':self.head})
            self.assertEqual(result['pull']['evidence_conflicts']['1726']['winner'], 'remote')
            self.assertEqual(result['pull']['files']['evidence-1726.md'], remote['files']['evidence-1726.md'])

    def test_canonical_task_lease_wins_over_stale_worker_lease_replica(self):
        with self._test_api.tempfile.TemporaryDirectory() as d:
            worker, central = self.fixture(self._test_api.Path(d), 'sknana')
            for state in (worker, central):
                leases = state/'task-leases'; leases.mkdir()
                (leases/'TASK.json').write_text(self._test_api.json.dumps(dict(pr=1726, host='sknana', phase='bound',
                    run='prep6.k1kB' if state==central else 'prep6.obsolete', generation='b'*32,
                    identity=dict(pid=123, boot='fixture-boot', created=50, observed=200))))
            local, remote, result = self.reconcile(worker, central)
            self.assertEqual(result['push']['evidence_conflicts']['1726']['winner'], 'local')
            self._test_api.install(central, result['push'], remote)
            self.assertEqual((central/'evidence-1726.md').read_bytes(), (worker/'evidence-1726.md').read_bytes())

    def test_receiver_rechecks_binding_and_repeated_quarantine_keeps_backups(self):
        with self._test_api.tempfile.TemporaryDirectory() as d:
            worker, central = self.fixture(self._test_api.Path(d))
            local, remote, result = self.reconcile(worker, central)
            result['pull']['evidence_conflicts']['1726']['head'] = 'f'*40
            self._test_api.install(worker, result['pull'], local)
            self.assertEqual((worker/'evidence-1726.md').read_bytes(),
                             self._test_api.base64.b64decode(local['files']['evidence-1726.md']['data']))
            backups = {p:p.stat().st_ino for p in (worker/'.state-conflicts').rglob('*') if p.is_file()}
            local, remote, result = self.reconcile(worker, central, {})
            self._test_api.install(worker, result['pull'], local)
            self.assertEqual({p:p.stat().st_ino for p in (worker/'.state-conflicts').rglob('*') if p.is_file()}, backups)
            self.assertEqual(self._test_api.json.loads((worker/'ALERTS-state-evidence-1726.json').read_text())['status'], 'quarantined')

    def test_claim_or_evidence_race_quarantines_pair_and_keeps_other_pr_moving(self):
        for name in ('claimlock-1726/generation', 'evidence-1726.md'):
            with self.subTest(name=name), self._test_api.tempfile.TemporaryDirectory() as d:
                worker, central = self.fixture(self._test_api.Path(d), 'sknana')
                (worker/'last-block-1727').write_text('unrelated worker output')
                local, remote, result = self.reconcile(worker, central)
                (central/name).write_text('concurrent replacement')
                self._test_api.install(central, result['push'], remote)
                self.assertEqual((central/name).read_text(), 'concurrent replacement')
                self.assertEqual(self._test_api.json.loads((central/'ALERTS-state-evidence-1726.json').read_text())['status'], 'quarantined')
                self.assertIn('evidence-1726.md', self._test_api.json.loads((central/'state-generation.json').read_text())['deferred'])
                self.assertEqual((central/'last-block-1727').read_text(), 'unrelated worker output')

    def test_current_head_read_is_fresh_and_unavailable_reads_do_not_abort_exchange(self):
        with self._test_api.tempfile.TemporaryDirectory() as d:
            worker, central = self.fixture(self._test_api.Path(d))
            local, remote = self._test_api.snapshot(worker, 'sknana'), self._test_api.snapshot(central, 'khalidWorks')
            for failure in (self._test_api.subprocess.TimeoutExpired('gh', 10), self._test_api.subprocess.CalledProcessError(1, 'gh')):
                with self._test_api.patch('state_generation.subprocess.run', side_effect=failure):
                    self.assertEqual(self._test_api.current_heads(local, remote), {})
            for answer, expected in (('not-a-head', {}), (self.head, {'1726':self.head})):
                with self._test_api.patch('state_generation.subprocess.run', return_value=self._test_api.subprocess.CompletedProcess([], 0, answer)) as run:
                    self.assertEqual(self._test_api.current_heads(local, remote), expected)
                    self.assertEqual(run.call_args.kwargs['env']['GH_NOCACHE'], '1')
