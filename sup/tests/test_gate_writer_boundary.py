"""F13: secondary gate writers cannot turn incomplete work into publication."""
import json
import unittest
from sup.tests import test_gate_commit_retention as harness


class GateWriterBoundary(unittest.TestCase):
    setUp = harness.GateCommitRetention.setUp
    git = harness.GateCommitRetention.git
    run_gate = harness.GateCommitRetention.run_gate
    events = harness.GateCommitRetention.events
    assert_stopped = harness.GateCommitRetention.assert_stopped

    def writer(self, verdict=None, rc=0, output=True):
        return '''codex_run(){
  echo MODEL >> "$W/events"
  echo partial-repair > source.txt
''' + ('echo result > "$3"\n' if output else '') + (
            "cat > .autopilot/round-verdict.json <<'VERDICT'\n" + verdict + '\nVERDICT\n'
            if verdict is not None else '') + f'  return {rc}\n' + '}\n'

    def assert_retained(self, result):
        self.assert_stopped(result, 1)
        self.assertEqual((self.repo/'source.txt').read_text(), 'partial-repair\n')
        self.assertEqual(self.git('rev-parse', 'HEAD').stdout.strip(), self.head)
        recovery = next(self.state.glob('gate-save-failure.*'))
        self.assertTrue((recovery/'complete').is_file())

    def test_failed_worker_with_valid_verdict_stops_before_commit_and_gate(self):
        verdict = json.dumps(dict(verdict='CHANGED', paths=['source.txt'], reason='done'))
        self.assert_retained(self.run_gate(setup=self.writer(verdict, rc=124)))

    def test_missing_output_stops_even_with_changed_verdict(self):
        verdict = json.dumps(dict(verdict='CHANGED', paths=['source.txt'], reason='done'))
        self.assert_retained(self.run_gate(setup=self.writer(verdict, output=False)))

    def test_missing_verdict_stops_before_commit_and_gate(self):
        self.assert_retained(self.run_gate(setup=self.writer()))

    def test_stale_verdict_is_archived_and_cannot_authorize_new_writer(self):
        old = json.dumps(dict(verdict='CHANGED', paths=['source.txt'], reason='previous round'))
        (self.repo/'.autopilot/round-verdict.json').write_text(old)
        self.assert_retained(self.run_gate(setup=self.writer()))
        self.assertEqual((self.work/'gate-prior-verdict.json').read_text(), old)

    def test_every_non_changed_verdict_stops_with_diagnostic(self):
        for value in ('SCOPE_UPDATE_REQUIRED', 'LIBRARY_ADMISSION_MISSING', 'MAIN_DEFECT',
                      'STALE', 'NEEDS_SUPERVISOR', 'AUTHORITY'):
            with self.subTest(value=value):
                # Each invocation uses the original committed fixture baseline.
                self.git('restore', 'source.txt')
                (self.work/'events').unlink(missing_ok=True)
                raw = json.dumps(dict(verdict=value, paths=['source.txt'], reason='blocked'))
                self.assert_retained(self.run_gate(setup=self.writer(raw)))

    def test_legacy_gate_definition_has_identical_refusal_boundary(self):
        self.assert_retained(self.run_gate(mode='legacy', setup=self.writer()))

    def test_malformed_or_metadata_only_verdict_never_publishes(self):
        for raw in ('{}', '{"verdict":"CHANGED","verdict":"CHANGED","paths":["source.txt"],"reason":"ok"}',
                    json.dumps(dict(verdict='CHANGED', paths=[], reason='done')),
                    json.dumps(dict(verdict='CHANGED', paths=['.autopilot/round-verdict.json'], reason='done'))):
            with self.subTest(raw=raw):
                self.git('restore', 'source.txt')
                (self.work/'events').unlink(missing_ok=True)
                self.assert_retained(self.run_gate(setup=self.writer(raw)))

    def test_completed_writer_gets_explicit_sandbox_and_reaches_gate(self):
        raw = json.dumps(dict(verdict='CHANGED', paths=['source.txt'], reason='complete repair'))
        setup = self.writer(raw).replace('echo MODEL', '[ "$4" = workspace-write ] || return 90\n  echo MODEL')
        result = self.run_gate(setup=setup)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('PUSH', self.events())
        self.assertEqual(self.git('show', 'HEAD:source.txt').stdout, 'partial-repair\n')


if __name__ == '__main__': unittest.main()
