"""Producer diagnostic reads stay bounded and reject unsafe file types."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import agreement_producer
from agreement_producer_parts import reporting

CAP = reporting.MUTATION_CAP


def cli(state, config):
    env = dict(os.environ)
    env.pop('PYTHONPATH', None)
    return subprocess.run([sys.executable, str(SUP/'agreement-producer.py'), '--slice-id', 'S1',
                           '--state', str(state), '--config', str(config)],
                          capture_output=True, text=True, timeout=30, env=env)


class DiagnosticBounds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root/'state'
        self.state.mkdir()
        self.errors = self.state/'agreement-producer-errors'
        self.errors.mkdir()
        self.path = self.errors/(hashlib.sha256(b'S1').hexdigest()+'.json')

    def write(self, path, value):
        agreement_producer.atomic_json(path, value)

    def reference(self, raw, reason='cause'):
        self.path.write_bytes(raw)
        return dict(path='agreement-producer-errors/'+self.path.name,
                    sha256=hashlib.sha256(raw).hexdigest(),
                    reason_sha256=hashlib.sha256(reporting.stable_reason(reason).encode()).hexdigest())

    def cli_failure(self, reason):
        config = self.root/'config.json'
        key = 'unsupported_'+reason
        config.write_text(json.dumps({key: 'bad'}))
        return config, key

    def test_mutation_cap_rejects_at_each_read_site(self):
        with self.subTest(site='retain-prior-cli'):
            config, key = self.cli_failure('prior')
            reason = 'unsupported config key: '+key
            prior = dict(slice_id='S1', reason=reason, filler='x'*CAP)
            self.path.write_text(json.dumps(prior))
            self.assertGreater(self.path.stat().st_size, CAP)
            result = cli(self.state, config)
            self.assertEqual(result.returncode, 1, result.stderr[:500])
            raw = self.path.read_bytes()
            self.assertLessEqual(len(raw), CAP)
            self.assertEqual(json.loads(raw)['reason'], reason)
        with self.subTest(site='verify-direct'):
            raw = json.dumps(dict(slice_id='S1', reason='cause', filler='x'*CAP)).encode()
            self.assertGreater(len(raw), CAP)
            reference = self.reference(raw)
            with self.assertRaisesRegex(ValueError, '^diagnostic reference is not a bounded regular file$'):
                reporting.verify_diagnostic_reference(self.state, 'S1', reference)
        with self.subTest(site='post-write-direct'):
            def oversized(path, row):
                path.write_text(json.dumps(dict(slice_id='S1', reason='new', filler='x'*CAP)))
            with self.assertRaisesRegex(ValueError, '^retained diagnostic is not a bounded regular file$'):
                reporting.retain_diagnostic(self.state, 'S1', 'new', oversized)

    def test_final_symlink_prior_is_replaced_without_following_target(self):
        config, key = self.cli_failure('symlink')
        reason = 'unsupported config key: '+key
        target = self.root/'target.json'
        target.write_bytes(json.dumps(dict(slice_id='S1', reason=reason)).encode())
        self.path.symlink_to(target)
        result = cli(self.state, config)
        self.assertEqual(result.returncode, 1, result.stderr[:500])
        self.assertFalse(self.path.is_symlink())
        self.assertEqual(target.read_bytes(), json.dumps(dict(slice_id='S1', reason=reason)).encode())
        saved = json.loads(self.path.read_bytes())
        self.assertEqual(saved['reason'], reason)
        ref = json.loads((self.state/'agreement-producer-alert.json').read_bytes())['failures']['S1']['diagnostic_ref']
        self.assertEqual(ref['sha256'], hashlib.sha256(self.path.read_bytes()).hexdigest())

    def test_ancestor_symlink_is_permitted(self):
        parent = self.root/'parent'; parent.mkdir()
        state = parent/'state'; state.mkdir()
        errors = state/'agreement-producer-errors'; errors.mkdir()
        path = errors/self.path.name
        self.write(path, dict(slice_id='S1', reason='cause'))
        state_alias = self.root/'parent-link'/'state'
        (self.root/'parent-link').symlink_to(parent, target_is_directory=True)
        ref = dict(path='agreement-producer-errors/'+self.path.name,
                   sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                   reason_sha256=hashlib.sha256(b'cause').hexdigest())
        self.assertEqual(reporting.verify_diagnostic_reference(state_alias, 'S1', ref), ref)

    def test_publish_supplied_over_limit_reference_refuses(self):
        reference = self.reference(b'x'*(CAP+1))
        with self.assertRaisesRegex(ValueError, '^diagnostic reference is not a bounded regular file$'):
            reporting.publish_results(self.state, [dict(slice_id='S1', status='failed', reason='cause',
                                                          diagnostic_ref=reference)], agreement_producer.atomic_json)
        self.assertFalse((self.state/'agreement-producer-alert.json').exists())

    def test_postwrite_symlink_is_refused(self):
        target = self.root/'target'; target.write_text('safe')
        def symlink_writer(path, row):
            path.unlink(missing_ok=True)
            path.symlink_to(target)
        with self.assertRaisesRegex(ValueError, '^retained diagnostic is not a bounded regular file$'):
            reporting.retain_diagnostic(self.state, 'S1', 'cause', symlink_writer)

    def test_oversized_config_is_refused_with_bounded_diagnostic_and_health(self):
        config = self.root/'config.json'
        config.write_text(json.dumps({'unsupported_'+('k'*1_200_000): 'bad'}))
        result = cli(self.state, config)
        self.assertEqual(result.returncode, 1, result.stderr[:500])
        raw = self.path.read_bytes(); saved = json.loads(raw)
        self.assertLessEqual(len(raw), CAP)
        reason = 'producer config exceeds 65536 bytes'
        self.assertEqual(saved['reason'], reason)
        self.assertTrue(result.stderr.startswith('AGREEMENT WARN: '+reason),
                        result.stderr[:200])
        health = json.loads((self.state/'agreement-producer-alert.json').read_bytes())
        failure = health['failures']['S1']
        self.assertEqual(failure['status'], 'failed')
        self.assertEqual(failure['reason'], reason)
        ref = failure['diagnostic_ref']
        self.assertEqual(ref['sha256'], hashlib.sha256(raw).hexdigest())
        self.assertEqual(ref['reason_sha256'], hashlib.sha256(reporting.stable_reason(saved['reason']).encode()).hexdigest())

    def test_long_unsupported_key_is_retained_untruncated_and_health_is_published(self):
        config = self.root/'config.json'
        key = 'unsupported_'+('k'*65_000)
        config.write_text(json.dumps({key: 'bad'}))
        self.assertLess(config.stat().st_size, 65536)
        result = cli(self.state, config)
        self.assertEqual(result.returncode, 1, result.stderr[:500])
        reason = 'unsupported config key: '+key
        self.assertTrue(result.stderr.startswith('AGREEMENT WARN: unsupported config key: unsupported_'),
                        result.stderr[:200])
        raw = self.path.read_bytes(); saved = json.loads(raw)
        self.assertLessEqual(len(raw), CAP)
        self.assertEqual(saved['reason'], reason)
        health = json.loads((self.state/'agreement-producer-alert.json').read_bytes())
        failure = health['failures']['S1']
        self.assertEqual(failure['status'], 'failed')
        self.assertEqual(failure['reason'], reason[:500])
        self.assertEqual(failure['diagnostic_ref']['sha256'], hashlib.sha256(raw).hexdigest())

    def test_retain_diagnostic_truncates_over_cap_reason(self):
        reason = 'cause'+('x'*(CAP+100))
        reference = reporting.retain_diagnostic(self.state, 'S1', reason, agreement_producer.atomic_json)
        raw = (self.state/reference['path']).read_bytes()
        self.assertLessEqual(len(raw), CAP)
        saved = json.loads(raw)
        self.assertTrue(saved['reason'].endswith(' [truncated]'))
        self.assertTrue(reason.startswith(saved['reason'][:-len(' [truncated]')]))

    def test_deeply_nested_prior_is_replaced_without_traceback(self):
        config, key = self.cli_failure('recursion')
        self.path.write_text('['*20000)
        result = cli(self.state, config)
        self.assertEqual(result.returncode, 1, result.stderr[:500])
        self.assertNotIn('Traceback', result.stderr)
        self.assertEqual(json.loads(self.path.read_bytes())['reason'], 'unsupported config key: '+key)

    def test_fifo_verify_refuses_promptly_in_child(self):
        if not hasattr(os, 'mkfifo'):
            self.skipTest('FIFO unavailable')
        os.mkfifo(self.path)
        code = ("import sys\nsys.path.insert(0,sys.argv[1])\n"
                "from agreement_producer_parts import reporting\nfrom pathlib import Path\n"
                "state=Path(sys.argv[2])\nref={'path':'agreement-producer-errors/'+sys.argv[3],"
                "'sha256':'0'*64,'reason_sha256':'0'*64}\ntry:\n"
                " reporting.verify_diagnostic_reference(state,'S1',ref)\n"
                "except ValueError as e:\n print(e)\n")
        result = subprocess.run([sys.executable, '-c', code, str(SUP), str(self.state), self.path.name],
                                capture_output=True, text=True, timeout=3)
        self.assertEqual(result.stdout.strip(), 'diagnostic reference is not a bounded regular file')


if __name__ == '__main__':
    unittest.main()
