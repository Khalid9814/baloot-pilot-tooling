"""Pinned task documents stay outside prompts and survive the prep handoff."""
from sup.tests.packet_receipt_fixture import write_receipt
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agreement_producer as ap
import packet_agreement as pa
from sup.tests import test_agreement_producer as producer_fixture
from sup.tests import test_plan_selection as selection_fixture
from sup.tests import test_isolation as isolation_fixture


class Sources(unittest.TestCase):
    def test_acceptance_policy_is_read_only_scope_evidence(self):
        import agreement_sources as src
        row = src.acceptance_constraint()
        self.assertEqual(src.primary_special(row['source']), row['verbatim'])
        def unrelated_source(source):
            self.fail('pilot policy must resolve without fabricating repository/owner evidence')
        self.assertIsNone(src.validate_row('scope_constraints', row, 'intent', unrelated_source))
        for key in ('primary_evidence', 'owner_instructions'):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'scope constraint only'):
                src.validate_row(key, row, 'intent', unrelated_source)
        with self.assertRaisesRegex(ValueError, 'exact scope constraint'):
            src.validate_row('scope_constraints', dict(row, verbatim='Owner approved completion.'), 'intent', unrelated_source)

    def test_contract_template_is_unfenced_and_fenced_answer_refused(self):
        self.assertNotIn('```text', pa.position_contract())
        body = ''.join(k+': '+('["docs/a.md"]' if k == 'EXPECTED_FILES' else 'fixture')+'\n'
                       for k in pa.POSITION_KEYS)
        pa.validate_position(body)
        with self.assertRaises(ValueError):
            pa.validate_position('```text\n'+body+'```\n')

    def test_tasks_resolver_positive_and_negative(self):
        import agreement_sources as src
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); raw = b'owner reference\r\n'; (root/'source.md').write_bytes(raw)
            digest = hashlib.sha256(raw).hexdigest()
            with patch.object(src, 'TASKS', root):
                self.assertEqual(src.read_tasks('tasks:source.md', digest), raw)
                for path in ('../source.md', '/source.md', 'a/../../source.md', './source.md', ''):
                    with self.subTest(path=path), self.assertRaises(ValueError):
                        src.read_tasks('tasks:'+path, digest)
                for pin in ('0'*64, '', None, 'A'*64):
                    with self.subTest(pin=pin), self.assertRaises(ValueError):
                        src.read_tasks('tasks:source.md', pin)
                (root/'link.md').symlink_to(root/'source.md')
                (root/'linked-dir').symlink_to(root, target_is_directory=True)
                os.mkfifo(root/'fifo')
                for path in ('link.md', 'linked-dir/source.md', 'fifo'):
                    with self.subTest(path=path), self.assertRaises((OSError, ValueError)):
                        src.read_tasks('tasks:'+path, digest)


class EvidenceFlow(unittest.TestCase):
    launch = producer_fixture.ProducerTests.launch
    review = producer_fixture.ProducerTests.review
    publish = producer_fixture.ProducerTests.publish
    produce = producer_fixture.ProducerTests.produce

    def setUp(self):
        producer_fixture.ProducerTests.setUp(self)
        self.raw = ('owner source with context\r\n'*6000).encode()
        self.digest = hashlib.sha256(self.raw).hexdigest()
        self.source = 'tasks:source.md'
        self.slice['objective'] = 'Index codex-tasks/source.md'
        self.evidence['primary_evidence'].append(dict(source=self.source, sha256=self.digest))
        old = self.p.primary_source
        self.p.primary_source = lambda source, sha256=None: self.raw if source == self.source else old(source)

    def test_pinned_file_and_issue_reach_inputs_packet_and_launch(self):
        import agreement_sources as src
        old = self.p.launch
        def launch(directory, agent):
            inputs, _ = pa.document(directory/'inputs.md')
            self.assertIn(src.issue_constraint(), inputs['scope_constraints'])
            self.assertLess((directory/'inputs.md').stat().st_size, 10000)
            with tempfile.TemporaryDirectory() as tmp:
                src.copy_position_evidence(directory, Path(tmp), inputs)
                self.assertEqual((Path(tmp)/('evidence-'+self.digest+'.md')).read_bytes(), self.raw)
            old(directory, agent)
        self.p.launch = launch
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        packet = self.state/'plan-packets/S1.md'
        rows = src.packet_evidence(packet.read_text())
        self.assertEqual(rows[0]['sha256'], self.digest)
        self.assertNotIn(self.raw.decode(), (self.agreements/'S1/inputs.md').read_text())
        (self.agreements/'S1'/('evidence-'+self.digest+'.md')).write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError, 'sha256'):
            self.p.validate(self.agreements/'S1', self.slice, packet)

    def test_mismatched_or_undeclared_tasks_refused_before_launch(self):
        self.raw = b'changed'
        out = self.produce(); self.assertEqual(out['status'], 'escalated', out)
        self.assertFalse(self.launched)
        self.evidence['primary_evidence'][-1]['sha256'] = hashlib.sha256(self.raw).hexdigest()
        self.slice['objective'] = 'No declared source'
        out = self.produce(retry=True); self.assertEqual(out['status'], 'escalated', out)
        self.assertFalse(self.launched)


    def test_validator_rechecks_original_source_and_safe_path(self):
        import agreement_sources as src
        original = self.p.primary_source
        self.p.primary_source = lambda source, sha256=None: (src.primary_special(source, sha256)
            if source.startswith('tasks:') else original(source))
        source = self.root/'source.md'; source.write_bytes(self.raw)
        with patch.object(src, 'TASKS', self.root):
            out = self.produce(); self.assertEqual(out['status'], 'agreed', out)
            directory = self.agreements/'S1'; packet = self.state/'plan-packets/S1.md'
            source.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'sha256'):
                self.p.validate(directory, self.slice, packet)
            source.unlink(); target = self.root/'target.md'; target.write_bytes(self.raw)
            source.symlink_to(target)
            with self.assertRaises(OSError):
                self.p.validate(directory, self.slice, packet)
            source.unlink(); source.write_bytes(self.raw)
            inputs, _ = pa.document(directory/'inputs.md')
            inputs['primary_evidence'][-1]['source'] = 'tasks:../source.md'
            (directory/'inputs.md').unlink(); ap.write_doc(directory/'inputs.md', inputs)
            with self.assertRaisesRegex(ValueError, 'exact relative path'):
                self.p.validate(directory, self.slice, packet)

    def test_agent_issue_is_ignored_and_plan_issue_is_supplied(self):
        path = self.fixture.d/'claude-position.md'; meta, body = pa.document(path)
        from sup.tests.test_packet_agreement import doc
        doc(path, meta, 'ISSUE_NUMBER: LR-259\n'+body)
        self.fixture.reseal('Claude')
        out = self.produce()
        self.assertEqual(out['status'], 'agreed', out)
        packet=(self.agreements/'S1/packet.md').read_text()
        self.assertEqual(ap.headers(packet)['ISSUE_NUMBER'].strip(), '1527')

    def test_sealed_agreement_captures_pinned_tasks_for_replay(self):
        import shutil
        import agreement_sources as src
        from plan_agreement import check
        from plan_evidence import Provider as LiveProvider
        from plan_audit import Replay as SnapshotProvider
        from types import SimpleNamespace
        source=self.root/'source.md';source.write_bytes(self.raw)
        fixture=self
        class Provider:
            task_document=LiveProvider.task_document
            def __init__(self):self.inputs={}
            def agreement_directory(self):return fixture.agreements
            def file(self,path):
                raw=Path(path).read_bytes();self.inputs[str(path)]=raw;return raw
            def api(self,path):return fixture.posted[int(path.rsplit('/',1)[1])]
            class owner:
                @staticmethod
                def blocks():return []
                @staticmethod
                def block(source):return 'S1: do this exact task'
        with patch.object(src,'TASKS',self.root):
            self.assertEqual(self.produce()['status'],'agreed')
            provider=Provider();packet=self.state/'plan-packets/S1.md'
            live=check(provider,self.slice,packet,self.p.base)
            saved=dict(provider.inputs)
            self.assertEqual(saved['task-source:'+self.source],self.raw)
            source.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'sha256'):check(provider,self.slice,packet,self.p.base)
            source.unlink();shutil.rmtree(self.agreements);packet.unlink()
            class Replay(Provider):
                task_document=SnapshotProvider.task_document
                snapshots=SimpleNamespace(read=lambda key:saved[key])
                def file(self,path):return saved[str(path)]
                def agreement_inventory(self,path):return json.loads(saved['agreement-inventory:'+str(path)])
                def surface_fact(self,key):return json.loads(saved[key])
            replay=check(Replay(),self.slice,packet,self.p.base)
            self.assertEqual(replay,live)
            del saved['task-source:'+self.source]
            with self.assertRaises(KeyError):check(Replay(),self.slice,packet,self.p.base)


class Handoff(selection_fixture.Base):
    def setUp(self):
        super().setUp()
        self.plan = json.loads((selection_fixture.SUP/'tests/fixtures/plan-selection.json').read_text())
        self.plan_path = self.root/'plan.json'
        self.receipt = self.root/'receipt.md'
        self.handoff = self.root/'.autopilot'; self.handoff.mkdir()
        self.approve_fixture_source()

    approve_fixture_source = selection_fixture.SliceOutput.approve_fixture_source
    save = selection_fixture.SliceOutput.save
    receipt_ok = selection_fixture.SliceOutput.receipt_ok
    choose = selection_fixture.SliceOutput.choose

    def test_prep_handoff_copies_pinned_bytes_and_rejects_mutation(self):
        import agreement_sources as src
        self.receipt_ok(); packet = self.packet(self.plan['slices'][1])
        source = self.root/'source.md'; raw = b'owner bytes\r\n'; source.write_bytes(raw)
        digest = hashlib.sha256(raw).hexdigest()
        rows = [dict(source='tasks:source.md', sha256=digest, path='.autopilot/evidence-'+digest+'.md')]
        packet.write_text(packet.read_text()+'\nEVIDENCE_FILE: '+json.dumps(rows)+'\n')
        write_receipt(self.state,packet,self.env().packet_hash(packet))
        with patch.object(src, 'TASKS', self.root):
            rc, out, err, _ = self.choose()
            self.assertEqual((rc, out), (0, 'S2\n'), err)
            self.assertEqual((self.handoff/('evidence-'+digest+'.md')).read_bytes(), raw)
            source.write_bytes(b'changed')
            rc, out, err, _ = self.choose()
            self.assertEqual((rc, out), (2, 'NO_TASK\n'), err)
            self.assertIn('sha256', err)


class PositionEvidence(isolation_fixture.PositionTests):
    def test_position_admits_only_declared_verified_reference_bytes(self):
        import agreement_sources as src
        import isolate
        raw = b'owner document\r\n'; digest = hashlib.sha256(raw).hexdigest()
        meta = dict(primary_evidence=[dict(source='tasks:source.md', sha256=digest)],
                    objective_intent='Transcribe codex-tasks/source.md')
        ap.write_doc(self.root/'typed.md', meta)
        (self.root/'typed.md').replace(self.root/'inputs.md')
        inputs_hash = pa.sha(self.root/'inputs.md')
        reference = self.root/('evidence-'+digest+'.md'); reference.write_bytes(raw)
        isolate.position_inputs(self.root, self.base, inputs_hash)
        reference.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'sha256'):
            isolate.position_inputs(self.root, self.base, inputs_hash)
        reference.unlink(); outside = self.root/'outside'; outside.write_bytes(raw)
        reference.symlink_to(outside)
        with self.assertRaises(ValueError):
            isolate.position_inputs(self.root, self.base, inputs_hash)
        outside.unlink()
        with self.assertRaises(OSError):
            isolate.position_inputs(self.root, self.base, inputs_hash)
