import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sys
SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import owner_telegram as tg


class ReleaseTargetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        self.config = self.root / 'telegram.env'
        self.config.write_text('TELEGRAM_BOT_TOKEN=FAKE_TOKEN\nTELEGRAM_CHAT_ID=123\n')
        self.config.chmod(0o600)
        self.bridge = tg.Bridge(self.state, self.root / 'ledger', self.root / 'chain',
                                self.root / 'plan', self.config, transport=lambda *_: None)

    def test_alternate_state_refuses_before_command_or_write(self):
        with patch.object(self.bridge, 'command') as command, patch.object(tg, 'RELEASE_STATE', Path('/production/state')):
            with self.assertRaisesRegex(tg.Refused, 'release is production-only: bridge state .* is not the release target'):
                self.bridge.unhold(1726)
        command.assert_not_called()
        self.assertEqual(list(self.state.iterdir()), [])

    def test_matching_state_builds_plain_and_scope_commands(self):
        binding = dict(grant='a' * 64, epoch=1, handled='handled', escalation_sha256='b' * 64,
                       operation='scope')
        with patch.object(tg, 'RELEASE_STATE', self.state), patch.object(self.bridge, 'command') as command:
            self.bridge.unhold(1726)
            command.assert_called_once_with(['bash', str(SUP / 'unhold.sh'), '1726', 'needs-fix'], timeout=240)
            self.bridge.operation.release_generation = 'c' * 64
            self.bridge.unhold(1726, binding)
        self.assertEqual(command.call_args_list[1].args[0],
                         ['bash', str(SUP / 'unhold.sh'), '1726', 'needs-fix', 'a' * 64, '1',
                          'handled', 'b' * 64, 'scope', 'c' * 64])
        self.assertEqual(command.call_args_list[1].kwargs, {'timeout': 240})

    def test_symlinked_bridge_or_release_state_refuses(self):
        link = self.root / 'state-link'
        link.symlink_to(self.state, target_is_directory=True)
        with patch.object(tg, 'RELEASE_STATE', self.state), patch.object(self.bridge, 'command') as command:
            self.bridge.state = link
            with self.assertRaisesRegex(tg.Refused, 'production-only'):
                self.bridge.unhold(1)
            self.bridge.state = self.state
            release_link = self.root / 'release-link'
            release_link.symlink_to(self.state, target_is_directory=True)
            with patch.object(tg, 'RELEASE_STATE', release_link):
                with self.assertRaisesRegex(tg.Refused, 'production-only'):
                    self.bridge.unhold(1)
        command.assert_not_called()

    def test_unhold_script_state_matches_release_constant(self):
        script = (SUP / 'unhold.sh').read_text()
        match = re.search(r'^pr=\$1; st=\$\{2:-prepared\}; R=[^;]+; S=(\S+)$', script, re.MULTILINE)
        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), str(tg.RELEASE_STATE))


if __name__ == '__main__':
    unittest.main()
