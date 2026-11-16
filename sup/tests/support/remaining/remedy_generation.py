"""RemedyTests: remedy generation methods; dependencies resolve through the public entry."""


class RemedyGenerationMethods:
    def test_first_eligible_in_plan_order_only_one_action(self):
        self.request('WRITE'); packet = self.request('DRY_RUN', 2); self.request('DRY_RUN', 3)
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        command, env, fd, root, sid, timeout = self.child.call_args.args
        self.assertEqual(command, ['bash', str(self.a.root/'sup/packet-dryrun.sh'), str(packet)])
        self.assertEqual(sid, 'X2'); self.assertEqual(env['BALOOT_STATE'], str(self.a.state))
        self.assertIn('X1: WRITE SKIP packet exists', self.logs())
        self.assertIn('X2: DRY_RUN RESULT rc=0', self.logs())

    def test_unsupported_requests_do_not_run_commands_or_modify_packets(self):
        originals = [self.request(kind, n) for kind, n in [('PLAN_FIX', 1), ('MATERIALIZE', 2), ('REMEASURE', 3)]]
        before = [p.read_bytes() for p in originals]
        self.assertEqual(self.run_tick(), 0); self.child.assert_not_called()
        self.assertEqual(before, [p.read_bytes() for p in originals])
        for kind in ('PLAN_FIX', 'MATERIALIZE', 'REMEASURE'):
            self.assertIn(kind+' WAITING_SUPERVISOR', self.logs())
        waits=list((self.a.state/'plan-remedy-waits').glob('*.json'))
        self.assertEqual(len(waits),3)
        for path in waits:
            row=self._test_api.json.loads(path.read_text())
            self.assertEqual(row['owner'],'supervisor')
            self.assertTrue(row['completion_criteria'])

    def test_write_generates_inputs_then_debate_creates_packet_once(self):
        packet = self.request('WRITE', missing=True)
        self.request('DRY_RUN', 2)
        # The producer creates its destination directory; remedy needs no stub.
        (self.a.state/'plan-packets'/'X2.md').unlink()
        packet.parent.rmdir()
        agreed = b'packet bytes from the agreement producer\n'
        def execute(command, env, fd, root, sid, timeout, **kwargs):
            self.assertEqual(sid, 'X1')
            self.assertEqual(command[command.index('--base')+1], self.base)
            self.assertFalse(self._test_api.os.path.lexists(packet))
            with self._test_api.R.reservation(self.a.state, 'other') as other:
                self.assertIsNone(other)
            if command[1] == str(self.a.root/'sup/agreement_inputs.py'):
                self.assertEqual(timeout, 300)
                self.evidence()
            else:
                self.assertEqual(command[:5], [self._test_api.sys.executable, str(self.a.root/'sup/agreement-producer.py'),
                                              '--slice-id', 'X1', '--retry'])
                self.assertEqual(timeout, 21600)
                for flag in ('plan', 'state', 'repo', 'completions', 'agreements', 'evidence_dir', 'ledger', 'chain'):
                    self.assertEqual(command[command.index('--'+flag.replace('_', '-'))+1], str(getattr(self.a, flag)))
                packet.parent.mkdir()
                packet.write_bytes(agreed)
            return 0
        self.child.side_effect = execute
        self.assertEqual(self.run_tick(), 0)
        self.assertEqual(self.child.call_count, 2)
        self.assertEqual(self.child.call_args_list[0].args[2], self.child.call_args_list[1].args[2])
        self.load.assert_called_once_with(self.a.state, 'AGREEMENT', 'X1')
        self.assertEqual(packet.read_bytes(), agreed)
        records = [self._test_api.json.loads(p.read_text()) for p in (self.a.state/'plan-remedy-attempts').glob('*.json')]
        self.assertEqual(len(records), 2)
        self.assertTrue(all(r['request'] == 'AGREEMENT' and r['status'] == 'succeeded' for r in records))
        self.report['packet_requests'] = self.report['packet_requests'][:1]
        self.assertEqual(self.run_tick(), 0)
        self.assertEqual(self.child.call_count, 2)
        self.assertEqual(packet.read_bytes(), agreed)

    def test_write_reuses_existing_inputs_without_overwrite(self):
        self.request('WRITE', missing=True)
        self.evidence()
        evidence_path = self.a.evidence_dir/'X1.json'
        before = evidence_path.read_bytes()
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        self.assertEqual(self.child.call_args.args[0][1], str(self.a.root/'sup/agreement-producer.py'))
        self.assertEqual(evidence_path.read_bytes(), before)

    def test_write_never_rewrites_existing_packet(self):
        packet = self.request('WRITE')
        before = packet.read_bytes()
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_not_called()
        self.assertEqual(packet.read_bytes(), before)
        self.assertFalse((self.a.evidence_dir/'X1.json').exists())
        self.assertEqual(list((self.a.state/'plan-remedy-attempts').iterdir()), [])

    def test_write_preserves_packet_that_appears_during_input_generation(self):
        packet = self.request('WRITE', missing=True)
        def execute(*args, **kwargs):
            self.evidence()
            packet.write_bytes(b'concurrently installed agreement\n')
            return 0
        self.child.side_effect = execute
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        self.assertEqual(packet.read_bytes(), b'concurrently installed agreement\n')
        self.assertIn('WRITE SKIP packet appeared before debate', self.logs())
        records = [self._test_api.json.loads(p.read_text()) for p in (self.a.state/'plan-remedy-attempts').glob('*.json')]
        self.assertTrue(all(r['status'] == 'succeeded' and r['rc'] == 0 for r in records))

    def test_write_generator_failure_stops_before_debate_and_next_request(self):
        self.request('WRITE', missing=True); self.request('DRY_RUN', 2)
        for outcome, rc in ((7, 7), (self._test_api.subprocess.TimeoutExpired('generator', 1), 1), (0, 1)):
            with self.subTest(outcome=outcome):
                self.child.reset_mock()
                self.child.side_effect = outcome if isinstance(outcome, Exception) else None
                self.child.return_value = outcome
                self.assertEqual(self.run_tick(), rc)
                self.child.assert_called_once()
                self.assertEqual(self.child.call_args.args[0][1], str(self.a.root/'sup/agreement_inputs.py'))
                self.assertEqual(list((self.a.state/'plan-remedy-attempts').iterdir()), [])

    def test_write_uses_agreement_yellow_starvation_gate_and_deferral_key(self):
        self.request('WRITE', missing=True); self.evidence()
        self.load.side_effect = self._test_api.ORIGINAL_LOAD_ALLOWED
        with self._test_api.patch.object(self._test_api.governor_snapshot, 'decision', return_value=dict(level='yellow')):
            with self._test_api.patch.object(self._test_api.R.time, 'time', return_value=100):
                self.assertEqual(self.run_tick(), 0)
            self.child.assert_not_called()
            deferred = self._test_api.json.loads((self.a.state/'plan-remedy-deferred.json').read_text())
            self.assertEqual(deferred, {'X1:AGREEMENT': 100})
            with self._test_api.patch.object(self._test_api.R.time, 'time', return_value=100+self._test_api.R.STARVATION_SECONDS):
                self.assertEqual(self.run_tick(), 0)
            self.child.assert_called_once()
            self.assertEqual(self.child.call_args.args[0][1], str(self.a.root/'sup/agreement-producer.py'))
            self.assertEqual(self._test_api.json.loads((self.a.state/'plan-remedy-deferred.json').read_text()), {})

    def test_write_missing_path_keeps_path_and_plan_state_guards(self):
        packet = self.request('WRITE', missing=True)
        self.report['packet_requests'][0]['packet'] = str(self.a.ledger)
        with self.assertRaisesRegex(ValueError, 'differs'):
            self.run_tick()
        self.report['packet_requests'][0]['packet'] = str(packet)
        packet.symlink_to(packet.parent/'missing-target')
        with self.assertRaisesRegex(ValueError, 'non-symlink'):
            self.run_tick()
        packet.unlink()
        self.slices[0]['packet_state'] = 'EXISTING'
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_not_called()
        self.assertFalse(packet.exists())

    def test_failed_input_never_retried_but_packet_change_is_new_input(self):
        packet = self.request('DRY_RUN')
        self.child.return_value = 2
        self.assertEqual(self.run_tick(), 2)
        self.assertEqual(self.run_tick(), 0); self.child.assert_called_once()
        packet.write_bytes(packet.read_bytes()+b'new agent content\n')
        self.assertEqual(self.run_tick(), 2); self.assertEqual(self.child.call_count, 2)
        records = [self._test_api.json.loads(p.read_text()) for p in (self.a.state/'plan-remedy-attempts').iterdir()]
        self.assertTrue(all(row['status'] == 'semantic-refusal' and row['rc'] == 2 for row in records))

    def test_exception_records_failure_and_does_not_continue_to_second_remedy(self):
        self.request('DRY_RUN'); self.request('DRY_RUN', 2)
        self.child.side_effect = self._test_api.subprocess.TimeoutExpired('stub', 1)
        self.assertEqual(self.run_tick(), 1)
        self.child.assert_called_once()  # failure cannot fall through within a tick
        self.assertEqual(self.run_tick(), 1)
        self.assertEqual(self.run_tick(), 0)  # both failed inputs are now fenced
        self.assertEqual(self.child.call_count, 2)  # next eligible slice on next tick
        self.assertIn('X1: DRY_RUN RESULT rc=1', self.logs())

    def test_hash_is_reserved_before_command_to_cover_crash(self):
        self.request('DRY_RUN')
        def execute(*args, **kwargs):
            records = list((self.a.state/'plan-remedy-attempts').iterdir())
            self.assertEqual(len(records), 2)
            self.assertTrue(all(self._test_api.json.loads(p.read_text())['status'] == 'running' for p in records))
            return 0
        self.child.side_effect = execute
        self.assertEqual(self.run_tick(), 0)
