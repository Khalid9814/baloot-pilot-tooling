"""Hosted PR68 regressions: exact source identities and code-bound capture."""
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from sup.tests import test_scope_source_provenance as unit_fixture
from sup.tests import test_issue02_input_context as context_fixture
from scope_production import provenance
from scope_production.contract import sha
from agreement_producer_parts import input_context, source_routes
from plan_evidence import Provider
from plan_audit import Replay
import agreement_sources as sources


class ProvenanceReview(unittest.TestCase):
    def unit(self):
        f=unit_fixture.SourceProvenance();f.setUp();self.addCleanup(f.doCleanups)
        return f.p

    def bound(self):
        f=context_fixture.CurrentInputContext();f.setUp();self.addCleanup(f.doCleanups)
        p=input_context.bind(Provider(f.f.plan,f.e.state,f.f.root,merged=[],open_prs=[]),f.f.root)
        return f,p

    def test_markdown_and_single_quotes_keep_exact_comment_and_blob_urls(self):
        p=self.unit();comment=next(iter(p.remote))
        blob='https://github.com/Khalid9814/baloot-platform/blob/'+'c'*40+'/docs/context.md'
        p.remote[blob]=b'Exact immutable blob.'
        for quote in ('`',"'",'"'):
            for url in (comment,blob):
                with self.subTest(quote=quote,url=url),patch.object(p,'git',side_effect=AssertionError('URL reinterpreted')):
                    row=dict(acceptance=quote+url+quote)
                    self.assertEqual(provenance.references(row),[url])
                    self.assertEqual(provenance.snapshot(row,p,unit_fixture.BASE),
                                     {url:dict(sha256=sha(p.remote[url]),text=p.remote[url].decode())})
        self.assertNotIn(comment+'`',p.inputs)

    def test_conflicting_task_identities_reject_before_capture_for_both_aliases(self):
        p=self.unit();raw=b'First approved context.'
        (p.tasks/'a.md').write_bytes(raw);(p.tasks/'b.md').write_bytes(b'Other context.')
        for first in ('tasks:a.md','codex-tasks/a.md'):
            for second in ('tasks:b.md','codex-tasks/b.md'):
                with self.subTest(first=first,second=second):
                    row=dict(source_refs=[dict(source=first,evidence_url=second,sha256=sha(raw))])
                    before=dict(p.inputs)
                    with patch.object(p,'_task_source_reader',side_effect=AssertionError('read before conflict check')):
                        with self.assertRaisesRegex(ValueError,'conflicting scope source identities'):
                            provenance.snapshot(row,p,unit_fixture.BASE)
                    self.assertEqual(p.inputs,before)

    def test_equivalent_task_aliases_keep_explicit_pin_and_refuse_changed_bytes(self):
        p=self.unit();raw=b'Approved pinned context.';path=p.tasks/'a.md';path.write_bytes(raw)
        row=dict(source_refs=[dict(source='tasks:a.md',evidence_url='codex-tasks/a.md',sha256=sha(raw))])
        self.assertEqual(provenance.snapshot(row,p,unit_fixture.BASE)['tasks:a.md']['sha256'],sha(raw))
        path.write_bytes(raw+b' changed')
        with self.assertRaisesRegex(ValueError,'sha256 mismatch'):provenance.snapshot(row,p,unit_fixture.BASE)
        row['source_refs'][0]['evidence_sha256']='f'*64
        with self.assertRaisesRegex(ValueError,'conflicting scope source pins'):provenance.snapshot(row,p,unit_fixture.BASE)

    def test_structured_inline_task_pins_conflict_before_read_and_preserve_equivalent_aliases(self):
        p=self.unit();raw=b'Inline task source.';(p.tasks/'a.md').write_bytes(raw)
        for prefix in ('tasks:','codex-tasks/'):
            inline=prefix+'a.md@'+sha(raw)
            row=dict(source_refs=[dict(source=inline,evidence_url='tasks:a.md',sha256=sha(raw))])
            with self.subTest(prefix=prefix):
                self.assertEqual(provenance.snapshot(row,p,unit_fixture.BASE)['tasks:a.md']['sha256'],sha(raw))
                row['source_refs'][0]['sha256']='f'*64
                before=dict(p.inputs)
                with patch.object(p,'_task_source_reader',side_effect=AssertionError('read before inline conflict')):
                    with self.assertRaisesRegex(ValueError,'conflicting scope source pins'):
                        provenance.snapshot(row,p,unit_fixture.BASE)
                self.assertEqual(p.inputs,before)
                row['source_refs'][0].update(sha256=sha(raw),evidence_url='codex-tasks/b.md@'+sha(raw))
                with self.assertRaisesRegex(ValueError,'conflicting scope source identities'):
                    provenance.snapshot(row,p,unit_fixture.BASE)
        row=dict(notes='Read tasks:a.md@'+sha(raw))
        self.assertEqual(provenance.snapshot(row,p,unit_fixture.BASE)['tasks:a.md']['sha256'],sha(raw))

    def test_repo_inline_pins_are_enforced_and_structured_conflicts_precede_git_reads(self):
        p=self.unit();raw=p.files['docs/source.md'];inline='repo:docs/source.md@'+sha(raw)
        for row in (dict(notes=inline),dict(details=dict(source=inline,evidence_url='repo:docs/source.md',sha256=sha(raw))),
                    dict(details=dict(source='docs/source.md@'+sha(raw),sha256=sha(raw)))):
            with self.subTest(row=row):
                docs=provenance.snapshot(row,p,unit_fixture.BASE)
                self.assertEqual(next(iter(docs.values()))['sha256'],sha(raw))
                p.files['docs/source.md']=raw+b' changed'
                with self.assertRaisesRegex(ValueError,'sha256 mismatch'):provenance.snapshot(row,p,unit_fixture.BASE)
                p.files['docs/source.md']=raw
        for pin in ('f'*64,'bad'):
            row=dict(source_refs=[dict(source=inline,sha256=pin)])
            with patch.object(p,'git',side_effect=AssertionError('Git before pin validation')):
                with self.assertRaisesRegex(ValueError,'scope source pin'):provenance.snapshot(row,p,unit_fixture.BASE)
        row=dict(source_refs=[dict(source=inline,evidence_url='repo:docs/other.md@'+sha(raw))])
        with patch.object(p,'git',side_effect=AssertionError('Git before identity validation')):
            with self.assertRaisesRegex(ValueError,'conflicting scope source identities'):
                provenance.snapshot(row,p,unit_fixture.BASE)

    def test_literal_at_filename_keeps_explicit_pins_and_real_sha_suffix(self):
        p=self.unit();raw=b'Literal at-name task context.';name='email@team.md'
        path=p.tasks/name;path.write_bytes(raw)
        # A separately cited prefix must not reinterpret the literal filename.
        (p.tasks/'email').write_bytes(b'Another explicitly named source.')
        for identity in ('tasks:'+name,'codex-tasks/'+name,'tasks:'+name+'@'+sha(raw)):
            row=dict(details=[dict(source=identity,sha256=sha(raw)),'tasks:email'])
            with self.subTest(identity=identity):
                docs=provenance.snapshot(row,p,unit_fixture.BASE)
                self.assertEqual(docs['tasks:'+name]['sha256'],sha(raw))
                self.assertIn('tasks:email',docs)
                path.write_bytes(raw+b' changed')
                with self.assertRaisesRegex(ValueError,'sha256 mismatch'):
                    provenance.snapshot(row,p,unit_fixture.BASE)
                path.write_bytes(raw)
                row['details'][0]['sha256']='invalid'
                with self.assertRaisesRegex(ValueError,'invalid scope source pin'):
                    provenance.snapshot(row,p,unit_fixture.BASE)
        p.files['docs/email@team.md']=raw
        row=dict(details=dict(source='repo:docs/email@team.md',evidence_sha256=sha(raw)),notes='repo:docs/source.md')
        docs=provenance.snapshot(row,p,unit_fixture.BASE)
        self.assertEqual(docs['https://github.com/Khalid9814/baloot-platform/blob/'+unit_fixture.BASE+'/docs/email@team.md']['sha256'],sha(raw))
        p.files['docs/email@team.md']=raw+b' changed'
        with self.assertRaisesRegex(ValueError,'sha256 mismatch'):provenance.snapshot(row,p,unit_fixture.BASE)

    def test_real_bound_provider_refuses_parent_symlink_without_capture(self):
        f,p=self.bound();directory=tempfile.TemporaryDirectory();self.addCleanup(directory.cleanup)
        outside=Path(directory.name)
        raw=b'Must never enter task inputs.';(outside/'evidence.md').write_bytes(raw)
        parent=f.f.root/'linked';parent.symlink_to(outside,target_is_directory=True)
        before=dict(p.inputs)
        with patch.object(p,'file',side_effect=AssertionError('unsafe generic file read')):
            with self.assertRaises(OSError):
                provenance.snapshot(dict(details='tasks:linked/evidence.md'),p,unit_fixture.BASE)
        self.assertEqual(p.inputs,before)
        self.assertNotIn(str(parent/'evidence.md'),p.inputs)
        self.assertNotIn('task-source:tasks:linked/evidence.md',p.inputs)

    def test_bound_capture_never_reopens_validated_bytes_through_generic_file(self):
        f,p=self.bound();raw=b'Selected regular context.';path=f.f.root/'context.md';path.write_bytes(raw)
        with patch.object(p,'file',side_effect=AssertionError('generic reopen after validation')):
            docs=provenance.snapshot(dict(notes='tasks:context.md'),p,unit_fixture.BASE)
        self.assertEqual(docs['tasks:context.md']['sha256'],sha(raw))
        self.assertEqual(p.inputs[str(path)],raw)
        self.assertEqual(p.inputs['task-source:tasks:context.md'],raw)

    def test_real_replay_uses_selected_snapshots_without_live_files_and_rejects_tamper(self):
        f,p=self.bound();path=f.f.root/'context.md';raw=b'Replay selected context.';path.write_bytes(raw)
        row=dict(acceptance_source_refs=[dict(source='tasks:context.md',sha256=sha(raw))])
        expected=provenance.snapshot(row,p,unit_fixture.BASE)
        saved=dict(p.inputs,plan=f.f.raw,merged=b'[]',open=b'[]');path.unlink()
        def replay(data):
            return Replay(SimpleNamespace(items=data,read=data.__getitem__),
                          dict(state=str(f.e.state),repo=str(f.f.root)))
        with patch.object(sources,'read_regular',side_effect=AssertionError('live regular read in Replay')), \
             patch.object(Path,'read_bytes',side_effect=AssertionError('live bytes in Replay')), \
             patch.object(Path,'read_text',side_effect=AssertionError('live text in Replay')):
            restored=replay(saved)
            self.assertEqual(provenance.snapshot(row,restored,unit_fixture.BASE),expected)
            self.assertEqual(restored.inputs[str(path)],raw)
            for key in (str(path),'task-source:tasks:context.md'):
                tampered=dict(saved);tampered[key]=b'Changed snapshot.'
                with self.subTest(key=key),self.assertRaisesRegex(ValueError,'sha256 mismatch'):
                    provenance.snapshot(row,replay(tampered),unit_fixture.BASE)
            missing=dict(saved);del missing['task-source:tasks:context.md']
            with self.assertRaises(KeyError):provenance.snapshot(row,replay(missing),unit_fixture.BASE)

    def test_serialized_context_cannot_create_capture_capability(self):
        p=SimpleNamespace(inputs={source_routes.KEY:json.dumps(dict(tasks='/untrusted',capture=True)).encode()})
        with self.assertRaisesRegex(ValueError,'bound capture reader'):
            provenance.snapshot(dict(notes='tasks:a.md'),p,unit_fixture.BASE)


if __name__=='__main__':unittest.main()
