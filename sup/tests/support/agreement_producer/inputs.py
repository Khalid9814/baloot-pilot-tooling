"""ProducerTests: inputs methods; dependencies resolve through the public entry."""


class InputsMethods:
    def test_output_validates_and_second_run_does_not_launch(self):
        out = self.produce(); self.assertEqual(out['status'], 'agreed')
        d = self.agreements/'S1'
        self._test_api.pa.check(d, 'S1', self.state/'plan-packets/S1.md', self.p.base,
                 lambda n:self.posted[n], self.p.owner_source, primary_source=self.p.primary_source,
                 slice_intent=self.slice, owner=self.p.owner)
        self.assertEqual(self.reviewed, ['Codex', 'Claude'])
        self.assertEqual(len(self.dryruns), 1)
        self.produce(); self.assertEqual(len(self.launched), 2)

    def test_paraphrased_agent_objectives_are_ignored_in_favor_of_plan_bytes(self):
        for agent in ('Codex', 'Claude'):
            path = self.fixture.d/(agent.lower()+'-position.md')
            meta, body = self._test_api.pa.document(path)
            objective = 'OBJECTIVE: '+agent+' paraphrases the task'
            if 'OBJECTIVE: objective of S1' in body:
                body = body.replace('OBJECTIVE: objective of S1', objective)
            else:
                body = objective+'\n'+body
            self._test_api.doc(path, meta, body)
            self.fixture.reseal(agent)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        packet = (self.agreements/'S1/packet.md').read_text()
        self.assertEqual([line for line in packet.splitlines() if line.startswith('OBJECTIVE:')],
                         ['OBJECTIVE: '+self.slice['objective']])
        self.assertIn('Codex paraphrases', self._test_api.pa.document(self.agreements/'S1/codex-position.md')[1])

    def test_plan_identity_is_supplied_when_agents_omit_it(self):
        for agent in ('Codex', 'Claude'):
            path = self.fixture.d/(agent.lower()+'-position.md')
            meta, body = self._test_api.pa.document(path)
            self._test_api.doc(path, meta, '\n'.join(line for line in body.splitlines()
                                      if line.partition(':')[0] not in
                                      ('ISSUE_NUMBER', 'TASK_CODE', 'TASK_TITLE', 'OBJECTIVE'))+'\n')
            self.fixture.reseal(agent)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        packet = (self.agreements/'S1/packet.md').read_text()
        for key, value in dict(ISSUE_NUMBER='1527', TASK_CODE='S1', TASK_TITLE='Task',
                              OBJECTIVE=self.slice['objective']).items():
            self.assertEqual(self._test_api.ap.headers(packet)[key].strip(), value)

    def test_divergent_agent_branches_do_not_cause_disagreement(self):
        for agent, branch in (('Codex', 'codex/lr-259'), ('Claude', 'codex/owner-index-doc')):
            path = self.fixture.d/(agent.lower()+'-position.md')
            meta, body = self._test_api.pa.document(path)
            body = '\n'.join(line for line in body.splitlines()
                             if line.partition(':')[0] not in ('BASE_BRANCH', 'WORK_BRANCH'))+'\n'
            self._test_api.doc(path, meta, 'BASE_BRANCH: '+agent+'-base\nWORK_BRANCH: '+branch+'\n'+body)
            self.fixture.reseal(agent)
        review = self.p.review
        def compare(directory, agent, packet):
            result = review(directory, agent, packet)
            fields = self._test_api.pa.validate_position(self._test_api.pa.document(directory/(agent.lower()+'-position.md'))[1])
            final = self._test_api.ap.headers(packet.read_text())
            if any(key in fields and fields[key] != final[key].strip()
                   for key in ('BASE_BRANCH', 'WORK_BRANCH')):
                result['verdict'] = 'disagree'
            return result
        self.p.review = compare
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        self.assertIn('codex/lr-259', self._test_api.pa.document(self.agreements/'S1/codex-position.md')[1])
        final = self._test_api.ap.headers((self.agreements/'S1/packet.md').read_text())
        self.assertEqual(final['BASE_BRANCH'].strip(), 'main')
        self.assertEqual(final['WORK_BRANCH'].strip(), 'codex/s1')

    def test_live_review_excludes_pilot_fields_from_positions(self):
        spec = self._test_api.importlib.util.spec_from_file_location('review_cli', self._test_api.SUP/'agreement-producer.py')
        cli = self._test_api.importlib.util.module_from_spec(spec); spec.loader.exec_module(cli)
        directory = self.fixture.d
        meta, body = self._test_api.pa.document(directory/'codex-position.md')
        self._test_api.doc(directory/'codex-position.md', meta, 'WORK_BRANCH: codex/lr-259\n'+body)
        result = self._test_api.subprocess.CompletedProcess([], 0, self._test_api.json.dumps(dict(subtype='success', result='{}')))
        with self._test_api.patch.object(cli.subprocess, 'run', return_value=result) as run:
            cli.review_live(directory, 'Claude', directory/'packet.md', 'fixture')
        prompt = run.call_args.kwargs['input']
        payload = self._test_api.json.loads(prompt.split('\n', 1)[1])
        self.assertNotIn('WORK_BRANCH:', payload['documents']['codex-position.md'])
        self.assertIn('Ignore copies of these keys in positions and candidates', prompt)

    def test_final_packet_branches_are_supplied_when_agents_omit_them(self):
        for agent in ('Codex', 'Claude'):
            path = self.fixture.d/(agent.lower()+'-position.md')
            meta, body = self._test_api.pa.document(path)
            self._test_api.doc(path, meta, '\n'.join(line for line in body.splitlines()
                                      if line.partition(':')[0] not in ('BASE_BRANCH', 'WORK_BRANCH'))+'\n')
            self.fixture.reseal(agent)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        packet = (self.agreements/'S1/packet.md').read_text().splitlines()
        for key, value in (('BASE_BRANCH', 'main'), ('WORK_BRANCH', 'codex/s1')):
            self.assertEqual([line for line in packet if line.startswith(key+':')], [key+': '+value])

    def test_agent_task_code_title_and_issue_never_override_plan(self):
        for agent in ('Codex', 'Claude'):
            path = self.fixture.d/(agent.lower()+'-position.md')
            meta, body = self._test_api.pa.document(path)
            body = '\n'.join(line for line in body.splitlines() if line.partition(':')[0] not in
                             ('ISSUE_NUMBER', 'TASK_CODE', 'TASK_TITLE'))+'\n'
            body = ('ISSUE_NUMBER: invented issue\nTASK_CODE: invented-'+agent+
                    '\nTASK_TITLE: invented title '+agent+'\n'+body)
            self._test_api.doc(path, meta, body); self.fixture.reseal(agent)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        packet = (self.agreements/'S1/packet.md').read_text()
        for key, value in dict(TASK_CODE='S1', TASK_TITLE='Task', ISSUE_NUMBER='1527').items():
            self.assertEqual(self._test_api.ap.headers(packet)[key].strip(), value)

    def test_effective_plan_expected_files_are_pilot_supplied(self):
        self.slice['expected_files'] = ['docs/another.md']
        for agent in ('Codex', 'Claude'):
            path = self.fixture.d/(agent.lower()+'-position.md')
            meta, body = self._test_api.pa.document(path)
            self._test_api.doc(path, meta, body.replace('["docs/x.md"]', '["docs/another.md"]'))
            self.fixture.reseal(agent)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        self.assertEqual(self._test_api.ap.exact_files(self.dryruns[0]), {'docs/another.md'})
        self.assertEqual(len(self.launched), 2)

    def test_prose_after_header_does_not_become_unresolved_questions_or_files(self):
        for agent in ('Codex', 'Claude'):
            path = self.fixture.d/(agent.lower()+'-position.md')
            meta, body = self._test_api.pa.document(path)
            self._test_api.doc(path, meta, body+'\nReasoning can mention docs/other.md without changing the file set.\n')
            self.fixture.reseal(agent)
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        self.assertEqual(self._test_api.ap.exact_files(self.dryruns[0]), {'docs/x.md'})
