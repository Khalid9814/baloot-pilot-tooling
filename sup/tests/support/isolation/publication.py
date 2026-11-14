"""PublicationFlowTests: publication methods; dependencies resolve through the public entry."""


class PublicationMethods:
    def test_enforce_json_command_output_stays_out_of_caller_log(self):
        rc, answer, _, receipt = self.invoke([0])
        self.assertEqual(rc, 0)
        self.assertEqual(answer, 'verified fixture answer')
        self.assertTrue(receipt['launcher_complete'])
        self.assertEqual(self.caller_stdout, b'')
        self.assertIn(b'CLI diagnostic fixture', self.caller_stderr)
        self.assertNotIn(b'private command output fixture', self.caller_stderr)

    def test_full_success_publishes_only_verified_answer(self):
        rc,answer,escalations,receipt=self.invoke([0,2,1])
        self.assertEqual(rc,0);self.assertEqual(answer,'verified fixture answer')
        self.assertEqual(escalations,0);self.assertTrue(receipt['launcher_complete'])

    def test_cli_zero_all_commands_failed_withholds_answer_without_isolation_alert(self):
        rc,answer,escalations,receipt=self.invoke([1]*6)
        self.assertEqual(rc,1);self.assertIsNone(answer);self.assertEqual(escalations,0)
        self.assertTrue(receipt['launcher_complete'])

    def test_nonzero_cli_is_task_failure_not_isolation_alert(self):
        rc,answer,escalations,receipt=self.invoke([0],7)
        self.assertEqual(rc,7);self.assertIsNone(answer);self.assertEqual(escalations,0)
        self.assertTrue(receipt['launcher_complete']);self.assertEqual(receipt['exit_code'],7)

    def test_malformed_exit_evidence_withholds_answer_and_escalates(self):
        rc,answer,escalations,receipt=self.invoke([0],malformed=True)
        self.assertEqual(rc,125);self.assertIsNone(answer);self.assertEqual(escalations,1)
