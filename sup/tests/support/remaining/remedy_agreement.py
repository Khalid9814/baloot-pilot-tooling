"""RemedyTests: remedy agreement methods; dependencies resolve through the public entry."""


class RemedyAgreementMethods:
    def test_rewrite_preserves_agent_sections_and_uses_shared_derivations(self):
        authored = (b'APPROACH: chosen by agents\n  exact indentation\n\nRISKS: kept\n'
                    b'PR_BODY: retain: punctuation\nMEASURED_BASE: '+self.base.encode()+b'\n\nfree prose\n')
        packet = self.request('REWRITE', raw=b'TASK_CODE: wrong\nBASE_BRANCH: old\n'+authored)
        with self._test_api.patch.object(self._test_api.R, 'pilot_branches', return_value=dict(BASE_BRANCH='shared', WORK_BRANCH='shared/work')) as branches:
            self.assertEqual(self.run_tick(), 0)
        branches.assert_called_once_with('X1')
        result = packet.read_bytes()
        self.assertTrue(result.endswith(authored))
        for line in ('ISSUE_NUMBER: 1527', 'TASK_CODE: X1', 'TASK_TITLE: Title 1',
                     'OBJECTIVE: Approved objective 1', 'BASE_BRANCH: shared',
                     'WORK_BRANCH: shared/work', 'EXPECTED_FILES: ["src/f.py"]'):
            self.assertIn((line+'\n').encode(), result)
        self.child.assert_called_once()
        self.assertEqual(self.child.call_args.args[0][-1], str(packet))

    def test_amend_preserves_original_and_runs_debate_once_per_failed_input(self):
        self.slices[0]['packet_state']='EXISTING_NEEDS_AMEND'
        authored = b'APPROACH: keep\nRISKS: keep too\n'
        packet = self.request('AMEND', raw=b'TASK_CODE: wrong\nTASK_CODE: duplicate\n'+authored)
        before=packet.read_bytes();self.evidence()
        self.child.return_value = 1
        self.assertEqual(self.run_tick(), 1)
        self.assertEqual(packet.read_bytes(),before)
        self.assertIn('agreement-producer.py',self.child.call_args.args[0][1])
        self.assertEqual(self.run_tick(), 0); self.child.assert_called_once()

    def test_ambiguous_multiline_admin_and_agent_only_repairs_are_left_to_supervisor(self):
        packet = self.request('REWRITE', raw=b'OBJECTIVE: old\nagent prose\nAPPROACH: kept\n')
        before = packet.read_bytes()
        self.assertEqual(self.run_tick(), 0); self.child.assert_not_called()
        self.assertEqual(packet.read_bytes(), before)
        self.assertIn('ambiguous multiline', self.logs())
        packet.write_bytes(self._test_api.R.administrative_packet(b'APPROACH: kept\n', self.slices[0], self.scope))
        self.assertEqual(self.run_tick(), 0); self.child.assert_not_called()
        self.assertIn('no pilot-derived field changes', self.logs())

    def test_bad_effective_scope_does_not_modify_packet(self):
        self.slices[0]['packet_state']='EXISTING_NEEDS_AMEND'
        packet = self.request('AMEND'); before = packet.read_bytes()
        self.scope['error'] = 'owner scope invalid'
        self.run_tick(); self.child.assert_not_called()
        self.assertEqual(packet.read_bytes(), before)

    def test_agreement_generates_missing_inputs_then_runs_same_slice_before_next_request(self):
        self.request('AGREEMENT'); self.request('DRY_RUN', 2)
        generated = []
        def execute(command, env, fd, root, sid, timeout, **kwargs):
            self.assertEqual(sid, 'X1')
            self.assertEqual(env['BALOOT_STATE'], str(self.a.state))
            self.assertEqual(env['PILOT_REPO'], str(self.a.repo))
            with self._test_api.R.reservation(self.a.state, 'other') as other:
                self.assertIsNone(other)  # both stages retain the same lock
            self.assertEqual(command[command.index('--base')+1], self.base)
            if len(generated) == 0:
                self.assertEqual(command[:4], [self._test_api.sys.executable, str(self.a.root/'sup/agreement_inputs.py'), '--slice-id', 'X1'])
                for flag, value in (('--tasks', self.a.plan.parent), ('--repo', self.a.repo),
                                    ('--state', self.a.state), ('--output-dir', self.a.evidence_dir)):
                    self.assertEqual(command[command.index(flag)+1], str(value))
                generated.append(self.evidence())
            else:
                self.assertEqual(command[1], str(self.a.root/'sup/agreement-producer.py'))
                records = list((self.a.state/'plan-remedy-attempts').glob('*.json'))
                self.assertEqual(len(records), 2)  # semantic fence + tooling-bound receipt
                self.assertEqual(self._test_api.json.loads(records[0].read_text())['status'], 'running')
            return 0
        self.child.side_effect = execute
        self.assertEqual(self.run_tick(), 0)
        self.assertEqual(self.child.call_count, 2)
        self.assertEqual(self.child.call_args_list[0].args[2], self.child.call_args_list[1].args[2])
        self.assertIn('AGREEMENT INPUTS EXEC', self.logs())
        self.assertIn('AGREEMENT INPUTS RESULT rc=0', self.logs())
        self.assertIn('X1: AGREEMENT RESULT rc=0', self.logs())

    def test_existing_inputs_are_consumed_without_generator_or_overwrite(self):
        self.request('AGREEMENT'); self.evidence()
        path = self.a.evidence_dir/'X1.json'; before = path.read_bytes()
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        self.assertEqual(self.child.call_args.args[0][1], str(self.a.root/'sup/agreement-producer.py'))
        self.assertEqual(path.read_bytes(), before)

    def test_generation_failure_or_missing_output_never_starts_debate_or_next_request(self):
        self.request('AGREEMENT'); self.request('DRY_RUN', 2)
        for outcome, rc in ((7, 7), (self._test_api.subprocess.TimeoutExpired('generator', 1), 1), (0, 1)):
            with self.subTest(outcome=outcome):
                self.child.reset_mock()
                self.child.side_effect = outcome if isinstance(outcome, Exception) else None
                self.child.return_value = outcome
                self.assertEqual(self.run_tick(), rc)
                self.child.assert_called_once()
                self.assertEqual(self.child.call_args.args[0][1], str(self.a.root/'sup/agreement_inputs.py'))
                self.assertEqual(list((self.a.state/'plan-remedy-attempts').iterdir()), [])
                self.assertIn('AGREEMENT INPUTS RESULT rc='+str(rc), self.logs())
        self.assertIn('generator did not create agreement inputs', self.logs())

    def test_absent_input_generation_uses_existing_host_load_and_lock_gates(self):
        self.request('AGREEMENT')
        with self._test_api.patch.object(self._test_api.R, 'load_allowed', return_value=False):
            self.assertEqual(self.run_tick(), 0)
        with self._test_api.patch.dict(self._test_api.os.environ, {'BALOOT_HOST': 'sknana'}):
            self.assertEqual(self.run_tick(), 0)
        for lock_name in ('.claimlock.mutex', 'plan-remedy.lock'):
            with (self.a.state/lock_name).open('a') as lock:
                self._test_api.fcntl.flock(lock, self._test_api.fcntl.LOCK_EX | self._test_api.fcntl.LOCK_NB)
                self.assertEqual(self.run_tick(), 0)
        self.child.assert_not_called()
        self.assertFalse((self.a.evidence_dir/'X1.json').exists())

    def test_generated_questions_are_sent_verbatim_instead_of_debate(self):
        self.request('AGREEMENT'); self.request('DRY_RUN', 2)
        question = 'X1: هل نعتمد "المصدر"؟  $(touch /tmp/never) `literal`  '
        def execute(command, env, fd, root, sid, timeout, **kwargs):
            if command[1] == str(self.a.root/'sup/agreement_inputs.py'):
                evidence = self.evidence(); evidence['open_questions'] = [question]
                (self.a.evidence_dir/'X1.json').write_text(self._test_api.json.dumps(evidence))
            else:
                self.assertEqual(command[:2], ['bash', str(self.a.root/'sup/owner-ask.sh')])
                self.assertEqual(command[3], question)
                self.assertIn('X1', command[2])
                self.assertTrue(command[2].endswith(self._test_api.R.hashlib.sha256(question.encode()).hexdigest()))
                with self._test_api.R.reservation(self.a.state, 'other') as other:
                    self.assertIsNone(other)
            return 0
        self.child.side_effect = execute
        self.assertEqual(self.run_tick(), 0)
        self.assertEqual(self.child.call_count, 2)
        self.assertIn(question, self.logs().replace('\\"', '"'))
        self.assertIn('AGREEMENT OWNER-ASK RESULT rc=0', self.logs())
        self.child.side_effect = None
        self.assertEqual(self.run_tick(), 0)  # unchanged X1 is fenced; X2 runs next
        self.assertEqual(self.child.call_count, 3)
        self.assertEqual(self.child.call_args.args[4], 'X2')

    def test_existing_questions_override_unchanged_escalation_and_all_are_sent(self):
        self.request('AGREEMENT')
        evidence = self.evidence(); evidence['open_questions'] = ['X1: exact first?', 'X1: exact second?']
        (self.a.evidence_dir/'X1.json').write_text(self._test_api.json.dumps(evidence))
        signature = self._test_api.R.digest(dict(slice=self.slices[0], evidence=evidence, base=self.base, plan_scope=self.scope))
        self.previous('escalated', signature)
        self.assertEqual(self.run_tick(), 0)
        self.assertEqual([call.args[0][3] for call in self.child.call_args_list], evidence['open_questions'])
        for call in self.child.call_args_list:
            self.assertEqual(call.args[0][:2], ['bash', str(self.a.root/'sup/owner-ask.sh')])
        self.assertEqual(self.run_tick(), 0)
        self.assertEqual(self.child.call_count, 2)

    def test_failed_or_uncertain_owner_send_is_logged_fenced_and_never_debated(self):
        self.request('AGREEMENT'); self.request('DRY_RUN', 2)
        evidence = self.evidence(); evidence['open_questions'] = ['X1: first?', 'X1: second?']
        (self.a.evidence_dir/'X1.json').write_text(self._test_api.json.dumps(evidence))
        self.child.side_effect = [0, self._test_api.subprocess.TimeoutExpired('owner-ask', 1)]
        self.assertEqual(self.run_tick(), 1)
        self.assertEqual(self.child.call_count, 2)
        records = list((self.a.state/'plan-remedy-attempts').glob('*.json'))
        self.assertEqual(len(records), 2)  # semantic fence + tooling-bound receipt
        record = self._test_api.json.loads(records[0].read_text())
        self.assertEqual((record['status'], record['rc']), ('failed', 1))
        self.assertIn('AGREEMENT ERROR', self.logs())
        self.child.side_effect = None
        self.assertEqual(self.run_tick(), 0)
        self.assertEqual(self.child.call_count, 3)
        self.assertEqual(self.child.call_args.args[4], 'X2')

    def test_malformed_questions_cannot_fall_through_to_debate(self):
        self.request('AGREEMENT')
        for questions in ('a question', [None], [dict(text='question')]):
            with self.subTest(questions=questions):
                evidence = self.evidence(); evidence['open_questions'] = questions
                (self.a.evidence_dir/'X1.json').write_text(self._test_api.json.dumps(evidence))
                with self.assertRaisesRegex(ValueError, 'open_questions must be a list of strings'):
                    self.run_tick()
                self.child.assert_not_called()

    def test_nonzero_owner_send_preserves_rc_and_stops_remaining_questions(self):
        self.request('AGREEMENT')
        evidence = self.evidence(); evidence['open_questions'] = ['X1: first?', 'X1: second?']
        (self.a.evidence_dir/'X1.json').write_text(self._test_api.json.dumps(evidence))
        self.child.return_value = 9
        self.assertEqual(self.run_tick(), 9)
        self.child.assert_called_once()
        self.assertEqual(self.child.call_args.args[0][3], 'X1: first?')
        self.assertIn('AGREEMENT OWNER-ASK RESULT rc=9', self.logs())
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()

    def test_generation_and_dispatch_with_real_children_in_temporary_root(self):
        self.request('AGREEMENT')
        scripts = self.a.root/'sup'
        (scripts/'agreement_inputs.py').write_text(
            'import argparse, json, os\nfrom pathlib import Path\n'
            'p = argparse.ArgumentParser()\n'
            'p.add_argument("--refresh", action="store_true")\n'
            'for flag in ("slice-id", "base", "repo", "tasks", "state", "output-dir", "plan", "ledger", "chain", "completions"):\n'
            '    p.add_argument("--"+flag, required=True)\n'
            'p.add_argument("--comment-command-json")\n'
            'a = p.parse_args()\n'
            'sources = {key: getattr(a, key) for key in ("plan", "ledger", "chain", "completions", "comment_command_json")}\n'
            '(Path(a.state)/"generator-sources.json").write_text(json.dumps(sources))\n'
            'data = {"owner_instructions": [], "open_questions": json.loads(os.environ["REMEDY_TEST_QUESTIONS"])}\n'
            '(Path(a.output_dir)/(a.slice_id+".json")).write_text(json.dumps(data))\n'
            'print("generated for base="+a.base)\n')
        (scripts/'agreement-producer.py').write_text(
            'import os\nfrom pathlib import Path\n'
            '(Path(os.environ["BALOOT_STATE"])/"producer-ran").write_text("yes")\n'
            'print("isolated debate stub")\n')
        (scripts/'owner-ask.sh').write_text(
            'printf \'%s\' "$2" > "$BALOOT_STATE/owner-question"\n'
            'echo "isolated owner channel stub"\n')
        self.child.side_effect = self.real_child
        for questions in ([], ['X1: exact "question" بالعربية؟  $literal  ']):
            with self.subTest(questions=questions), self._test_api.patch.dict(self._test_api.os.environ, {'REMEDY_TEST_QUESTIONS': self._test_api.json.dumps(questions)}):
                (self.a.evidence_dir/'X1.json').unlink(missing_ok=True)
                (self.a.state/'producer-ran').unlink(missing_ok=True)
                log_path=self.a.root/'baloot-log.txt'
                previous_log=log_path.read_text() if log_path.is_file() else ''
                self.assertEqual(self.run_tick(), 0)
                import hashlib,re
                current_log=self.logs()[len(previous_log):]
                matches=list(re.finditer(r'child diagnostic result: (\d+) bytes/\d+ lines; sha256=([0-9a-f]{64}); details=(plan-remedy-child-output/[0-9a-f]{64}\.log)',current_log))
                self.assertEqual(len(matches),2,current_log)
                child_text=[]
                for match in matches:
                    path=self.a.state/match.group(3);raw=path.read_bytes()
                    self.assertEqual(len(raw),int(match.group(1)))
                    self.assertEqual(hashlib.sha256(raw).hexdigest(),match.group(2))
                    self.assertEqual(path.stem,match.group(2))
                    child_text.append(raw.decode('utf-8','replace'))
                routed=self._test_api.json.loads((self.a.state/'generator-sources.json').read_text())
                for key in ('plan','ledger','chain','completions'):
                    self.assertEqual(routed[key],str(getattr(self.a,key)))
                self.assertEqual(routed['comment_command_json'],getattr(self.a,'comment_command_json',None))
                self.assertEqual((self.a.state/'producer-ran').exists(), not bool(questions))
                if questions:
                    self.assertEqual((self.a.state/'owner-question').read_text(), questions[0])
                    self.assertTrue(any('isolated owner channel stub' in text for text in child_text))
                else:
                    self.assertTrue(any('isolated debate stub' in text for text in child_text))
                self.assertTrue(any('generated for base='+self.base in text for text in child_text))
