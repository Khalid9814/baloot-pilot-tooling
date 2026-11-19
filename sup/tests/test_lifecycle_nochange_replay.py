"""No-change lifecycle records are pinned to real repair lease attempts."""
import json
from pathlib import Path
import tempfile
import unittest

from sup.tests import repair_credit_fixture as fixture


class NochangeReplay(unittest.TestCase):
    def setup_state(self, root, *, adopted=True, count=0):
        root = Path(root)
        state = root / 'baloot-state'
        state.mkdir()
        fixture.install(root)
        (state / 'fixcount-7').write_text(f'{count}\n')
        (state / 'fix-round-limit').write_text('5\n')
        if adopted:
            fixture.adopt(root, count)
        return state

    def begin_attempt(self, state, lease, *, step=True):
        attempt = fixture.rpc(
            state, lease, 'round-reserve', head='a' * 40,
            inputs_sha256='b' * 64, guidance_sha256='-')['round_receipt']['attempt']
        if step:
            result = fixture.rpc(
                state, lease, 'round-step', attempt=attempt, head='a' * 40,
                prompt_sha256='c' * 64, flow='prep-fix', ordinal=1,
                guidance_sha256='-')
            self.assertTrue(result['round_receipt']['launch'])
        return attempt

    def persisted(self, state):
        return json.loads((state / 'pr-lifecycle-7.json').read_text())

    def nochange(self, state, lease, signature):
        # The legacy operation accepts its signature directly; unlike round
        # RPC payloads, it does not decode the fixture's JSON wrapper.
        return fixture.transact(state, 7, 'nochange', lease=lease,
                                signature=signature)

    def test_same_attempt_replay_returns_same_row(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state = self.setup_state(root)
            lease = fixture.claim(root)
            try:
                attempt = self.begin_attempt(state, lease)
                first = self.nochange(state, lease, 'd' * 64)['count']
                first_row = self.persisted(state)
                replay = self.nochange(state, lease, 'e' * 64)
                self.assertEqual(first, 1)
                self.assertEqual(replay, first_row)
                self.assertEqual(self.persisted(state), first_row)
                self.assertEqual(first_row['nochange_attempts'], [attempt])
            finally:
                fixture.release(root, lease)

    def test_distinct_attempt_increments_count(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state = self.setup_state(root)
            attempts = []
            for _ in range(2):
                lease = fixture.claim(root)
                try:
                    attempts.append(self.begin_attempt(state, lease))
                    row = self.nochange(state, lease, 'd' * 64)
                    self.assertEqual(row['count'], len(attempts))
                finally:
                    fixture.release(root, lease)
            persisted = self.persisted(state)
            self.assertEqual(persisted['nochange_attempts'], attempts)
            self.assertEqual(persisted['count'], 2)

    def test_nochange_without_active_substantive_attempt_refuses(self):
        for reserve, step in ((False, False), (True, False)):
            with self.subTest(reserve=reserve, step=step), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                state = self.setup_state(root)
                lease = fixture.claim(root)
                try:
                    if reserve:
                        self.begin_attempt(state, lease, step=step)
                    with self.assertRaisesRegex(ValueError, '^no substantive writer attempt to record$'):
                        self.nochange(state, lease, 'd' * 64)
                    self.assertEqual(self.persisted(state)['count'], 0)
                finally:
                    fixture.release(root, lease)

    def test_legacy_row_without_rounds_keeps_behavior(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state = self.setup_state(root, adopted=False, count=1)
            (state / 'nochange-count-7').write_text('1\n')
            lease = fixture.claim(root)
            try:
                result = self.nochange(state, lease, 'd' * 64)
                persisted = self.persisted(state)
                self.assertEqual(result['count'], 2)
                self.assertEqual(persisted['count'], 2)
                self.assertEqual(persisted['signature'], 'd' * 64)
                self.assertNotIn('nochange_attempts', persisted)
                self.assertNotIn('rounds', persisted)
            finally:
                fixture.release(root, lease)


if __name__ == '__main__':
    unittest.main()
