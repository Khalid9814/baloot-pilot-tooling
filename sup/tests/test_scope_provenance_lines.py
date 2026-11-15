"""Hosted Stage1 raw-string reference scanning; no producer or phase imports."""
import copy
import json
import unittest
from unittest.mock import patch
from sup.tests import test_scope_source_provenance as fixture
from scope_production import provenance
from scope_production.contract import sha


class ScopeProvenanceLines(unittest.TestCase):
    def provider(self):
        f=fixture.SourceProvenance();f.setUp();self.addCleanup(f.doCleanups);return f.p

    def test_url_then_repo_and_pinned_tasks_at_line_start_are_all_captured(self):
        p=self.provider();url=next(iter(p.remote));raw=b'Exact line-scoped task evidence.'
        (p.tasks/'context.md').write_bytes(raw)
        row=dict(acceptance=url+'\nrepo:docs/source.md\ntasks:context.md@'+sha(raw))
        original=copy.deepcopy(row)
        docs=provenance.snapshot(row,p,fixture.BASE)
        repo='https://github.com/Khalid9814/baloot-platform/blob/'+fixture.BASE+'/docs/source.md'
        self.assertEqual(set(docs),{url,repo,'tasks:context.md'})
        self.assertEqual(docs['tasks:context.md']['sha256'],sha(raw));self.assertEqual(row,original)
        self.assertEqual(p.inputs[str(p.tasks/'context.md')],raw)
        (p.tasks/'context.md').write_bytes(raw+b' changed')
        with self.assertRaisesRegex(ValueError,'sha256 mismatch'):provenance.snapshot(row,p,fixture.BASE)

    def test_nested_quoted_url_does_not_corrupt_json_or_consume_following_line(self):
        p=self.provider();url=next(iter(p.remote));raw=b'Quoted line task context.'
        (p.tasks/'quoted.md').write_bytes(raw)
        row=dict(source_refs=[dict(context='Quote "'+url+'"\nrepo:docs/source.md\n"tasks:quoted.md"',
                                  nested=[dict(source='tasks:quoted.md',sha256=sha(raw))])])
        before=json.dumps(row,sort_keys=True)
        docs=provenance.snapshot(row,p,fixture.BASE)
        self.assertIn(url,docs);self.assertIn('tasks:quoted.md',docs)
        self.assertTrue(any(k.endswith('/docs/source.md') for k in docs))
        self.assertEqual(json.dumps(row,sort_keys=True),before)
        row['source_refs'][0]['nested'][0]['sha256']='f'*64
        with self.assertRaisesRegex(ValueError,'sha256 mismatch'):provenance.snapshot(row,p,fixture.BASE)

    def test_file_tokens_after_plain_newline_do_not_depend_on_an_adjacent_url(self):
        p=self.provider();raw=b'Ordinary field task context.';(p.tasks/'context.md').write_bytes(raw)
        row=dict(details='First line\nrepo:docs/source.md\ntasks:context.md@'+sha(raw))
        docs=provenance.snapshot(row,p,fixture.BASE)
        self.assertEqual(len(docs),2);self.assertIn('tasks:context.md',docs)
        self.assertEqual(docs['tasks:context.md']['sha256'],sha(raw))

    def test_quoted_pinned_blob_url_is_not_reinterpreted_at_current_base(self):
        p=self.provider();url='https://github.com/Khalid9814/baloot-platform/blob/'+'c'*40+'/docs/context.md'
        raw=b'Immutable explicitly pinned blob context.';p.remote[url]=raw
        row=dict(acceptance='Quote "'+url+'"\nThen compare its exact source.',
                 acceptance_source_refs=[dict(source=url,sha256=sha(raw))])
        with patch.object(p,'git',side_effect=AssertionError('blob URL became a current-base file')) as git:
            docs=provenance.snapshot(row,p,fixture.BASE)
            self.assertEqual(docs,{url:dict(sha256=sha(raw),text=raw.decode())});git.assert_not_called()
            p.remote[url]=raw+b' changed'
            with self.assertRaisesRegex(ValueError,'sha256 mismatch'):provenance.snapshot(row,p,fixture.BASE)

    def test_output_candidate_and_derived_references_stay_excluded_after_line_split(self):
        p=self.provider();p.files['docs/output.md']=b'Proposed output, not input.'
        row=dict(details='Inputs\nrepo:docs/source.md\nrepo:docs/output.md',expected_files=['docs/output.md'],
                 new_files=['docs/new-output.md'],packet_source='repo:docs/candidate.md',
                 scope_measurement=dict(notes='tasks:unapproved.md'),scope_resolution=dict(notes='repo:docs/derived.md'))
        original=copy.deepcopy(row);docs=provenance.snapshot(row,p,fixture.BASE)
        self.assertEqual(set(docs),{'https://github.com/Khalid9814/baloot-platform/blob/'+fixture.BASE+'/docs/source.md'})
        self.assertEqual(row,original)
        self.assertNotIn('git:'+json.dumps(('show',fixture.BASE+':docs/output.md')),p.inputs)

    def test_url_mapping_keys_do_not_introduce_current_base_file_reads(self):
        p=self.provider();url='https://github.com/Khalid9814/baloot-platform/blob/'+'c'*40+'/docs/context.md'
        row=dict(details={url:'Quoted "context" only',url+'?other':'No file token'})
        with patch.object(p,'git',side_effect=AssertionError('URL mapping key became a file')) as git:
            self.assertEqual(provenance.snapshot(row,p,fixture.BASE),{});git.assert_not_called()
