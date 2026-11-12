"""The sealed admission entry point must retain authoritative owner scope."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agreement_producer as ap
import packet_agreement as pa
from plan_agreement import check
from plan_evidence import Provider as LiveProvider
from sup.tests.test_packet_agreement import doc
from sup.tests import test_plan_scope as scope_fixture


class SealedOwnerScope(unittest.TestCase):
    def test_owner_approved_scope_replays_and_rehashed_context_is_refused(self):
        h = scope_fixture.PlanScope(); h.setUp(); self.addCleanup(h.doCleanups)
        h.set_records([h.block()])
        f = h.f
        source = h.scope()['evidence_url']
        evidence = dict(source=source, verbatim=h.owner.block(source))
        f.evidence.update(owner_instructions=[evidence], primary_evidence=[evidence],
                          scope_constraints=[evidence])
        f.p.owner_source = f.p.primary_source = h.owner.block
        f.debate_launcher(converge=2)
        out = f.produce()
        self.assertEqual(out['status'], 'agreed', out)
        self.assertNotEqual(h.s['expected_files'], h.scope()['expected_files'])

        class Provider:
            check_agreement = LiveProvider.check_agreement
            owner = h.owner
            def __init__(self): self.inputs = {}
            def agreement_directory(self): return f.agreements
            def file(self, path):
                raw = Path(path).read_bytes(); self.inputs[str(path)] = raw; return raw
            def api(self, path): return f.posted[int(path.rsplit('/', 1)[1])]

        packet = f.p.packet_path(h.s)
        provider = Provider()
        admitted = provider.check_agreement(h.s, packet, f.p.base)
        saved = dict(provider.inputs)

        class Replay(Provider):
            def agreement_inventory(self, path):
                return json.loads(saved['agreement-inventory:'+str(path)])
            def file(self, path): return saved[str(path)]
            def surface_fact(self, key): return json.loads(saved[key])

        self.assertEqual(Replay().check_agreement(h.s, packet, f.p.base), admitted)
        root = f.agreements/'S1'
        revision = root/'round-2/revision.json'
        context = json.loads(revision.read_text())
        context['pilot_scope']['evidence_url'] = 'ledger:tampered'
        revision.write_text(json.dumps(context))
        # Refresh all outer hashes so refusal proves context validation itself.
        audit = json.loads((root/'debate.json').read_text())
        row = audit['rounds'][1]
        row['files'] = ap.debate.inventory(root/'round-2')
        ap.atomic_json(root/'round-2/status.json', row)
        ap.atomic_json(root/'debate.json', audit)
        comparison, body = pa.document(root/'comparison.md')
        comparison['debate_sha256'] = pa.sha(root/'debate.json')
        doc(root/'comparison.md', comparison, body)
        metadata, _ = pa.document(root/'agreement.md')
        metadata['comparison_sha256'] = pa.sha(root/'comparison.md')
        f.publish(root, metadata)
        with self.assertRaisesRegex(ValueError, 'packet agreement: revision context differs'):
            check(Provider(), h.s, packet, f.p.base)


if __name__ == '__main__':
    unittest.main()
