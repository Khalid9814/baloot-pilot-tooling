"""Agreement contracts exercised through production finalization and replay."""
import importlib.util
import json
from pathlib import Path
import shutil
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from sup.tests import test_agreement_producer as fixture
from sup.tests import test_plan_scope as scope_fixture
import agreement_debate as debate
import agreement_producer as ap
import packet_agreement as pa
import plan_agreement


class Protocol(unittest.TestCase):
    def setUp(self):
        self.f = fixture.ProducerTests(); self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def produce(self):
        self.f.debate_launcher(converge=2)
        result = self.f.produce()
        self.assertEqual(result['status'], 'agreed', result)
        self.root = Path(result['directory'])
        return result

    def rebind(self):
        """Refresh every outer digest; failures must come from contract checks."""
        audit = json.loads((self.root/'debate.json').read_text())
        for row in audit['rounds']:
            d = self.root/('round-'+str(row['round']))
            row['files'] = debate.inventory(d)
            ap.atomic_json(d/'status.json', row)
        ap.atomic_json(self.root/'debate.json', audit)
        comparison, body = pa.document(self.root/'comparison.md')
        comparison['debate_sha256'] = pa.sha(self.root/'debate.json')
        fixture.doc(self.root/'comparison.md', comparison, body)
        metadata, _ = pa.document(self.root/'agreement.md')
        metadata['comparison_sha256'] = pa.sha(self.root/'comparison.md')
        self.f.publish(self.root, metadata)

    def validate(self):
        return self.f.p.validate(self.root, self.f.slice, self.root/'packet.md')

    def test_manifest_contract_spans_launch_assents_publication_and_sealed_replay(self):
        seen = []
        original = self.f.p.launch
        def launch(directory, agent):
            round_ = directory.parent if directory.name in ('codex', 'claude') else directory
            manifest = json.loads((round_/'position-layout.json').read_text())
            seen.append((manifest['round'], agent))
            self.assertEqual(debate.position_directory(round_, agent, manifest['round']), directory)
            original(directory, agent)
        self.f.p.launch = launch
        result = self.produce()
        self.assertEqual(seen, [(1, 'Codex'), (1, 'Claude'), (2, 'Codex'), (2, 'Claude')])
        self.assertEqual(self.f.reviewed, ['Codex', 'Claude'])
        self.assertEqual(json.loads((self.root/'debate.json').read_text())['protocol'], 'explicit-adoption-v2')
        for number in (1, 2):
            d = self.root/f'round-{number}'
            self.assertEqual(json.loads((d/'position-layout.json').read_text()), debate.position_layout(number))
        provider = SimpleNamespace(inputs={}, file=lambda path: Path(path).read_bytes())
        with plan_agreement.sealed_directory(provider, self.f.agreements/'S1') as saved:
            self.f.p.validate(saved, self.f.slice, saved/'packet.md')
        self.assertEqual(result['rounds'][-1]['status'], 'agreed')

    def test_v2_never_falls_back_to_flat_artifacts_after_rehashing(self):
        self.produce()
        d = self.root/'round-2'
        for agent in ('codex', 'claude'):
            shutil.copyfile(d/agent/(agent+'-position.md'), d/(agent+'-position.md'))
            shutil.rmtree(d/agent)
        self.rebind()
        with self.assertRaisesRegex(ValueError, 'mixed/unexpected position layout'):
            self.validate()

    def test_mixed_round_refuses_before_live_reviewer_or_replay(self):
        self.produce()
        d = self.root/'round-2'
        shutil.copyfile(d/'codex/codex-position.md', d/'codex-position.md')
        self.rebind()
        with self.assertRaisesRegex(ValueError, 'mixed/unexpected position layout'):
            self.validate()
        spec = importlib.util.spec_from_file_location('u6_review', fixture.SUP/'agreement-producer.py')
        cli = importlib.util.module_from_spec(spec); spec.loader.exec_module(cli)
        with patch.object(cli.subprocess, 'run') as model:
            with self.assertRaisesRegex(ValueError, 'mixed/unexpected position layout'):
                cli.review_live(self.root, 'Claude', self.root/'packet.md', 'fixture')
            model.assert_not_called()

    def test_missing_or_redirected_manifest_is_not_a_legacy_round(self):
        self.produce()
        path = self.root/'round-2/position-layout.json'
        raw = path.read_bytes()
        path.unlink(); self.rebind()
        with self.assertRaisesRegex(ValueError, 'missing versioned position layout'):
            self.validate()
        manifest = json.loads(raw)
        manifest['positions']['Codex'] = '../codex'
        path.write_text(json.dumps(manifest)); self.rebind()
        with self.assertRaisesRegex(ValueError, 'position layout manifest differs'):
            self.validate()

    def test_explicit_historical_nested_v1_remains_supported(self):
        self.produce()
        (self.root/'position-layout.json').unlink()
        for d in (self.root/'round-1', self.root/'round-2'):
            (d/'position-layout.json').unlink()
        audit = json.loads((self.root/'debate.json').read_text())
        audit['protocol'] = debate.NESTED_PROTOCOL
        ap.atomic_json(self.root/'debate.json', audit); self.rebind()
        self.validate()
        self.assertEqual(debate.position_directory(self.root/'round-2', 'Codex', 2),
                         self.root/'round-2/codex')
        # Removing nested artifacts cannot silently select the old flat schema.
        d = self.root/'round-2'
        shutil.copyfile(d/'codex/codex-position.md', d/'codex-position.md')
        shutil.rmtree(d/'codex'); self.rebind()
        with self.assertRaisesRegex(ValueError, 'mixed/unexpected position layout'):
            self.validate()

    def test_unknown_protocol_and_wrong_manifest_versions_refuse(self):
        self.produce()
        audit = json.loads((self.root/'debate.json').read_text())
        audit['protocol'] = 'future-v999'
        ap.atomic_json(self.root/'debate.json', audit); self.rebind()
        with self.assertRaisesRegex(ValueError, 'unknown debate protocol'):
            self.validate()
        audit['protocol'] = debate.CONVERGENCE_PROTOCOL
        ap.atomic_json(self.root/'debate.json', audit)
        for version in (2, True):
            manifest = dict(debate.position_layout(2), version=version)
            ap.atomic_json(self.root/'round-2/position-layout.json', manifest)
            self.rebind()
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, 'position layout manifest differs'):
                self.validate()

    def test_owner_context_cannot_be_omitted_even_for_unexpanded_scope(self):
        self.produce()
        with self.assertRaisesRegex(ValueError, 'authority context requires owner'):
            pa.check(self.root, 'S1', self.root/'packet.md', self.f.p.base,
                     lambda n: self.f.posted[n], self.f.p.owner_source,
                     primary_source=self.f.p.primary_source, slice_intent=self.f.slice)
        self.f.p.owner = None
        with self.assertRaisesRegex(ValueError, 'authority context requires owner'):
            self.f.produce()
        with self.assertRaises(TypeError):
            debate.verify_audit(self.root, 'S1', self.f.p.base, {}, None)

    def test_replay_rejects_even_an_explicit_but_wrong_effective_scope(self):
        self.produce()
        scope = debate.AuthorityContext(self.f.slice, self.f.p.base, self.f.p.owner).scope()
        scope['expected_files'] = ['docs/other.md']
        with self.assertRaisesRegex(ValueError, 'debate authority context differs'):
            debate.verify_audit(self.root, 'S1', self.f.p.base, scope, None, self.f.p.owner)


class OwnerReplay(unittest.TestCase):
    def test_revoked_expansion_cannot_replay_or_resume_with_old_scope_receipt(self):
        h = scope_fixture.PlanScope(); h.setUp(); self.addCleanup(h.doCleanups)
        h.set_records([h.block()])
        f = h.f
        source = h.scope()['evidence_url']
        evidence = dict(source=source, verbatim=h.owner.block(source))
        f.evidence.update(owner_instructions=[evidence], primary_evidence=[evidence], scope_constraints=[evidence])
        f.p.owner_source = f.p.primary_source = h.owner.block
        f.debate_launcher(converge=2)
        result = f.produce(); self.assertEqual(result['status'], 'agreed', result)
        class Provider:
            owner = h.owner
            def __init__(self): self.inputs = {}
            def agreement_directory(self): return f.agreements
            def file(self, path): return Path(path).read_bytes()
            def api(self, path): return f.posted[int(path.rsplit('/', 1)[1])]
        packet = f.p.packet_path(h.s)
        plan_agreement.check(Provider(), h.s, packet, f.p.base)
        h.set_records([h.block(answer='لا')])
        with self.assertRaisesRegex(ValueError, 'plan scope refused'):
            plan_agreement.check(Provider(), h.s, packet, f.p.base)
        with self.assertRaisesRegex(ValueError, 'plan scope refused'):
            f.p.validate(f.agreements/'S1', h.s, packet)
        # A missing context cannot be mistaken for an empty owner decision set.
        provider = Provider(); provider.owner = None
        with self.assertRaisesRegex(ValueError, 'authority context requires owner'):
            plan_agreement.check(provider, h.s, packet, f.p.base)


if __name__ == '__main__':
    unittest.main()
