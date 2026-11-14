"""ProducerTests: owner methods; dependencies resolve through the public entry."""


class OwnerMethods:
    def test_explicit_reciprocal_adoption_converges_without_swapping(self):
        self.debate_launcher(converge=99, adopt=True)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        self.assertEqual([r['differences'] for r in out['rounds']], [['APPROACH'], []])
        root = self._test_api.Path(out['directory'])
        for agent, peer in (('Codex', 'Claude'), ('Claude', 'Codex')):
            work = root/'round-2'/agent.lower()
            meta, body = self._test_api.pa.document(work/(agent.lower()+'-position.md'))
            self.assertEqual(meta['field_decisions']['APPROACH'], dict(action='ADOPT', **{'from': peer}))
            self.assertEqual(self._test_api.pa.validate_position(body)['APPROACH'], 'Claude proposal')
        self.assertIn('APPROACH: Claude proposal', (root/'packet.md').read_text())
        self.p.validate(self.agreements/'S1', self.slice, self.p.packet_path(self.slice))

    def test_prose_adoption_leaves_binding_disagreement_for_owner(self):
        path = self.fixture.d/'claude-position.md'
        meta, body = self._test_api.pa.document(path)
        self._test_api.doc(path, meta, body.replace('README_IMPACT: fixture', 'README_IMPACT: REQUIRED'))
        self.fixture.reseal('Claude')
        self.debate_launcher(converge=99, adopt=True)
        out = self.produce()
        self.assertEqual(out['status'], 'owner-decision', out)
        self.assertEqual(len(out['rounds']), 5)
        self.assertEqual(out['rounds'][-1]['differences'], ['README_IMPACT'])
        root = self._test_api.Path(out['directory'])
        self.assertIn('README_IMPACT: fixture', (root/'owner-A.md').read_text())
        self.assertIn('README_IMPACT: REQUIRED', (root/'owner-B.md').read_text())
        self.assertFalse(self.posted)

    def test_debate_five_rounds_queue_owner_question_once(self):
        self.debate_launcher(converge=99)
        out = self.produce()
        self.assertEqual(out['status'], 'owner-decision', out)
        self.assertEqual(len(self.launched), 10)
        self.assertEqual(len(out['rounds']), 5)
        self.assertEqual(self.owner_questions[0][1], 'Choose packet for S1: A (Codex) or B (Claude)?')
        root = self._test_api.Path(out['directory'])
        manifest = self._test_api.json.loads((root/'owner-candidates.json').read_text())
        for choice in ('A', 'B'):
            self.assertEqual(manifest['packets'][choice], self._test_api.pa.sha(root/('owner-'+choice+'.md')))
        for agent, choice in (('Codex', 'A'), ('Claude', 'B')):
            meta, body = self._test_api.pa.document(root/'round-5'/agent.lower()/(agent.lower()+'-position.md'))
            self.assertEqual(meta['field_decisions']['APPROACH']['action'], 'OBJECTION')
            self.assertIn('APPROACH: '+agent+' proposal', body)
            self.assertIn('APPROACH: '+agent+' proposal', (root/('owner-'+choice+'.md')).read_text())
        escalation = (self.state/'ESCALATE-agreement-S1').read_text()
        self.assertIn('النهج', escalation)
        self.assertIn('| Codex (A) | Claude (B) |', escalation)
        self.assertFalse(self.posted)
        self.produce()
        self.produce(retry=True)
        self.assertEqual(len(self.launched), 10)
        self.assertEqual(len(self.owner_questions), 1)

    def test_malformed_revision_and_changed_earlier_round_fail_closed(self):
        for kwargs in (dict(malformed=True), dict(mutate=True)):
            with self.subTest(kwargs=kwargs):
                self.debate_launcher(converge=3, **kwargs)
                out = self.produce(retry=True)
                self.assertEqual(out['status'], 'failed', out)
                self.assertEqual(out['rounds'][-1]['status'], 'failed')
                self.assertFalse(self.posted)
                self.assertFalse(self.reviewed)
                self.p.launch = self.launch

    def test_owner_selected_packet_completes_publication(self):
        self.debate_launcher(converge=99)
        first = self.produce()
        self.assertEqual(first['status'], 'owner-decision', first)
        root = self._test_api.Path(first['directory'])
        self.p.owner = self.selection_owner(root)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        self.assertEqual(len(self.launched), 10)
        self.assertEqual((self.agreements/'S1/packet.md').read_bytes(), (root/'owner-B.md').read_bytes())
        comparison = self._test_api.pa.document(self.agreements/'S1/comparison.md')[0]
        self.assertEqual(comparison['resolution'], 'owner')
        self.p.validate(self.agreements/'S1', self.slice, self.p.packet_path(self.slice))
        # Admission rechecks the chain instead of trusting the saved selection.
        (self.root/'chain.tsv').write_text('forged')
        with self.assertRaises(ValueError):
            self.p.validate(self.agreements/'S1', self.slice, self.p.packet_path(self.slice))

    def test_owner_can_choose_codex_packet_too(self):
        self.debate_launcher(converge=99)
        first = self.produce(); root = self._test_api.Path(first['directory'])
        self.p.owner = self.selection_owner(root, answer='A')
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        self.assertEqual((self.agreements/'S1/packet.md').read_bytes(), (root/'owner-A.md').read_bytes())

    def test_owner_selected_packet_requires_checkpoint_on_admission_replay(self):
        self.debate_launcher(converge=99)
        first = self.produce(); root = self._test_api.Path(first['directory'])
        self.p.owner = self.selection_owner(root)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        (self.root/'chain.tsv.checkpoint.json').unlink()
        with self.assertRaisesRegex(ValueError, 'echoed checkpoint'):
            self.p.validate(self.agreements/'S1', self.slice, self.p.packet_path(self.slice))

    def test_owner_choice_cannot_bypass_either_agents_unresolved_question(self):
        path = self.fixture.d/'claude-position.md'
        meta, body = self._test_api.pa.document(path)
        self._test_api.doc(path, meta, body.replace('UNRESOLVED_QUESTIONS: none', 'UNRESOLVED_QUESTIONS: Which game rule?'))
        self.fixture.reseal('Claude')
        self.debate_launcher(converge=99)
        first = self.produce(); root = self._test_api.Path(first['directory'])
        self.assertEqual(first['status'], 'owner-decision', first)
        self.p.owner = self.selection_owner(root, answer='A')
        out = self.produce()
        self.assertNotEqual(out['status'], 'agreed', out)
        self.assertIn('unresolved', out['reason'])
        self.assertFalse(self.posted)

    def test_tampered_candidate_is_a_failure(self):
        self.debate_launcher(converge=99)
        first = self.produce(); root = self._test_api.Path(first['directory'])
        self.p.owner = self.selection_owner(root)
        (root/'owner-B.md').write_text('forged packet')
        out = self.produce()
        self.assertEqual(out['status'], 'failed', out)
        self.assertFalse(self.posted)

    def test_wrong_manifest_hash_cannot_inherit_chained_selection(self):
        self.debate_launcher(converge=99)
        first = self.produce(); root = self._test_api.Path(first['directory'])
        self.p.owner = self.selection_owner(root)
        manifest = self._test_api.json.loads((root/'owner-candidates.json').read_text())
        (root/'owner-candidates.json').write_text(self._test_api.json.dumps(manifest))
        out = self.produce()
        self.assertEqual(out['status'], 'owner-decision', out)
        self.assertIn('candidate hashes', out['reason'])
        self.assertFalse(self.posted)

    def test_replay_refuses_tampered_round_without_rewriting_its_files(self):
        self.debate_launcher(converge=2)
        self.assertEqual(self.produce()['status'], 'agreed')
        d = self.agreements/'S1'
        answer = d/'round-2/claude/claude-position.md'
        answer.write_text('malformed tampering')
        with self.assertRaises(ValueError):
            self.p.validate(d, self.slice, self.p.packet_path(self.slice))
        self.assertEqual(answer.read_text(), 'malformed tampering')
        self.assertFalse((d/'round-2/claude/claude-position.rejected.md').exists())

    def test_forged_or_unverified_owner_selection_refuses(self):
        self.debate_launcher(converge=99)
        first = self.produce()
        self.assertEqual(first['status'], 'owner-decision', first)
        root = self._test_api.Path(first['directory'])
        self.p.owner = self.selection_owner(root, forged=True)
        out = self.produce()
        self.assertNotEqual(out['status'], 'agreed', out)
        self.assertFalse(self.posted)
