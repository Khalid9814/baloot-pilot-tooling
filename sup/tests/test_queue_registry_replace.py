"""Exact owner-approved scope replaces a retained registry packet with an audit."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from sup.tests import test_queue_registry as queue_fixtures
from sup.tests import test_enforce_0c as fixtures
CHAIN = queue_fixtures.CHAIN
SUP = queue_fixtures.SUP


class QueueRegistryReplace(unittest.TestCase):
    setUp = queue_fixtures.QueueRegistry.setUp
    add = queue_fixtures.QueueRegistry.add
    load = queue_fixtures.QueueRegistry.load
    write = queue_fixtures.QueueRegistry.write

    def scope_packet(self, paths=None, question=None, answer='نعم'):
        paths = ['a.txt', 'b.txt'] if paths is None else paths
        self.new = self.state/'priority-task.taken-g002c-scope.md'
        self.new_ref = 'ledger:2026-11-12T09:00:00Z#L2314'
        question = question or f'Approve queue scope for {self.code} EXPECTED_FILES: {json.dumps(paths, ensure_ascii=False)}?'
        self.ledger += f'- 2026-11-12T09:00:00Z OWNER chat {self.code} Question: «{question}» Answer verbatim: «{answer}»\n'
        self.chain = CHAIN.encode(CHAIN.inventory(self.ledger, self.plan))
        self.new.write_text(f'TASK_CODE: {self.code}\nEXPECTED_FILES: {json.dumps(paths, ensure_ascii=False)}\n'
                            f'SCOPE_OWNER_APPROVAL: {self.new_ref}\nGATE-TASK-MERGED: HISTORICAL\n')

    def replace(self):
        from queue_registry import replace
        return replace(self.p, self.code, self.new, self.new_ref, 'ledger:2026-11-12T06:58:41Z#L2312')

    def test_replaces_superseded_owner_row_preserves_old_packet_and_audit(self):
        self.add(); old = self.load()[0]; original = self.packet.read_bytes()
        self.scope_packet()
        entry = self.replace()
        self.assertEqual(self.load(), [entry])
        self.assertEqual(self.packet.read_bytes(), original)
        task = self.p.queue_tasks()[self.code]
        self.assertEqual(task['expected_files'], ['a.txt', 'b.txt'])
        self.assertEqual(task['depends_on'], ['EXT:HISTORICAL'])
        from queue_registry import AUDIT
        audit = json.loads((self.state/AUDIT).read_text())
        self.assertEqual(audit['old'], old); self.assertEqual(audit['new'], entry)
        self.assertEqual(audit['action'], 'replace-intent')
        self.new.write_text(self.new.read_text() + 'tampered\n')
        with self.assertRaises(ValueError): self.p.queue_tasks()

    def test_rejects_invalid_scope_or_approval_without_changing_registry(self):
        self.add(); original = (self.state/'approved-queue-tasks.tsv').read_bytes()
        self.scope_packet(); good = self.new.read_text()
        changes = [good.replace('EXPECTED_FILES: ["a.txt", "b.txt"]', '**EXPECTED_FILES:**\n- a.txt'),
                   good.replace('["a.txt", "b.txt"]', '[]'),
                   good.replace('["a.txt", "b.txt"]', '["a.txt", "a.txt"]'),
                   good.replace('["a.txt", "b.txt"]', '["../outside"]'),
                   good.replace('["a.txt", "b.txt"]', '["*.txt"]'),
                   good.replace('["a.txt", "b.txt"]', '["/absolute"]'),
                   good.replace('["a.txt", "b.txt"]', '[42]'),
                   good.replace('["a.txt", "b.txt"]', '["different.txt"]'),
                   good.replace('TASK_CODE: QUEUE-NEW', 'TASK_CODE: OTHER'),
                   good.replace(f'SCOPE_OWNER_APPROVAL: {self.new_ref}\n', ''),
                   good.replace(self.new_ref, self.owner_ref),
                   good + 'EXPECTED_FILES: ["a.txt"]\n',
                   good + 'EXPECTED_FILES: prose\n',
                   good + f'SCOPE_OWNER_APPROVAL: {self.new_ref}\n',
                   good + 'GATE-TASK-MERGED: invalid/code\n']
        for text in changes:
            with self.subTest(text=text):
                self.new.write_text(text)
                with self.assertRaises(ValueError): self.replace()
                self.assertEqual((self.state/'approved-queue-tasks.tsv').read_bytes(), original)
        self.new.write_text(good)
        for change in ('wrong code', 'no', 'generic', 'stale', 'broken chain'):
            with self.subTest(change=change):
                ledger = self.ledger; chain = self.chain
                if change == 'wrong code': self.ledger = self.ledger.replace('Approve queue scope for QUEUE-NEW', 'Approve queue scope for OTHER')
                if change == 'no': self.ledger = self.ledger.rsplit('«نعم»', 1)[0] + '«no»\n'
                if change == 'generic': self.ledger = self.ledger.replace('Approve queue scope for QUEUE-NEW EXPECTED_FILES: ["a.txt", "b.txt"]?', 'Approve QUEUE-NEW?')
                if change == 'stale': self.ledger += '- 2026-11-12T10:00:00Z OWNER chat QUEUE-NEW Question: «Approve QUEUE-NEW?» Answer verbatim: «no»\n'
                self.chain = CHAIN.encode(CHAIN.inventory(self.ledger, self.plan))
                if change == 'broken chain': self.chain = self.chain.replace('QUEUE-NEW', 'OTHER')
                with self.assertRaises(ValueError): self.replace()
                self.assertEqual((self.state/'approved-queue-tasks.tsv').read_bytes(), original)
                self.ledger = ledger; self.chain = chain

    def test_missing_duplicate_same_packet_and_unrelated_invalid_row_refuse(self):
        self.scope_packet()
        with self.assertRaises(ValueError): self.replace()
        # Existing target may be superseded, but other rows remain fully verified.
        old = dict(code=self.code, packet=self.packet.name, packet_sha256='f'*64, owner={}, decision={})
        from queue_registry import receipt
        old['owner'] = receipt(self.p.owner, self.owner_ref)
        old['decision'] = receipt(self.p.owner, 'ledger:2026-11-12T06:58:41Z#L2312')
        self.write([old, copy.deepcopy(old)])
        with self.assertRaises(ValueError): self.replace()
        self.write([old]); new = self.new; self.new = self.packet
        with self.assertRaises(ValueError): self.replace()
        self.new = new
        self.write([old, dict(copy.deepcopy(old), code='OTHER')])
        with self.assertRaises(ValueError): self.replace()

    def test_registered_empty_scope_cannot_use_unpinned_fallback(self):
        self.packet.write_text('TASK_CODE: QUEUE-NEW\n**EXPECTED_FILES:**\n- a.txt\n')
        self.add()
        helper = fixtures.Core(); helper.setUp(); helper.p = self.p
        helper.pr_fixture(dict(slice_id=self.code, objective=self.code, expected_files=['a.txt']))
        self.p.packet_paths = lambda _: ['a.txt']
        self.assertFalse(self.engine.merge_ready(1))

    def test_real_cli_replace_and_replay(self):
        self.add(); self.scope_packet()
        tasks = self.root/'tasks'; tasks.mkdir()
        (tasks/'claude-ledger.md').write_text(self.ledger)
        (tasks/'owner-answers.chain.tsv').write_text(self.chain)
        CHAIN.record_checkpoint(tasks/'owner-answers.chain.tsv.checkpoint.json',
            CHAIN.inventory(self.ledger,self.plan)[-1][3],'chat:offline-queue-replacement-fixture')
        plan = self.root/'plan.json'; plan.write_text(json.dumps(self.plan))
        r = subprocess.run([sys.executable, str(SUP/'queue_registry.py'), 'replace', '--state', str(self.state),
                            '--code', self.code, '--packet', str(self.new), '--owner', self.new_ref,
                            '--decision', 'ledger:2026-11-12T06:58:41Z#L2312', '--tasks', str(tasks),
                            '--plan', str(plan)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.p.queue_tasks()[self.code]['expected_files'], ['a.txt', 'b.txt'])
        from plan_audit import Replay
        from types import SimpleNamespace
        captured = dict(self.p.inputs)
        replay = Replay.__new__(Replay); replay.plan = self.plan; replay.state = self.state; replay.inputs = {}
        replay.snapshots = SimpleNamespace(read=lambda source: captured[source]); replay.owner = self.p.owner
        self.new.unlink(); (self.state/'approved-queue-tasks.tsv').unlink()
        self.assertEqual(replay.queue_tasks()[self.code]['expected_files'], ['a.txt', 'b.txt'])

    def test_same_lock_and_failed_audit_never_publish(self):
        self.add(); self.scope_packet()
        original = (self.state/'approved-queue-tasks.tsv').read_bytes()
        import queue_registry as registry
        import fcntl
        real_flock = fcntl.flock
        locks = []
        def observed(fd, operation):
            number = fd if isinstance(fd, int) else fd.fileno()
            locks.append((Path('/proc/self/fd', str(number)).resolve().name, operation))
            return real_flock(fd, operation)
        with patch.object(registry.fcntl, 'flock', side_effect=observed):
            self.replace()
        self.assertEqual(locks, [('.approved-queue-tasks.lock', fcntl.LOCK_EX)])
        # A publication error must preserve the original registry; intent is safe to retain.
        (self.state/'approved-queue-tasks.tsv').write_bytes(original)
        from queue_registry import AUDIT
        (self.state/AUDIT).unlink(); (self.state/AUDIT).symlink_to(self.root/'outside-audit')
        with self.assertRaises(OSError): self.replace()
        self.assertEqual((self.state/'approved-queue-tasks.tsv').read_bytes(), original)
        self.assertFalse((self.root/'outside-audit').exists())


if __name__ == '__main__': unittest.main()
