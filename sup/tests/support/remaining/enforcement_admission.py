"""CaseA_PacketAdmission: enforcement admission methods; dependencies resolve through the public entry."""


class EnforcementAdmissionMethods:
    def test_positive_existing_packet_matches(self):
        s = self._test_api.sl('S1', 1, packet_state='EXISTING')
        self.packet(s, ef=list(reversed(s['expected_files'])))  # same set, order ignored
        out = self.run_plan([s])
        self.assertEqual(out['result'], 'ADMIT')
        self.assertEqual(out['slice']['slice_id'], 'S1')

    def test_base_exactly_20_merges_is_fresh(self):
        s = self._test_api.sl('S1', 1, packet_state='EXISTING')
        self.merges[self._test_api.BASE] = 20
        self.packet(s)
        self.assertEqual(self.run_plan([s])['result'], 'ADMIT')

    def test_i_to_write_without_packet_refused(self):
        out = self.run_plan([self._test_api.sl('S1', 1)])
        self.assertEqual(out['result'], 'PACKET_REQUEST')
        self.assertEqual(out['packet_requests'][0]['request'], 'WRITE')
        why = out['packet_requests'][0]['why']
        self.assertIn('run AGREEMENT', why)
        self.assertIn('refresh agreement_inputs', why)
        self.assertIn('Claude–Codex debate', why)
        self.assertIn('agreement producer writes the agreed packet', why)

    def test_i_to_write_packet_without_dry_run_refused(self):
        s = self._test_api.sl('S1', 1)
        self.packet(s, receipt=False)
        out = self.run_plan([s])
        self.assertEqual(out['packet_requests'][0]['request'], 'DRY_RUN')
        self.assertNotIn('slice', out)

    def test_ii_mismatched_expected_files_refused(self):
        s = self._test_api.sl('S1', 1, packet_state='EXISTING')
        self.packet(s, ef=s['expected_files'] + ['src/extra.ts'])
        out = self.run_plan([s])
        self.assertEqual(out['packet_requests'][0]['request'], 'REWRITE')
        self.assertIn('extra', out['packet_requests'][0]['why'])

    def test_ii_mismatched_objective_refused(self):
        s = self._test_api.sl('S1', 1, packet_state='EXISTING')
        self.packet(s, objective=s['objective'] + ' (paraphrased)')
        out = self.run_plan([s])
        self.assertEqual(out['packet_requests'][0]['request'], 'REWRITE')
        self.assertIn('OBJECTIVE', out['packet_requests'][0]['why'])

    def test_ii_non_exact_paths_refused(self):
        s = self._test_api.sl('S1', 1, packet_state='EXISTING')
        self.packet(s, ef=['new files under scripts/x/'])
        self.assertEqual(self.run_plan([s])['packet_requests'][0]['request'], 'REWRITE')

    def test_ii_plan_placeholder_path_never_admitted(self):
        s = self._test_api.sl('S1', 1, packet_state='EXISTING', expected_files=['apps/api/prisma/migrations/<ts>_x/migration.sql'])
        self.packet(s, ef=['apps/api/prisma/migrations/20261110_x/migration.sql'])
        self.assertIn('placeholder', self.run_plan([s])['packet_requests'][0]['why'])

    def test_iii_packet_base_21_merges_old_refused(self):
        s = self._test_api.sl('S1', 1, packet_state='EXISTING')
        self.merges[self._test_api.BASE] = 21
        self.packet(s)
        self.assertEqual(self.run_plan([s])['packet_requests'][0]['request'], 'REMEASURE')

    def test_iii_base_not_on_main_refused(self):
        s = self._test_api.sl('S1', 1, packet_state='EXISTING')
        self.packet(s, base='b' * 40)
        self.assertEqual(self.run_plan([s])['packet_requests'][0]['request'], 'REMEASURE')

    def test_needs_amend_requires_receipt_even_with_a_self_declared_marker(self):
        s = self._test_api.sl('S1', 1, packet_state='EXISTING_NEEDS_AMEND')
        self.packet(s)
        self.assertEqual(self.run_plan([s])['packet_requests'][0]['request'], 'AMEND')
        self.packet(s, extra='AMENDED_FOR_PLAN: S1\n', receipt=False)
        self.assertEqual(self.run_plan([s])['packet_requests'][0]['request'], 'DRY_RUN')
        self.packet(s, extra='AMENDED_FOR_PLAN: S1\n')
        self.assertEqual(self.run_plan([s])['packet_requests'][0]['request'], 'AMEND')

    def test_merges_counted_on_real_git(self):
        repo = self._test_api.git_repo(self.root / 'r')
        base = self._test_api.sh(repo, 'git', 'rev-parse', 'HEAD')
        for i in range(21):
            self._test_api.commit(repo, f'f{i}.txt', str(i))
        self._test_api.sh(repo, 'git', 'update-ref', 'refs/remotes/origin/main', 'HEAD')
        rows = [dict(number=i+1, merge_commit_sha=sha) for i,sha in enumerate(self._test_api.sh(repo, 'git', 'rev-list', base+'..HEAD').split())]
        self.assertEqual(self._test_api.PN.git_merges_since(repo, base, rows), 21)
        self.assertIsNone(self._test_api.PN.git_merges_since(repo, 'c' * 40))
