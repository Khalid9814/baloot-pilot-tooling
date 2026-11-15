"""Child-only document citations require exact approved provenance at every consumer."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from sup.tests import test_issue02_effective_inputs as effective_fixture
from agreement_producer_parts.input_context import bind
from agreement_producer_parts.task_context import VerifiedPrimary
from plan_audit import Replay
from plan_evidence import Provider
from plan_records import sha
import agreement_inputs as ai
import agreement_producer as producer
import agreement_sources as sources


class ChildTaskContext(unittest.TestCase):
    def setUp(self):
        self.e=effective_fixture.EffectiveInputs();self.e.setUp();self.addCleanup(self.e.doCleanups)
        self.f=self.e.f;self.path=self.f.root/'child/context.md';self.path.parent.mkdir()
        self.body=b'Reviewed context document; no owner authority.\n';self.path.write_bytes(self.body)
        self.reference=dict(source='tasks:child/context.md',sha256=sha(self.body))
        self.e.child['source_refs']=[self.reference];self.e.seal()

    def reader(self, provider, sid='CHILD', record_repo=False):
        def read(source,digest=None):
            if source.startswith('tasks:'):return provider.task_document(source,digest)
            if source.startswith('ledger:'):return provider.owner.block(source)
            if source.startswith('https://github.com/'):return provider.read(source).decode()
            if source.startswith('repo:'):
                if not record_repo:return self.f.files[source[5:]]
                result=provider.git('show',self.f.base+':'+source[5:])
                if result.returncode:raise ValueError('captured repository source unavailable')
                return result.stdout
            return sources.primary_special(source,digest)
        return VerifiedPrimary(read,provider,sid,self.f.base)

    def provider(self):
        return bind(Provider(self.f.plan,self.e.state,self.f.root,merged=[],open_prs=[]),self.f.root,
                    context=dict(plan=self.f.root/sources.V53_FILE,completions=self.f.root/'plan-completions.tsv'))

    def test_approved_child_citation_outside_objective_generates_and_consumes(self):
        self.assertNotIn('context.md',self.e.child['objective'])
        self.e.generate();manifest=self.e.saved();p=self.provider();primary=self.reader(p)
        self.assertIn(self.reference,manifest['primary_evidence'])
        self.assertEqual(manifest['open_questions'],[])
        inputs=producer.build_inputs(self.e.child,manifest,self.f.base,p.owner.block,primary)
        self.assertEqual(inputs['objective_intent'],self.e.child['objective'])
        self.assertEqual(p.inputs[str(self.path)],self.body)
        self.assertEqual((self.f.root/sources.V53_FILE).read_bytes(),self.f.raw)
        self.assertNotIn(self.body.decode().strip(),json.dumps(inputs))
        # A context citation cannot be moved into owner-instruction authority.
        forged=copy.deepcopy(manifest);forged['owner_instructions'].append(self.reference)
        with self.assertRaises(ValueError):producer.build_inputs(self.e.child,forged,self.f.base,p.owner.block,primary)

    def test_current_owner_and_review_and_document_tampering_refuse(self):
        self.e.generate();manifest=self.e.saved()
        for mutation in ('owner-no','missing-review','edited-child','document'):
            with self.subTest(mutation=mutation):
                self.path.write_bytes(self.body);self.e.seal()
                if mutation=='owner-no':self.e.seal(later='no')
                elif mutation=='missing-review':self.e.seal(reviews=1)
                elif mutation=='edited-child':
                    self.e.payload['slices'][0]=dict(self.e.child,source_refs=[dict(self.reference,sha256='0'*64)])
                    self.e.publish_completion()
                else:self.path.write_bytes(b'changed after generation')
                p=self.provider()
                with self.assertRaises(ValueError):
                    producer.build_inputs(self.e.child,manifest,self.f.base,p.owner.block,self.reader(p))

    def test_caller_effective_json_and_candidate_packet_cannot_declare_source(self):
        self.e.child.pop('source_refs');self.e.seal();self.e.generate();manifest=self.e.saved()
        manifest['primary_evidence'].append(self.reference)
        forged=dict(self.e.child,source_refs=[self.reference])
        p=self.provider();p.plan=dict(self.f.plan,slices=[*self.f.plan['slices'],forged])
        (self.e.state/'plan-packets').mkdir()
        (self.e.state/'plan-packets/CHILD.md').write_text('OBJECTIVE: '+forged['objective']+'\nSOURCE_REFS: '+json.dumps([self.reference]))
        with self.assertRaisesRegex(ValueError,'not declared by the verified'):
            producer.build_inputs(forged,manifest,self.f.base,p.owner.block,self.reader(p))
        # An edited installed plan cannot replace original adoption either.
        changed=self.f.root/'effective.json';changed.write_text(json.dumps(p.plan))
        p=bind(p,self.f.root,context=dict(plan=changed))
        with self.assertRaisesRegex(ValueError,'source plan differs'):
            producer.build_inputs(forged,manifest,self.f.base,p.owner.block,self.reader(p))

    def test_replay_proves_child_from_captured_bytes_after_live_sources_removed(self):
        self.e.generate();manifest=self.e.saved();p=self.provider()
        self.assertEqual(sources.validate_row('primary_evidence',self.reference,self.e.child['objective'],self.reader(p)),self.body)
        # Provider.read is fixture transport in this test; record the same API
        # envelopes the production comment adapter records, then use real Replay.
        for url,raw in self.e.artifacts.items():
            number=url.rsplit('-',1)[1]
            p.inputs['github:issues/comments/'+number]=json.dumps(dict(body=raw.decode(),id=int(number),html_url=url,updated_at='2026-11-12T00:00:00Z',user=dict(login='fixture'),
                issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/1527')).encode()
        saved=dict(p.inputs,plan=self.f.raw,merged=b'[]',open=b'[]')
        for path in (self.path,self.f.root/sources.V53_FILE,self.f.root/'plan-completions.tsv',
                     self.f.root/'claude-ledger.md',self.f.root/'owner-answers.chain.tsv',
                     self.f.root/'owner-answers.chain.tsv.checkpoint.json'):path.unlink()
        snapshot=SimpleNamespace(items=saved,read=lambda key:saved[key])
        replay=Replay(snapshot,dict(state=str(self.e.state),repo=str(self.f.root)))
        # Restore Provider's actual read method despite the outer fixture patch.
        from plan_evidence_parts.sources import SourcesMethods
        import plan_evidence
        replay.read=lambda url:SourcesMethods.read(replay,url,_module_context=vars(plan_evidence))
        self.assertEqual(sources.validate_row('primary_evidence',self.reference,self.e.child['objective'],self.reader(replay)),self.body)
        tampered=dict(saved);tampered[str(self.f.root/sources.V53_FILE)]=b'{}'
        bad=Replay(SimpleNamespace(items=tampered,read=lambda key:tampered[key]),dict(state=str(self.e.state),repo=str(self.f.root)))
        with self.assertRaises(ValueError):sources.validate_row('primary_evidence',self.reference,self.e.child['objective'],self.reader(bad))


if __name__ == '__main__': unittest.main()
