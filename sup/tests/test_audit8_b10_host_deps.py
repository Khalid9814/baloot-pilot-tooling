"""F205: health must observe the executable selected by the prep worker."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'host-deps.sh'


class HostDependencies(unittest.TestCase):
    def test_hidden_codex_is_missing_but_flutter_uses_worker_sdk_resolution(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            for name in ('.npm-global/bin/codex', 'development/flutter/bin/flutter'):
                tool = home / name
                tool.parent.mkdir(parents=True, exist_ok=True)
                if name.endswith('/flutter'):
                    # Lessons 345/354: the worker resolves FLUTTER_ROOT outside PATH, and the probe
                    # reads the SDK's own version record instead of starting the (slow) tool.
                    tool.write_text('#!/bin/sh\nexit 9\n')
                    cache = tool.parent / 'cache'; cache.mkdir()
                    (cache / 'flutter.version.json').write_text('{"frameworkVersion": "3.44.1", "channel": "stable"}')
                else:
                    tool.write_text('#!/bin/sh\necho hidden-version\n')
                tool.chmod(0o755)
            selected = home / 'worker-bin'
            selected.mkdir()
            result = subprocess.run(['bash', str(SCRIPT)], env=dict(os.environ, HOME=tmp,
                                    BALOOT_BIN_DIR=str(selected)), text=True, capture_output=True, timeout=55)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('codex missing', result.stdout.splitlines())
            self.assertIn('flutter present', result.stdout.splitlines())
            self.assertIn(str(home/'development/flutter/bin/flutter'), result.stdout)

    def test_flutter_without_version_record_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            tool = Path(tmp) / 'development/flutter/bin/flutter'
            tool.parent.mkdir(parents=True); tool.write_text('#!/bin/sh\necho 1\n'); tool.chmod(0o755)
            (Path(tmp) / 'worker-bin').mkdir()
            result = subprocess.run(['bash', str(SCRIPT)], env=dict(os.environ, HOME=tmp,
                                    BALOOT_BIN_DIR=str(Path(tmp) / 'worker-bin')), text=True, capture_output=True, timeout=55)
            self.assertIn('flutter missing', result.stdout.splitlines())

    def test_selected_runtime_is_executed_and_its_path_reported(self):
        for status in (0, 9):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                selected = root / 'worker-bin'
                selected.mkdir()
                log = root / 'called'
                tool = selected / 'codex'
                tool.write_text('#!/bin/sh\nprintf "%s" "$*" > "'+str(log)+'"\necho fixture-version\nexit '+str(status)+'\n')
                tool.chmod(0o755)
                result = subprocess.run(['bash', str(SCRIPT)], env=dict(os.environ, HOME=tmp,
                                        BALOOT_BIN_DIR=str(selected)), text=True, capture_output=True, timeout=55)
                self.assertEqual(result.returncode, 0, result.stderr)  # detection never gates
                self.assertEqual(log.read_text(), '--version')
                self.assertIn('codex '+('present' if status == 0 else 'missing'), result.stdout.splitlines())
                self.assertIn(str(tool), result.stdout)


if __name__ == '__main__':
    unittest.main()
