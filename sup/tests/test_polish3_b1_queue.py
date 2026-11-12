"""Queue recovery uses immutable admitted bytes and typed gate observations."""
import os
from pathlib import Path
import subprocess
import unittest

from sup.tests.c2_fixture_runtime import effective
from sup.tests.test_polish3_b1_prep import PREP, Prep, function


class Queue(Prep):
    def setUp(self):
        super().setUp()
        (self.root / 'state/priority-queue').mkdir()
        (self.root / 'state/packet-ok').mkdir()
        (self.root / 'tools/sup/packet-hash.sh').write_text('#!/bin/bash\nsha256sum "$1" | cut -d" " -f1\n')
        # A bounded dry-run consumer; it records the exact inspected bytes.
        (self.root / 'tools/sup/packet-dryrun.sh').write_text('''#!/bin/bash
cp "$1" "$CASE/state/assessed"
[ "${DRYRUN_RC:-0}" = 0 ] || exit "$DRYRUN_RC"
h=$(bash "$CASE/tools/sup/packet-hash.sh" "$1")
echo '2026-11-12T00:00:00Z dry run SCOPE_OK' > "$CASE/state/packet-ok/$h"
''')

    def queue_functions(self):
        return '\n'.join(function(name) for name in ('queue_publish', 'rq_dir', 'packet_admit', 'packet_reserve'))

    def gate_setup(self, action):
        (self.root / 'tools/sup/queue_readiness.py').write_text('raise SystemExit(0)\n') # readiness is qualified by c3; this fixture exercises additive observation rollback
        (self.root / 'tools/sup/queue-gate.sh').write_text('#!/bin/bash\n'+action+'\n')
        packet = self.root / 'state/priority-queue/item.md'
        packet.write_text('# PRIORITY TASK\nTASK_CODE: TASK\nEXPECTED_FILES: [source]\n')
        return packet

    def reserve(self, action):
        self.gate_setup(action)
        return self.sh(self.queue_functions() + '''
DED=""; A1_CAP=4
packet_reserve "$S/priority-queue/item.md"
''')

    def test_G076_verified_prerequisite_observation_survives_rollback(self):
        p = self.reserve("echo 'GATE-MERGED: 123 456' >> \"$1\"; exit 1")
        self.assertNotEqual(p.returncode, 0)
        returned = self.root / 'state/priority-queue/item.md'
        self.assertIn('GATE-MERGED: 123 456',effective(returned,self.root/'state'))
        self.assertIn('EXPECTED_FILES: [source]', returned.read_text())
        self.assertFalse(list((self.root / 'state').glob('priority-task.inflight-*')))

    def test_G076_non_observation_mutations_and_removed_prerequisites_are_rejected(self):
        for action in ["echo 'EXPECTED_FILES: [other]' >> \"$1\"; exit 1",
                       "echo 'GATE-MERGED: nope' >> \"$1\"; exit 1",
                       "sed -i 's/GATE-MERGED: 123/GATE-MERGED: 456/' \"$1\"; exit 1"]:
            with self.subTest(action=action):
                self.gate_setup(action)
                packet = self.root / 'state/priority-queue/item.md'
                packet.write_text(packet.read_text()+'GATE-MERGED: 123\n')
                original = packet.read_bytes()
                p = self.sh(self.queue_functions()+'''DED=""; A1_CAP=4
gh(){ echo MERGED; }
packet_reserve "$S/priority-queue/item.md"
''')
                self.assertNotEqual(p.returncode, 0)
                self.assertEqual(packet.read_bytes(), original)

    def test_G076_clear_packet_retains_exact_admitted_bytes(self):
        p = self.reserve('exit 0')
        self.assertEqual(p.returncode, 0, p.stderr)
        reserved = Path(p.stdout.strip())
        self.assertEqual(reserved.read_text(), '# PRIORITY TASK\nTASK_CODE: TASK\nEXPECTED_FILES: [source]\n')


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(Queue(name) for name in loader.getTestCaseNames(Queue) if name.startswith('test_G076_'))


if __name__ == '__main__':
    unittest.main()
