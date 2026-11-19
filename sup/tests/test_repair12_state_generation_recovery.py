import hashlib
import json
import tempfile
import unittest
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pr_lifecycle


class StateGenerationRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.state = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_committed_journal_replays_whole_set_and_deletion(self):
        (self.state/'a').write_bytes(b'old-a')
        (self.state/'b').write_bytes(b'old-b')
        original = pr_lifecycle.save
        def interrupted(path, value, **kwargs):
            original(path, value, **kwargs)
            if path.name == '.state-install.json' and value.get('phase') == 'committed':
                raise OSError('simulated process interruption')
        with patch.object(pr_lifecycle, 'save', side_effect=interrupted):
            with self.assertRaises(OSError):
                pr_lifecycle.install_set(self.state, {'a': b'new-a', 'b': None})
        self.assertTrue(pr_lifecycle.recover_install_set(self.state))
        self.assertEqual((self.state/'a').read_bytes(), b'new-a')
        self.assertFalse((self.state/'b').exists())
        self.assertFalse((self.state/'.state-install.json').exists())

    def test_incomplete_or_corrupt_journal_refuses(self):
        journal = self.state/'.state-install.json'
        journal.write_text(json.dumps({'version': 2, 'phase': 'prepared', 'members': {}}))
        with self.assertRaisesRegex(ValueError, 'pending recovery'):
            pr_lifecycle.recover_install_set(self.state)

    def test_unsupported_version_and_bad_binding_refuse(self):
        import hashlib
        directory = '.state-install-' + 'c' * 32
        members = {}
        binding = hashlib.sha256(json.dumps(dict(directory=directory, members=members),
            sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        journal = self.state/'.state-install.json'
        for row in (
            dict(version=1, phase='prepared', directory=directory, members=members, binding_sha256=binding),
            dict(version=2, phase='prepared', directory=directory, members=members, binding_sha256='0'*64),
        ):
            journal.write_text(json.dumps(row))
            with self.assertRaisesRegex(ValueError, 'pending recovery'):
                pr_lifecycle.recover_install_set(self.state)
        journal.write_text('{')
        with self.assertRaisesRegex(ValueError, 'pending recovery'):
            pr_lifecycle.recover_install_set(self.state)

    def test_staged_hash_mismatch_refuses_without_applying(self):
        root = self.state/('.state-install-' + 'd' * 32)
        root.mkdir()
        (root/'0').write_bytes(b'wrong')
        members = {'fixture-record-17.json': {'stage': root.name+'/0', 'target_sha256': '0'*64,
            'pre_sha256': None, 'pre_stage': None}}
        binding = hashlib.sha256(json.dumps(dict(directory=root.name, members=members),
            sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        (self.state/'.state-install.json').write_text(json.dumps(dict(
            version=2, phase='committed', directory=root.name, members=members,
            binding_sha256=binding)))
        with self.assertRaisesRegex(ValueError, 'pending recovery.*staged hash differs'):
            pr_lifecycle.recover_install_set(self.state)
        self.assertFalse((self.state/'fixture-record-17.json').exists())

    def test_prepared_journal_cannot_delete_single_component_state_directory(self):
        import hashlib
        directory = self.state/'owner-grants'; directory.mkdir()
        keep = directory/'keep.json'; keep.write_text('preserve')
        members = {}
        binding = hashlib.sha256(json.dumps(dict(directory='owner-grants', members=members),
            sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        (self.state/'.state-install.json').write_text(json.dumps(dict(
            version=2, phase='prepared', directory='owner-grants', members=members,
            binding_sha256=binding)))
        with self.assertRaisesRegex(ValueError, 'pending recovery'):
            pr_lifecycle.recover_install_set(self.state)
        self.assertEqual(keep.read_text(), 'preserve')


if __name__ == '__main__':
    unittest.main()
