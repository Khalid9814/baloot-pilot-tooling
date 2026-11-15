"""Hosted stage-1 reference/pin checks; no scope producer or proof API required."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from scope_production import contract as c,provenance
from sup.tests.scope_contract_fixture import Provider,BASE,SHAPES
from agreement_producer_parts.source_routes import KEY
import agreement_sources


class SourceProvenance(unittest.TestCase):
    def setUp(self):
        from sup.tests.scope_git_test_support import install
        install(self)
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.p=Provider(Path(temp.name))

    def test_explicit_historical_comment_refs_are_required_and_not_authority(self):
        for shape,number in ((SHAPES[1],6558982821),(SHAPES[2],6615889262)):
            url='https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-'+str(number)
            with self.subTest(number=number):
                docs=provenance.snapshot(shape,self.p,BASE)
                self.assertIn(url,docs)
                descriptor=provenance.descriptors(docs)
                self.assertIn(dict(source=url,sha256=c.sha(self.p.remote[url])),descriptor)
                self.assertNotIn(self.p.remote[url].decode(),json.dumps(descriptor))
                raw=self.p.remote.pop(url)
                with self.assertRaisesRegex(ValueError,'reference missing'):
                    provenance.snapshot(shape,self.p,BASE)
                self.p.remote[url]=raw
        self.assertFalse((self.p.state/'plan-scopes').exists())

    def test_foreign_repository_ref_is_not_silently_reinterpreted(self):
        with self.assertRaisesRegex(ValueError,'unsupported repository'):
            provenance.references(dict(objective='Read https://github.com/other/repo/issues/1#issuecomment-10'))

    def test_exact_blob_reference_is_not_also_read_at_current_base(self):
        url='https://github.com/Khalid9814/baloot-platform/blob/'+'c'*40+'/docs/context.md'
        self.p.remote[url]=b'Context at the explicitly cited commit.'
        with patch.object(self.p,'git',side_effect=AssertionError('reinterpreted blob path')):
            docs=provenance.snapshot(dict(objective='Read '+url),self.p,BASE)
        self.assertEqual(set(docs),{url})

    def test_selected_tasks_are_recorded_and_existing_source_pin_is_enforced(self):
        raw=b'Exact selected task context.\n';path=self.p.tasks/'context.md';path.write_bytes(raw)
        reference=dict(source='tasks:context.md',sha256=c.sha(raw))
        row=dict(objective='Explain implementation',source_refs=[reference])
        wrong=self.p.tasks.parent/'wrong';wrong.mkdir();(wrong/'context.md').write_text('unapproved default')
        with patch.object(agreement_sources,'TASKS',wrong):
            docs=provenance.snapshot(row,self.p,BASE)
        self.assertEqual(docs[reference['source']]['sha256'],reference['sha256'])
        self.assertEqual(self.p.inputs[str(path)],raw)
        self.assertEqual(self.p.inputs['task-source:'+reference['source']],raw)
        path.write_text('changed source')
        with self.assertRaisesRegex(ValueError,'sha256 mismatch'):
            provenance.snapshot(row,self.p,BASE)
        self.assertNotIn(str(wrong/'context.md'),self.p.inputs)

    def test_absent_route_or_symlink_task_has_no_live_default_fallback(self):
        target=self.p.tasks.parent/'outside.md';target.write_bytes(b'outside task tree')
        path=self.p.tasks/'context.md';path.symlink_to(target)
        row=dict(objective='Read tasks:context.md')
        with self.assertRaises(OSError):provenance.snapshot(row,self.p,BASE)
        path.unlink();path.write_bytes(b'context')
        del self.p.inputs[KEY]
        with patch.object(agreement_sources,'read_regular',side_effect=AssertionError('default fallback')):
            with self.assertRaises(KeyError):provenance.snapshot(row,self.p,BASE)

    def test_snapshot_replay_uses_recorded_selected_sources_after_file_removal(self):
        path=self.p.tasks/'context.md';raw=b'Captured context\n';path.write_bytes(raw)
        row=dict(objective='Read tasks:context.md',notes='Read docs/source.md')
        expected=provenance.snapshot(row,self.p,BASE);saved=dict(self.p.inputs);path.unlink()
        def git(*args):return SimpleNamespace(**json.loads(saved['git:'+json.dumps(args)]))
        replay=SimpleNamespace(inputs=dict(saved),file=lambda path:saved[str(path)],git=git,
            _task_source_reader=lambda source:saved[str(self.p.tasks/agreement_sources.tasks_path(source))],
            read=lambda url:saved[url],task_document=lambda source,digest:agreement_sources.verified(saved['task-source:'+source],digest))
        with patch.object(Path,'read_bytes',side_effect=AssertionError('live source read')), \
             patch.object(agreement_sources,'read_regular',side_effect=AssertionError('live regular source')):
            self.assertEqual(provenance.snapshot(row,replay,BASE),expected)
            tampered=dict(saved);tampered['task-source:tasks:context.md']=b'wrong captured bytes'
            replay.task_document=lambda source,digest:agreement_sources.verified(tampered['task-source:'+source],digest)
            with self.assertRaisesRegex(ValueError,'sha256 mismatch'):
                provenance.snapshot(row,replay,BASE)

    def test_required_source_bytes_and_total_budget_are_bounded(self):
        url=provenance.references(SHAPES[2])[0]
        for raw in (b'',b'x'*5):
            self.p.remote[url]=raw
            with patch.object(provenance,'MAX_SOURCE_BYTES',4),self.assertRaisesRegex(ValueError,'source budget'):
                provenance.snapshot(SHAPES[2],self.p,BASE)
        self.p.remote[url]=b'four'
        with patch.object(provenance,'MAX_TOTAL_BYTES',3),self.assertRaisesRegex(ValueError,'source budget'):
            provenance.snapshot(SHAPES[2],self.p,BASE)

    def test_output_paths_and_derived_overlay_references_cannot_add_sources(self):
        row=dict(objective='No explicit input reference',expected_files=['docs/output.md'],
                 scope_measurement=dict(source='tasks:invented.md'),scope_resolution=dict(source='tasks:other.md'))
        self.assertEqual(provenance.snapshot(row,self.p,BASE),{})
        with self.assertRaisesRegex(ValueError,'omitted/changed'):
            provenance.verify(row,dict(base=BASE,primary_sources=[dict(source='tasks:invented.md',sha256='0'*64)]),self.p)


if __name__=='__main__':unittest.main()
