"""Bounds and atomic validation for producer configuration input."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from sup.tests.test_plan_enforcement import sl


class ProducerConfigBounds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = self.root / 'config.json'
        self.state = self.root / 'state'
        (self.root/'plan.json').write_text(json.dumps({'generated':'2026-11-21','slices':[sl('S1',1)]}))
        self.calls = self.root / 'calls'
        self.recorder = self.root / 'recorder.py'
        self.recorder.write_text(
            "import json,sys\n"
            "open(sys.argv[1],'a').write('called\\n')\n"
            "print(json.dumps({'result':'NONE','ready':[],'packet_requests':[]}))\n"
        )

    def invoke(self, config=None, extra=(), timeout=10, adapter=True):
        env = dict(os.environ, BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0')
        command = [sys.executable, str(SUP/'agreement-producer.py'), '--next', '1',
                   '--state', str(self.state), '--plan', str(self.root/'plan.json'),
                   '--repo', str(self.root/'repo'), '--config', str(config or self.config)]
        if adapter:
            command += ['--plan-next-command-json', json.dumps([sys.executable, str(self.recorder), str(self.calls)])]
        command.extend(extra)
        return subprocess.run(command, capture_output=True, text=True, timeout=timeout, env=env)

    def refuse(self, message, config=None, timeout=10):
        result = self.invoke(config, timeout=timeout)
        self.assertEqual(result.returncode, 1, result.stdout+result.stderr)
        self.assertIn(message, result.stdout+result.stderr)
        self.assertTrue(self.state.exists())
        self.assertFalse(self.calls.exists())
        self.assertIn('agreement-producer-errors', result.stdout+result.stderr)
        return result

    def test_oversized_valid_config_refuses_before_downstream_commands(self):
        self.config.write_text('{"plan_next_command_json":"[]"}' + ' '*65520)
        self.refuse('producer config exceeds 65536 bytes')

    def test_symlink_config_refuses_before_downstream_commands(self):
        target = self.root/'target.json'
        target.write_text('{}')
        self.config.symlink_to(target)
        self.refuse('symlinked producer config')

    def test_fifo_config_refuses_without_blocking(self):
        os.mkfifo(self.config)
        self.refuse('producer config is not a regular file', timeout=3)

    def test_non_object_config_refuses_before_downstream_commands(self):
        self.config.write_text('[]')
        self.refuse('producer config must be one object')

    def test_trailing_config_data_refuses_before_downstream_commands(self):
        self.config.write_text('{} {}')
        self.refuse('invalid producer config JSON')

    def invoke_with_default_root(self, config):
        """Run the actual CLI from an isolated tree without an explicit --state."""
        copied = self.root/'cli-copy'
        shutil.rmtree(copied, ignore_errors=True)
        shutil.copytree(SUP, copied/'sup')
        (copied/'baloot-state').mkdir()
        plan = copied/'plan.json'
        plan.write_text(json.dumps({'generated':'2026-11-21','slices':[sl('S1',1)]}))
        command = [sys.executable, str(copied/'sup/agreement-producer.py'), '--next', '1',
                   '--plan', str(plan), '--repo', str(copied/'repo'), '--config', str(config)]
        env = dict(os.environ, BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0')
        result = subprocess.run(command, capture_output=True, text=True, timeout=10, env=env)
        return result, copied/'baloot-state'

    def test_invalid_late_key_does_not_partially_apply_config(self):
        cases = (
            ({'state': str(self.root/'other'), 'bogus': 1}, 'unsupported config key: bogus'),
            ({'state': str(self.root/'other'), 'completions': []},
             'invalid producer config value: completions'),
        )
        for config, expected_error in cases:
            with self.subTest(config=config):
                self.config.write_text(json.dumps(config))
                result, default_state = self.invoke_with_default_root(self.config)
                self.assertEqual(result.returncode, 1, result.stdout+result.stderr)
                self.assertIn(expected_error, result.stdout+result.stderr)
                reports = list(default_state.rglob('*.json'))
                self.assertTrue(reports, result.stdout+result.stderr)
                self.assertFalse((self.root/'other').exists())

    def test_duplicate_normalized_config_keys_refuse(self):
        import argparse
        import importlib.util
        script = SUP/'agreement-producer.py'
        spec = importlib.util.spec_from_file_location('producer_duplicate_keys', script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.config.write_text(json.dumps({'a-b': 1, 'a_b': 2}))
        args = argparse.Namespace(a_b='')
        with unittest.mock.patch.object(module.sys, 'argv', [str(script)]):
            with self.assertRaisesRegex(ValueError, 'invalid producer config key: a_b'):
                module._apply_producer_config(args, self.config)

    def test_bad_config_value_on_cli_overridden_key_is_ignored(self):
        self.config.write_text(json.dumps({'completions': []}))
        result = self.invoke(extra=('--completions', str(self.root/'completions.tsv')))
        self.assertNotIn('invalid producer config value: completions', result.stdout+result.stderr)
        self.assertTrue(self.calls.exists(), result.stdout+result.stderr)

    def test_path_replacement_after_capture_cannot_change_config(self):
        # Exercise real main() and replace the path only after its descriptor read.
        self.config.write_text(json.dumps({'state': str(self.root/'A')}))
        script = SUP/'agreement-producer.py'
        import importlib.util
        spec = importlib.util.spec_from_file_location('producer_entry_snapshot', script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        original_read = os.read
        config_fd = None
        original_open = os.open
        def track_open(path, flags, *args, **kwargs):
            nonlocal config_fd
            fd = original_open(path, flags, *args, **kwargs)
            if os.fspath(path) == str(self.config):
                config_fd = fd
            return fd
        def replace_after_read(fd, size):
            data = original_read(fd, size)
            if fd == config_fd:
                replacement = self.root/'replacement.json'
                replacement.write_text(json.dumps({'state': str(self.root/'B')}))
                os.replace(replacement, self.config)
            return data
        old_argv = sys.argv
        try:
            os.open = track_open
            os.read = replace_after_read
            sys.argv = [str(script), '--next', '9', '--config', str(self.config),
                        '--plan', str(self.root/'missing-plan.json')]
            self.assertEqual(module.main(), 1)
        finally:
            os.open = original_open
            os.read = original_read
            sys.argv = old_argv
        self.assertTrue((self.root/'A'/'agreement-producer-errors').exists())
        self.assertFalse((self.root/'B').exists())

    def test_deep_config_json_uses_normal_refusal_path(self):
        self.config.write_text('['*20000)
        result = self.refuse('invalid producer config JSON')
        self.assertNotIn('Traceback', result.stderr)

    def test_config_exact_limit_controls(self):
        now = int(time.time())
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state/'load-level').write_text(
            f'LEVEL=green\nSLOTS=5\nVITEST_WORKERS=4\nGENERATION={"a"*32}\nUPDATED={now}\nSINCE={now}\n'
        )
        base = json.dumps({'plan_next_command_json': json.dumps([sys.executable, str(self.recorder), str(self.calls)])})
        exact = base + ' '*(65536-len(base.encode()))
        self.assertEqual(len(exact.encode()), 65536)
        self.config.write_text(exact)
        accepted = self.invoke()
        self.assertTrue(accepted.returncode in (0, 1), accepted.stdout+accepted.stderr)
        self.assertTrue(self.calls.exists(), accepted.stdout+accepted.stderr)
        self.calls.unlink()
        self.config.write_text(exact+' ')
        self.refuse('producer config exceeds 65536 bytes')


if __name__ == '__main__':
    unittest.main()
