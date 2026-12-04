"""The central decision sync publishes with both Python no-bytecode flags."""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class DecisionSyncCentralFlagTests(unittest.TestCase):
    def test_central_branch_sets_python_flags_and_publishes_current_inventory(self):
        repo_root = Path(__file__).resolve().parents[2]
        script = repo_root / 'sup' / 'decision-sync.sh'
        inventory = (repo_root / 'sup' / 'decision_inventory.py').resolve()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            state = root / 'state'
            state.mkdir()
            (state / 'fix-round-limit').write_text('5\n')
            bindir = root / 'bin'
            bindir.mkdir()
            record = root / 'python-record'
            shim = bindir / 'python3'
            shim.write_text(
                '#!/bin/sh\n'
                'printf "%s\\n" "${PYTHONDONTWRITEBYTECODE-unset}" > "$PYTHON_RECORD"\n'
                'printf "%s\\n" "$@" >> "$PYTHON_RECORD"\n'
                f'exec "{sys.executable}" "$@"\n'
            )
            shim.chmod(0o755)
            env = dict(os.environ)
            env.pop('PYTHONDONTWRITEBYTECODE', None)
            env.pop('PYTHONPATH', None)
            env.update({
                'BALOOT_HOST': 'khalidWorks',
                'BALOOT_STATE': str(state),
                'PATH': str(bindir) + ':' + env['PATH'],
                'PYTHON_RECORD': str(record),
            })
            result = subprocess.run(
                ['bash', str(script)], env=env, capture_output=True, text=True, timeout=15
            )
            lines = record.read_text().splitlines()
            inventory_record = json.loads((state / 'decision-inventory.json').read_text())
            self.assertEqual(result.returncode, 0)
            self.assertEqual(result.stdout, '')
            self.assertEqual(result.stderr, '')
            self.assertEqual(lines[0], '1')
            self.assertEqual(lines[1:], [
                '-B', str(inventory), 'publish-current', str(state)
            ])
            self.assertEqual(
                inventory_record['files']['fix-round-limit'],
                base64.b64encode(b'5\n').decode(),
            )
            self.assertEqual(inventory_record['version'], 1)


if __name__ == '__main__':
    unittest.main()
