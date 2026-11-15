"""Canonical child declarations cannot fall back to a live or caller-owned plan."""
import copy
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from sup.tests import test_issue02_child_task_context as child_fixture
from agreement_producer_parts.task_context import VerifiedPrimary
from plan_audit import Replay
from plan_records import sha
import agreement_sources as sources
import agreement_producer as producer
import plan_evidence


class ChildDeclarationReplay(unittest.TestCase):
    def fixture(self):
        f=child_fixture.ChildTaskContext();f.setUp();self.addCleanup(f.doCleanups)
        return f

    def captured(self,f,provider):
        for url,raw in f.e.artifacts.items():
            number=url.rsplit('-',1)[1]
            provider.inputs['github:issues/comments/'+number]=json.dumps(dict(body=raw.decode(),id=int(number),
                html_url=url,updated_at='2026-11-12T00:00:00Z',user=dict(login='fixture'),
                issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/1527')).encode()
        return dict(provider.inputs,plan=f.f.raw,merged=b'[]',open=b'[]')

    def replay(self,f,saved):
        value=Replay(SimpleNamespace(items=saved,read=lambda key:saved[key]),
                     dict(state=str(f.e.state),repo=str(f.f.root)))
        # The surrounding source fixture replaces Provider.read. Restore the real
        # transport dispatch here, whose api/git methods remain snapshot-only.
        from plan_evidence_parts.sources import SourcesMethods
        import plan_evidence
        value.read=lambda url:SourcesMethods.read(value,url,_module_context=vars(plan_evidence))
        return value

    def test_child_and_root_context_replay_forbid_every_live_file_read(self):
        f=self.fixture();p=f.provider();primary=f.reader(p)
        root_ref=dict(source='tasks:'+sources.V53_FILE,sha256=f.f.digest)
        for ref,raw in ((f.reference,f.body),(root_ref,f.f.raw)):
            self.assertEqual(sources.validate_row('primary_evidence',ref,f.e.child['objective'],primary),raw)
        saved=self.captured(f,p)
        for path in (f.path,f.f.root/sources.V53_FILE,f.f.root/'plan-completions.tsv',
                     f.f.root/'claude-ledger.md',f.f.root/'owner-answers.chain.tsv',
                     f.f.root/'owner-answers.chain.tsv.checkpoint.json'):path.unlink()
        with patch.object(sources,'read_regular',side_effect=AssertionError('live plan fallback')), \
             patch.object(Path,'read_text',side_effect=AssertionError('live text read')), \
             patch.object(Path,'read_bytes',side_effect=AssertionError('live bytes read')):
            replay=self.replay(f,saved)
            for ref,raw in ((f.reference,f.body),(root_ref,f.f.raw)):
                self.assertEqual(sources.validate_row('primary_evidence',ref,f.e.child['objective'],f.reader(replay)),raw)
            tampered=dict(saved);tampered[str(f.f.root/sources.V53_FILE)]=b'{}'
            with self.assertRaises(ValueError):
                sources.validate_row('primary_evidence',root_ref,f.e.child['objective'],f.reader(self.replay(f,tampered)))

    def test_nested_pure_child_consumes_and_replays_without_any_live_source(self):
        f=self.fixture();parent=copy.deepcopy(f.e.child)
        mid=dict(copy.deepcopy(parent),slice_id='Z-MID',order=1.0011)
        leaf=dict(copy.deepcopy(mid),slice_id='A-LEAF',order=1.0012)
        f.e.subdivide(parent,mid,number=90)
        split_path,proposal,_=f.e.subdivide(mid,leaf,number=91)
        self.assertEqual(f.e.generate(sid='A-LEAF')['open_questions'],[])
        target=f.f.root/'agreement-inputs/A-LEAF.json'
        manifest=json.loads(target.read_text());p=f.provider()
        def git_process(argv,**kwargs):
            self.assertTrue(argv[1].endswith('/pilot_git.py'))
            self.assertEqual(argv[2:5],['-C',str(f.f.root),'show'])
            commit,path=argv[5].split(':',1);self.assertEqual(commit,f.f.base)
            return subprocess.CompletedProcess(argv,0,f.f.files[path],'')
        with patch.object(plan_evidence.subprocess,'run',side_effect=git_process):
            current=producer.build_inputs(leaf,manifest,f.f.base,p.owner.block,f.reader(p,'A-LEAF',record_repo=True))
        self.assertEqual(current['objective_intent'],leaf['objective'])
        self.assertIn(f.reference,manifest['primary_evidence'])
        saved=self.captured(f,p)
        git_key='git:'+json.dumps(('show',f.f.base+':AGENTS.md'))
        self.assertIn(git_key,saved)
        git_changed=json.loads(saved[git_key]);git_changed['stdout']='changed captured scope policy'
        for path in (f.path,f.f.root/sources.V53_FILE,f.f.root/'plan-completions.tsv',
                     f.f.root/'claude-ledger.md',f.f.root/'owner-answers.chain.tsv',
                     f.f.root/'owner-answers.chain.tsv.checkpoint.json',
                     *(f.e.state/'plan-splits').glob('*.json')):path.unlink()
        with patch.object(sources,'read_regular',side_effect=AssertionError('live source fallback')), \
             patch.object(Path,'read_text',side_effect=AssertionError('live text read')), \
             patch.object(Path,'read_bytes',side_effect=AssertionError('live bytes read')), \
             patch.object(plan_evidence.subprocess,'run',side_effect=AssertionError('live Git transport')):
            replay=self.replay(f,saved)
            restored=producer.build_inputs(leaf,manifest,f.f.base,replay.owner.block,f.reader(replay,'A-LEAF',record_repo=True))
            self.assertEqual(restored,current)
            corrupted=copy.deepcopy(proposal);corrupted['supervisor_receipt']['sha256']='0'*64
            for key,value in ((str(split_path),json.dumps(corrupted).encode()),
                              (str(f.f.root/'claude-ledger.md'),b'corrupt captured owner'),
                              ('task-source:'+f.reference['source'],b'changed captured document'),
                              (git_key,json.dumps(git_changed).encode())):
                with self.subTest(source=key):
                    changed=dict(saved);changed[key]=value
                    broken=self.replay(f,changed)
                    with self.assertRaises(ValueError):
                        producer.build_inputs(leaf,manifest,f.f.base,broken.owner.block,f.reader(broken,'A-LEAF',record_repo=True))

    def test_caller_objective_cannot_shortcut_current_child_provenance(self):
        f=self.fixture();p=f.provider()
        forged=f.e.child['objective']+' Read tasks:child/context.md.'
        with self.assertRaisesRegex(ValueError,'not declared by the verified'):
            sources.validate_row('primary_evidence',f.reference,forged,f.reader(p))
        f.e.child['objective']=forged;f.e.seal(later='no')
        with self.assertRaises(ValueError):
            sources.validate_row('primary_evidence',f.reference,forged,f.reader(f.provider()))

    def test_legacy_root_metadata_uses_only_its_selected_pinned_root_reader(self):
        body=b'Captured root metadata context.\n';pin=sha(body)
        reference=dict(source='tasks:captured.md',sha256=pin)
        root=json.dumps(dict(version='v53',slices=[dict(objective='root objective',
            source_refs=[reference])])).encode()
        calls=[]
        def reader(source,digest):
            calls.append((source,digest))
            return body if source==reference['source'] else root
        primary=VerifiedPrimary(reader,SimpleNamespace(inputs={}),'S1','a'*40)
        with patch.object(sources,'V53_SHA256',sha(root)), \
             patch.object(sources,'read_regular',side_effect=AssertionError('live plan fallback')), \
             patch.object(Path,'read_bytes',side_effect=AssertionError('live bytes read')):
            self.assertEqual(sources.validate_row('primary_evidence',reference,'root objective',primary),body)
            self.assertEqual(calls,[(reference['source'],pin),('tasks:'+sources.V53_FILE,sha(root))])
            with self.assertRaises(ValueError):
                sources.validate_row('primary_evidence',reference,'unverified child objective',primary)
            with patch.object(sources,'V53_SHA256','0'*64):
                with self.assertRaises(ValueError):
                    sources.validate_row('primary_evidence',reference,'root objective',primary)

    def test_legacy_pure_objective_and_supplied_v53_raw_need_no_routes_or_io(self):
        f=self.fixture()
        legacy=SimpleNamespace(inputs={})
        document=VerifiedPrimary(lambda source,digest:f.body,legacy,'LEGACY',f.f.base)
        root=VerifiedPrimary(lambda source,digest:f.f.raw,legacy,'S1',f.f.base)
        root_ref=dict(source='tasks:'+sources.V53_FILE,sha256=f.f.digest)
        with patch.object(sources,'read_regular',side_effect=AssertionError('legacy live fallback')), \
             patch.object(Path,'read_text',side_effect=AssertionError('legacy live text')), \
             patch.object(Path,'read_bytes',side_effect=AssertionError('legacy live bytes')):
            self.assertEqual(sources.validate_row('primary_evidence',f.reference,'Read tasks:child/context.md.',document),f.body)
            self.assertEqual(sources.validate_row('primary_evidence',root_ref,f.f.row['objective'],root),f.f.raw)
            with self.assertRaises(ValueError):
                sources.validate_row('primary_evidence',f.reference,'Unrecorded dynamic objective.',document)
