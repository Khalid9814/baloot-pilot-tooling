"""Owner-approved queue identities remain fail-closed outside frozen plan v53."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from plan_completion import Completion
from plan_evidence import Provider as LiveProvider
from plan_owner import Owner
from plan_records import sha
from sup.tests import test_enforce_0c as fixtures
from sup.tests import test_owner_ledger_chain as owner_fixtures
CHAIN = owner_fixtures.CHAIN

SUP = Path(__file__).resolve().parents[1]
DECISION = ('- 2026-11-12T06:58:41Z OWNER chat APPROVED-QUEUE-REGISTRY Question: '
            '«نسوي سجل للمهام اللي اعتمدتها من الطابور، عشان البوابات تقبل دمجها؟» Answer verbatim: «نعم»')


class QueueRegistry(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.state = self.root/'state'; self.state.mkdir()
        self.packet = self.state/'priority-task.taken-11120000.md'
        self.packet.write_text('TASK_CODE: QUEUE-NEW\nEXPECTED_FILES: ["a.txt"]\n')
        self.code = 'QUEUE-NEW'
        seed = owner_fixtures.OwnerChain(); seed.setUp(); self.plan = dict(seed.plan, slices=[], ext_sources={})
        self.ledger = seed.ledger + DECISION + '\n' + (
            '- 2026-11-12T07:00:00Z OWNER chat QUEUE-NEW Question: «Approve QUEUE-NEW?» Answer verbatim: «نعم»\n')
        self.owner_ref = 'ledger:2026-11-12T07:00:00Z#L2313'
        self.chain = CHAIN.encode(CHAIN.inventory(self.ledger, self.plan))
        self.p = fixtures.Provider(); self.p.state = self.state; self.p.plan = self.plan; self.p.inputs = {}
        self.p.file = lambda path, missing=None: LiveProvider.file(self.p, path, missing)
        self.p.packet_scopes = lambda *a, **kw: LiveProvider.packet_scopes(self.p,*a,**kw)
        self.p.queue_tasks = lambda: LiveProvider.queue_tasks(self.p)
        self.checkpoint=self.root/'chain.checkpoint.json'
        CHAIN.record_checkpoint(self.checkpoint,CHAIN.inventory(self.ledger,self.plan)[-1][3],'chat:offline-queue-fixture')
        self.p.owner = Owner(self.plan, lambda: self.ledger, lambda: self.chain,
                             expected_head=lambda: CHAIN.checkpoint_head(self.checkpoint))
        self.p.prs[1727] = dict(number=1727, title='fix (QUEUE-NEW)', body='',
                               head=dict(ref='topic', sha='a'*40), merged_at=None)
        self.engine = Completion(self.plan, [], self.p)

    def add(self, code=None, packet=None, owner=None):
        from queue_registry import add
        return add(self.p, code or self.code, packet or self.packet, owner or self.owner_ref, 'ledger:2026-11-12T06:58:41Z#L2312')

    def load(self):
        from queue_registry import load
        return load(self.p)

    def write(self, value):
        from queue_registry import encode
        (self.state/'approved-queue-tasks.tsv').write_bytes(encode(value))

    def refuses_identity(self):
        with self.assertRaises(ValueError): self.engine.identity_for(1727)

    def test_registered_resolves_using_ext_source_identifies_rules(self):
        self.add()
        self.assertEqual(self.engine.identity_for(1727), self.code)
        pr = self.p.prs[1727]; pr['title'] = 'other'; pr['head']['ref'] = 'codex/impl-queue-new'
        self.assertEqual(self.engine.identity_for(1727), self.code)
        pr['head']['ref'] += '-suffix'; self.refuses_identity()
        pr['task_marker'] = self.code
        self.assertEqual(self.engine.identity_for(1727), self.code)

    def test_unregistered_still_raises(self): self.refuses_identity()

    def test_tampered_packet_sha_raises_at_use_time_on_same_engine(self):
        self.add(); self.assertEqual(self.engine.identity_for(1727), self.code)
        self.packet.write_text(self.packet.read_text() + '\nchanged\n'); self.refuses_identity()

    def test_broken_chain_raises_at_use_time(self):
        self.add(); self.chain = self.chain.replace('QUEUE-NEW', 'OTHER-NEW'); self.refuses_identity()

    def test_duplicate_or_ambiguous_match_raises(self):
        self.add(); data = self.load(); data.append(copy.deepcopy(data[0]))
        self.write(data); self.refuses_identity()
        data.pop(); self.write(data)
        self.plan['ext_sources']['OTHER'] = 'external'; self.p.prs[1727]['task_marker'] = 'OTHER'
        self.refuses_identity()

    def test_producer_refuses_missing_wrong_or_negative_owner_evidence(self):
        for change in ('missing', 'wrong code', 'negative'):
            with self.subTest(change=change):
                if change == 'missing': self.ledger = self.ledger.split('- 2026-11-12T07:00:00Z')[0]
                else:
                    suffix = ('- 2026-11-12T07:00:00Z OWNER chat ' + ('OTHER' if change == 'wrong code' else self.code) +
                              ' Question: «Approve ' + ('OTHER' if change == 'wrong code' else self.code) +
                              '?» Answer verbatim: «' + ('no' if change == 'negative' else 'نعم') + '»\n')
                    self.ledger = self.ledger.split('- 2026-11-12T07:00:00Z')[0] + suffix
                self.chain = CHAIN.encode(CHAIN.inventory(self.ledger, self.plan))
                with self.assertRaises(ValueError): self.add()
                self.assertFalse((self.state/'approved-queue-tasks.tsv').exists())

    def test_producer_cli_refuses_missing_owner_and_never_writes_registry(self):
        r = subprocess.run([sys.executable, str(SUP/'queue_registry.py'), 'add', '--state', str(self.state),
                            '--code', self.code, '--packet', str(self.packet)], capture_output=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((self.state/'approved-queue-tasks.tsv').exists())

    def test_malformed_entries_never_fall_open(self):
        self.add(); original = self.load()
        for mutate in (lambda x: x[0].update(packet_sha256='f'*64),
                       lambda x: x[0]['owner'].update(chain_sha256='f'*64),
                       lambda x: x[0]['decision'].update(chain_sha256='f'*64)):
            data = copy.deepcopy(original); mutate(data); self.write(data); self.refuses_identity()
        self.write(original)
        path = self.state/'approved-queue-tasks.tsv'; raw = path.read_text()
        for bad in ('', raw + '\n', raw.replace('v1', 'v2'), raw + raw,
                    raw.replace('\tledger:', '\t\tledger:', 1),
                    raw.replace('\tledger:', '\t"unterminated', 1)):
            path.write_text(bad); self.refuses_identity()


    def test_producer_refuses_duplicate_and_plan_identity_collision(self):
        self.add()
        with self.assertRaises(ValueError): self.add()
        (self.state/'approved-queue-tasks.tsv').unlink()
        self.plan['ext_sources'][self.code] = 'already admitted'
        with self.assertRaises(ValueError): self.add()

    def test_registry_decision_and_current_task_approval_are_required(self):
        self.add()
        self.ledger += '- 2026-11-12T08:00:00Z OWNER chat QUEUE-NEW Question: «Approve QUEUE-NEW?» Answer verbatim: «no»\n'
        self.chain = CHAIN.encode(CHAIN.inventory(self.ledger, self.plan)); self.refuses_identity()

    def test_packet_must_name_exactly_one_code_and_stay_in_state(self):
        for text in ('TASK_CODE: OTHER\n', 'TASK_CODE: QUEUE-NEW\nTASK_CODE: QUEUE-NEW\n'):
            self.packet.write_text(text)
            with self.assertRaises(ValueError): self.add()
        other = self.root/'outside.md'; other.write_text('TASK_CODE: QUEUE-NEW\n')
        with self.assertRaises(ValueError): self.add(packet=other)

    def test_merge_ready_still_requires_checks_review_gates_and_dependencies(self):
        # Reuse the suite's real complete()/merge-document fixtures; only transport is fake.
        helper = fixtures.Core(); helper.setUp(); helper.p = self.p
        s = dict(slice_id=self.code, objective=self.code, expected_files=['a.txt'])
        pr, record = helper.pr_fixture(s); pr['merged_at'] = None
        self.packet.write_text('TASK_CODE: QUEUE-NEW\nEXPECTED_FILES: ["a.txt", ".github/workflows/a.yml"]\n')
        self.add(); self.p.no_light_codes = [self.code]; self.assertTrue(self.engine.merge_ready(1))
        self.p.green = False; self.assertFalse(self.engine.merge_ready(1)); self.p.green = True
        self.p.current = False; self.assertFalse(self.engine.merge_ready(1)); self.p.current = True
        self.p.gate_rows = []; self.assertFalse(self.engine.merge_ready(1))
        self.p.gate_rows = [dict(head='a'*40, branch='topic', mode='heavy')]
        bad = copy.deepcopy(record); bad['independent_review']['head'] = 'f'*40
        helper.publish(pr, bad); self.assertFalse(self.engine.merge_ready(1)); helper.publish(pr, record)
        self.p.paths = ['.github/workflows/a.yml']; self.p.packet_paths = lambda _: list(self.p.paths)
        self.p.owner.exact = lambda *a: False
        self.assertFalse(self.engine.merge_ready(1))
        self.p.owner.exact = lambda *a: True
        self.assertTrue(self.engine.merge_ready(1))
        self.p.paths = ['a.txt']; self.p.owner.exact = lambda *a: True
        # Re-register changed packet so the dependency itself, not stale SHA, blocks completion.
        (self.state/'approved-queue-tasks.tsv').unlink()
        self.packet.write_text(self.packet.read_text() + 'GATE-TASK-MERGED: NOT-DONE\n')
        self.add(); self.assertFalse(self.engine.merge_ready(1)); self.assertFalse(self.engine.ext_done(self.code, pr=pr))

    def test_ext_done_requires_registered_identity_and_revalidates_it(self):
        helper = fixtures.Core(); helper.setUp(); helper.p = self.p
        pr, _ = helper.pr_fixture(dict(slice_id=self.code, objective=self.code, expected_files=['a.txt']))
        self.assertFalse(self.engine.ext_done(self.code, pr=pr))
        self.add(); self.assertTrue(self.engine.ext_done(self.code, pr=pr))
        self.packet.write_text(self.packet.read_text()+'changed\n')
        self.assertFalse(self.engine.ext_done(self.code, pr=pr))

    def test_scope_comes_only_from_hash_bound_packet(self):
        self.add()
        self.p.packet_paths = lambda *a: ['unauthorized.txt']
        helper = fixtures.Core(); helper.setUp(); helper.p = self.p
        pr, _ = helper.pr_fixture(dict(slice_id=self.code, objective=self.code, expected_files=['a.txt']))
        self.p.paths = ['unauthorized.txt']
        self.assertFalse(self.engine.merge_ready(1))
        self.p.paths = ['a.txt']; self.assertTrue(self.engine.merge_ready(1))

    def test_registered_queue_replays_from_inventoried_bytes(self):
        from plan_audit import Replay
        from types import SimpleNamespace
        ledger = self.root/'ledger'; chain = self.root/'chain'
        ledger.write_text(self.ledger); chain.write_text(self.chain)
        self.p.owner = Owner(self.plan, lambda: self.p.file(ledger).decode(), lambda: self.p.file(chain).decode(),
                             expected_head=lambda: CHAIN.checkpoint_head(self.checkpoint,self.p.file))
        self.add(); self.assertIn(self.code, self.p.queue_tasks())
        captured = dict(self.p.inputs)
        replay = Replay.__new__(Replay); replay.plan = self.plan; replay.state = self.state; replay.inputs = {}
        replay.snapshots = SimpleNamespace(read=lambda source: captured[source])
        replay.owner = Owner(self.plan, lambda: replay.file(ledger).decode(), lambda: replay.file(chain).decode(),
                             expected_head=lambda: CHAIN.checkpoint_head(self.checkpoint,replay.file))
        self.packet.unlink(); ledger.unlink(); chain.unlink(); self.checkpoint.unlink(); (self.state/'approved-queue-tasks.tsv').unlink()
        self.assertIn(self.code, replay.queue_tasks())
        captured[str(self.packet)] += b'changed'
        with self.assertRaises(ValueError): replay.queue_tasks()

    def test_missing_registry_decision_refuses_producer(self):
        self.ledger = self.ledger.replace(DECISION, '')
        self.chain = CHAIN.encode(CHAIN.inventory(self.ledger, self.plan))
        with self.assertRaises(ValueError): self.add()
        self.assertFalse((self.state/'approved-queue-tasks.tsv').exists())

    def test_numbered_dependency_and_dependency_cycle_fail_closed(self):
        self.packet.write_text(self.packet.read_text() + 'GATE-MERGED: 99\n')
        self.add()
        helper = fixtures.Core(); helper.setUp(); helper.p = self.p
        pr, _ = helper.pr_fixture(dict(slice_id=self.code, objective=self.code, expected_files=['a.txt']))
        self.p.prs[99] = dict(number=99, merged_at=None)
        self.assertFalse(self.engine.merge_ready(1))
        (self.state/'approved-queue-tasks.tsv').unlink()
        self.packet.write_text('TASK_CODE: QUEUE-NEW\nEXPECTED_FILES: ["a.txt"]\nGATE-TASK-MERGED: QUEUE-NEW\n')
        self.add(); self.assertFalse(self.engine.merge_ready(1)); self.assertFalse(self.engine.done(self.code))


    def test_producer_identity_and_owner_readiness_share_registry_identity(self):
        from merge_independent import identity
        pr = self.p.prs[1727]; self.p.open_prs = [dict(number=1727)]
        with self.assertRaises(ValueError): identity(pr, self.p, self.plan)
        self.add()
        self.assertEqual(identity(pr, self.p, self.plan), self.code)
        self.assertTrue(self.engine.ready_for_owner(self.code))
        pr['title'] = 'other'; pr['task_marker'] = self.code
        self.assertEqual(identity(pr, self.p, self.plan), self.code)
        self.assertTrue(self.engine.ready_for_owner(self.code))
        self.plan['ext_sources']['OTHER'] = 'external'; pr['title'] = 'fix (OTHER)'
        with self.assertRaises(ValueError): identity(pr, self.p, self.plan)
        self.assertFalse(self.engine.ready_for_owner(self.code))
        self.packet.write_text(self.packet.read_text() + 'changed\n')
        with self.assertRaises(ValueError): identity(pr, self.p, self.plan)


    def test_real_merge_preflight_copy_preserves_verified_registry_inputs(self):
        from merge_probe import copy_state
        self.add(); target = self.root/'probe'
        copy_state(self.state, target)
        from queue_registry import NAME
        self.assertEqual((target/NAME).read_bytes(), (self.state/NAME).read_bytes())
        self.assertEqual((target/self.packet.name).read_bytes(), self.packet.read_bytes())
        self.p.state = target
        self.assertEqual(self.engine.identity_for(1727), self.code)
        (target/self.packet.name).write_text('tampered')
        self.refuses_identity()



if __name__ == '__main__': unittest.main()
