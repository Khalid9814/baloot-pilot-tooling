"""Hosted Stage1 source references/pins; no future phase/producer imports."""
import unittest
from sup.tests import test_scope_source_provenance as unit_fixture
from scope_production import provenance
from scope_production.contract import sha


class DeclaredScopeSources(unittest.TestCase):
    def unit(self):
        f=unit_fixture.SourceProvenance();f.setUp();self.addCleanup(f.doCleanups);return f.p


    def test_acceptance_and_both_reference_fields_include_explicit_github_sources(self):
        p=self.unit();url=next(iter(p.remote));raw=p.remote[url]
        for key,value in [('acceptance','Prove '+url),('source_refs',[dict(source=url,sha256=sha(raw))]),
                          ('acceptance_source_refs',[dict(evidence_url=url,evidence_sha256=sha(raw))])]:
            with self.subTest(field=key):
                docs=provenance.snapshot(dict(objective='Measure accepted source',**{key:value}),p,unit_fixture.BASE)
                self.assertEqual(docs[url],dict(sha256=sha(raw),text=raw.decode()))
        self.assertIn(url,p.inputs)


    def test_declared_url_pin_refuses_changed_bytes_malformed_and_conflicting_pins(self):
        p=self.unit();url=next(iter(p.remote));raw=p.remote[url]
        row=dict(source_refs=[dict(source=url,sha256=sha(raw))])
        p.remote[url]=raw+b' changed'
        with self.assertRaisesRegex(ValueError,'sha256 mismatch'):provenance.snapshot(row,p,unit_fixture.BASE)
        p.remote[url]=raw
        for refs,message in [([dict(source=url,sha256='bad')],'invalid scope source pin'),
                ([dict(source=url,sha256=sha(raw)),dict(evidence_url=url,evidence_sha256='f'*64)],'conflicting scope source pins')]:
            with self.subTest(refs=refs),self.assertRaisesRegex(ValueError,message):
                provenance.snapshot(dict(acceptance_source_refs=refs),p,unit_fixture.BASE)


    def test_all_new_fields_reject_foreign_repository_and_ignore_outputs_derived_metadata(self):
        p=self.unit();foreign='https://github.com/other/repo/issues/2#issuecomment-3'
        for key in ('acceptance','source_refs','acceptance_source_refs'):
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,'unsupported repository'):
                provenance.snapshot({key:[dict(source=foreign)]},p,unit_fixture.BASE)
        row=dict(expected_files=[foreign],new_files=[foreign],packet_source=foreign,
                 scope_measurement=dict(source=foreign),scope_resolution=dict(source=foreign),mini_replan=dict(source=foreign))
        self.assertEqual(provenance.snapshot(row,p,unit_fixture.BASE),{})
        self.assertEqual(provenance.snapshot(dict(objective='No references',expected_files=None),p,unit_fixture.BASE),{})


    def test_structured_repository_source_pin_cannot_be_silently_replaced(self):
        p=self.unit();raw=p.files['docs/source.md']
        row=dict(acceptance_source_refs=[dict(source='repo:docs/source.md',sha256=sha(raw))])
        docs=provenance.snapshot(row,p,unit_fixture.BASE)
        self.assertIn(sha(raw),[r['sha256'] for r in docs.values()])
        row['acceptance_source_refs'][0]['sha256']='f'*64
        with self.assertRaisesRegex(ValueError,'sha256 mismatch'):provenance.snapshot(row,p,unit_fixture.BASE)


    def test_generic_approved_fields_keep_existing_file_citations_and_declared_pins(self):
        p=self.unit();raw=b'Established generic field task context.\n'
        (p.tasks/'extra-context.md').write_bytes(raw)
        for field in ('details','verification','context'):
            row={field:dict(source='tasks:extra-context.md',sha256=sha(raw))}
            with self.subTest(field=field):
                docs=provenance.snapshot(row,p,unit_fixture.BASE)
                self.assertEqual(docs['tasks:extra-context.md']['sha256'],sha(raw))
                row[field]['sha256']='f'*64
                with self.assertRaisesRegex(ValueError,'sha256 mismatch'):provenance.snapshot(row,p,unit_fixture.BASE)
        repo=p.files['docs/source.md']
        docs=provenance.snapshot(dict(details=dict(source='repo:docs/source.md',sha256=sha(repo))),p,unit_fixture.BASE)
        self.assertIn(sha(repo),[r['sha256'] for r in docs.values()])


    def test_structured_source_and_evidence_identity_must_agree_before_repinning(self):
        p=self.unit();first,second=list(p.remote)[:2];raw=p.remote[first]
        row=dict(source_refs=[dict(source=first,evidence_url=first,sha256=sha(raw))])
        self.assertEqual(provenance.snapshot(row,p,unit_fixture.BASE)[first]['sha256'],sha(raw))
        row['source_refs'][0]['evidence_url']=second
        with self.assertRaisesRegex(ValueError,'conflicting scope source identities'):
            provenance.snapshot(row,p,unit_fixture.BASE)
