"""CaseB_Dependencies: enforcement dependencies methods; dependencies resolve through the public entry."""


class EnforcementDependenciesMethods:
    def test_positive_all_dependencies_done(self):
        p = self.plan()
        self.packet(p[3])
        out = self.run_plan(p, self.done_records(self.ids(p)))
        self.assertEqual(out['result'], 'ADMIT', out['skipped'])

    def test_negative_pr_dependency_open(self):
        p = self.plan()
        self.merged = [(1801, 'ci: queue (QX)')]
        self.open_prs = [dict(number=1900, title='feat: x (P)', headRefName='codex/p', files=[])]
        self.packet(p[3])
        out = self.run_plan(p, self.done_records(self.ids(p)))
        self.assertEqual(out['result'], 'NONE')
        self.assertIn('P (PR) not merged (open PR #1900)', self.reason(out, 'T'))

    def test_negative_check_without_outcome(self):
        p = self.plan()
        self.packet(p[3])
        recs = self.tsv([['O', '2026-11-10', self._test_api.OWNER_URL, 'sup'],
                         ['C', '2026-11-10', 'https://example.org/run/1', 'sup']], self.ids(p))  # no outcome
        out = self.run_plan(p, recs)
        self.assertIn('C (CHECK) has no plan-completions.tsv line', self.reason(out, 'T'))
        self.assertTrue(out['ignored_records'])

    def test_negative_check_without_any_line(self):
        p = self.plan()
        self.packet(p[3])
        recs = self.tsv([['O', '2026-11-10', self._test_api.OWNER_URL, 'sup']], self.ids(p))
        self.assertIn('C (CHECK) has no plan-completions.tsv line', self.reason(self.run_plan(p, recs), 'T'))

    def test_negative_owner_line_not_citing_owner(self):
        p = self.plan()
        self.packet(p[3])
        recs = self.tsv([['C', '2026-11-10', 'https://x.org/1', 'sup', 'COMPLETION', 'ok'],
                         ['O', '2026-11-10', 'supervisor says done', 'sup']], self.ids(p))
        self.assertIn('O (OWNER) has no plan-completions.tsv line citing the owner', self.reason(self.run_plan(p, recs), 'T'))

    def test_owner_ledger_evidence_accepted(self):
        p = self.plan()
        self.packet(p[3])
        recs = self.tsv([['C', '2026-11-10', 'https://x.org/1', 'sup', 'COMPLETION', 'ok'],
                         ['O', '2026-11-10', 'claude-ledger.md 2026-11-10T15:43:45Z OWNER: done, store submitted', 'sup']], self.ids(p))
        self.assertEqual(self.run_plan(p, recs)['result'], 'ADMIT')

    def test_negative_ext_unmerged(self):
        p = self.plan()
        self.merged = [(1800, 'feat(P): x (P)')]
        self.packet(p[3])
        self.assertIn('EXT:QX: queue task not merged', self.reason(self.run_plan(p, self.done_records(self.ids(p))), 'T'))

    def test_negative_merged_number_unmerged(self):
        p = self.plan()
        self.merged_numbers = set()
        self.packet(p[3])
        self.assertIn('merged:#1711: PR #1711 is not merged', self.reason(self.run_plan(p, self.done_records(self.ids(p))), 'T'))

    def test_exact_token_title_match(self):
        p = [self._test_api.sl('LR141-2', 1, status='OPEN_PR'), self._test_api.sl('T', 2, packet_state='EXISTING', depends_on=['LR141-2'])]
        self.packet(p[1])
        for title in ('x (LR141-2X)', 'x (LR141-2-A)', 'x LR141-2 no parens'):
            self.merged = [(1, title)]
            self.assertIn('LR141-2 (PR) not merged', self.reason(self.run_plan(p), 'T'), title)
        self.merged = [(1, 'x (LR141-2)')]
        self.assertEqual(self.run_plan(p)['result'], 'ADMIT')

    def test_two_merged_prs_with_same_id_is_ambiguous(self):
        p = [self._test_api.sl('D', 1, status='OPEN_PR'), self._test_api.sl('T', 2, packet_state='EXISTING', depends_on=['D'])]
        self.packet(p[1])
        self.merged = [(1, 'a (D)'), (2, 'b (D)')]
        out = self.run_plan(p)
        self.assertIn('ambiguous', self.reason(out, 'T'))

    def test_own_slice_done_only_with_exactly_one_merged(self):
        s = self._test_api.sl('S', 1, packet_state='EXISTING')
        self.packet(s)
        self.merged = [(5, 'feat: s (S)')]
        self.assertEqual(self.reason(self.run_plan([s]), 'S'), 'DONE')
        self.merged = [(5, 'feat: s (S)'), (6, 'again (S)')]
        out = self.run_plan([s])
        self.assertNotEqual(self.reason(out, 'S'), 'DONE')
        self.assertTrue(out['ambiguous_completions'])
