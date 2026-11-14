"""ProducerTests: rounds methods; dependencies resolve through the public entry."""


class RoundsMethods:
    def test_debate_converges_after_revisions_and_preserves_first_round(self):
        saved = self.debate_launcher(converge=3)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        self.assertEqual(len(self.launched), 6)
        self.assertEqual([r['differences'] for r in out['rounds']], [['APPROACH'], ['APPROACH'], []])
        for path, raw in saved.items(): self.assertEqual(path.read_bytes(), raw)
        root = self._test_api.Path(out['directory'])
        self.assertEqual((root/'codex-position.md').read_bytes(), (root/'round-1/codex-position.md').read_bytes())
        self.assertIn('APPROACH: shared', (root/'packet.md').read_text())
        self.assertEqual(self.reviewed, ['Codex', 'Claude'])
        self.p.validate(self.agreements/'S1', self.slice, self.p.packet_path(self.slice))

    def test_debate_round_two_agrees(self):
        self.debate_launcher(converge=2)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        self.assertEqual(len(self.launched), 4)

    def test_nested_round_two_finalizes_through_live_review_reader(self):
        spec = self._test_api.importlib.util.spec_from_file_location('review_cli_nested', self._test_api.SUP/'agreement-producer.py')
        cli = self._test_api.importlib.util.module_from_spec(spec); spec.loader.exec_module(cli)
        self.debate_launcher(converge=2)
        def review(directory, agent, packet):
            assent = self.review(directory, agent, packet)
            if agent == 'Codex':
                return assent
            result = self._test_api.subprocess.CompletedProcess([], 0, self._test_api.json.dumps(dict(subtype='success', result=self._test_api.json.dumps(assent))))
            with self._test_api.patch.object(cli.subprocess, 'run', return_value=result) as run:
                answer = cli.review_live(directory, agent, packet, 'fixture')
            payload = self._test_api.json.loads(run.call_args.kwargs['input'].split('\n', 1)[1])
            for author in ('codex', 'claude'):
                self.assertIn('APPROACH: shared', payload['documents'][author+'-position.md'])
                self.assertFalse((directory/'round-2'/(author+'-position.md')).exists())
            return answer
        self.p.review = review
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        self.assertEqual(len(self.launched), 4)
        self.p.validate(self.agreements/'S1', self.slice, self.p.packet_path(self.slice))

    def test_retry_resumes_retained_consensus_without_position_model_runs(self):
        first = self.failed_consensus()
        root = self._test_api.Path(first['directory'])
        saved = self._test_api.ap.debate.inventory(root/'round-2')
        with self._test_api.patch.object(self.p, 'launch', side_effect=AssertionError('must reuse retained positions')):
            out = self.produce(retry=True)
        self.assertEqual(out['status'], 'agreed', out)
        self.assertEqual(out['directory'], first['directory'])
        self.assertEqual(len(self.launched), 4)
        self.assertEqual(self.reviewed, ['Codex', 'Claude'])
        self.assertEqual(saved, self._test_api.ap.debate.inventory(root/'round-2'))
        self.p.validate(self.agreements/'S1', self.slice, self.p.packet_path(self.slice))

    def test_consensus_resume_rechecks_nested_round_before_any_model_call(self):
        first = self.failed_consensus()
        root = self._test_api.Path(first['directory'])
        (root/'round-2/codex/codex-position.md').write_text('tampered')
        with self._test_api.patch.object(self.p, 'launch', side_effect=AssertionError('no new positions')):
            out = self.produce(retry=True)
        self.assertEqual(out['status'], 'failed', out)
        self.assertIn('debate round changed files', out['reason'])
        self.assertEqual(out['directory'], first['directory'])
        self.assertFalse(self.reviewed)
        self.assertFalse(self.posted)

    def test_legacy_flat_revision_rounds_still_verify_and_review(self):
        from isolation_audit import access_events, seal
        self.debate_launcher(converge=2)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        root = self._test_api.Path(out['directory']); d = root/'round-2'
        # Reconstruct the old simultaneous flat revision protocol, with its
        # original shared revision context and freshly sealed fixture receipts.
        works = {agent: self._test_api.ap.debate.position_directory(d, agent, 2) for agent in ('Codex', 'Claude')}
        for agent in ('Codex', 'Claude'):
            name = agent.lower()
            work = works[agent]
            self._test_api.shutil.copyfile(work/(name+'-position.md'), d/(name+'-position.md'))
            ev = d/(name+'-isolation')
            self._test_api.shutil.copytree(work/(name+'-isolation'), ev)
            cfg = self._test_api.json.loads((ev/'config.json').read_text())
            cfg['position']['revision_sha256'] = self._test_api.pa.sha(d/'revision.json')
            (ev/'config.json').write_text(self._test_api.json.dumps(cfg))
            old = self.fixture.d
            try:
                self.fixture.d = d; self.fixture.reseal(agent)
            finally:
                self.fixture.d = old
            meta, _ = self._test_api.pa.document(d/(name+'-position.md'))
            rows = [self._test_api.json.loads(line) for line in (ev/'proxy.jsonl').read_text().splitlines()]
            for row in rows: row['run_id'] = meta['run_id']
            (ev/'proxy.jsonl').write_text(''.join(self._test_api.json.dumps(row)+'\n' for row in rows))
            _, complete = access_events(ev, cfg, 'prove')
            seal(ev, cfg, meta['run_id'], 'prove', 0, complete)
            self._test_api.shutil.rmtree(work)
        audit = self._test_api.json.loads((root/'debate.json').read_text()); audit.pop('protocol')
        # Legacy layout is an explicit historical contract, not a fallback for
        # a v2 round whose declared artifacts went missing.
        (root/'position-layout.json').unlink()
        for row in audit['rounds']:
            r = root/('round-'+str(row['round']))
            (r/'position-layout.json').unlink()
            row['files'] = self._test_api.ap.debate.inventory(r)
            self._test_api.ap.atomic_json(r/'status.json', row)
        self._test_api.ap.atomic_json(root/'debate.json', audit)
        comparison, body = self._test_api.pa.document(root/'comparison.md')
        comparison['debate_sha256'] = self._test_api.pa.sha(root/'debate.json')
        self._test_api.doc(root/'comparison.md', comparison, body)
        metadata, _ = self._test_api.pa.document(root/'agreement.md')
        metadata['comparison_sha256'] = self._test_api.pa.sha(root/'comparison.md')
        self.publish(root, metadata)
        self.p.validate(root, self.slice, root/'packet.md')
        spec = self._test_api.importlib.util.spec_from_file_location('review_cli_flat', self._test_api.SUP/'agreement-producer.py')
        cli = self._test_api.importlib.util.module_from_spec(spec); spec.loader.exec_module(cli)
        result = self._test_api.subprocess.CompletedProcess([], 0, self._test_api.json.dumps(dict(subtype='success', result='{}')))
        with self._test_api.patch.object(cli.subprocess, 'run', return_value=result) as run:
            cli.review_live(root, 'Claude', root/'packet.md', 'fixture')
        payload = self._test_api.json.loads(run.call_args.kwargs['input'].split('\n', 1)[1])
        self.assertIn('APPROACH: shared', payload['documents']['codex-position.md'])
