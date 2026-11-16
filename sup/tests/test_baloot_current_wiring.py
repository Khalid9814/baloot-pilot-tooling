"""Full static extraction verifier accepts only the explicit external gate delta."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from sup.checks.baloot_wiring_revision import ENTRY_HISTORY, CLOSURE_HISTORY
from sup.checks.verify_baloot_extraction import verify

ROOT=Path(__file__).resolve().parents[2]


class CurrentBalootWiring(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        shutil.copytree(ROOT/'sup/baloot',self.root/'sup/baloot')
        closure=json.loads((ROOT/'sup/baloot/closure.json').read_bytes())
        for name in ['baloot.sh',*closure['files']]:
            dest=self.root/name;dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(ROOT/name,dest)
        self.sidecar=self.root/'sup/baloot/current-wiring.json'

    def row(self):return json.loads(self.sidecar.read_bytes())

    def save_row(self,row):self.sidecar.write_text(json.dumps(row,indent=2)+'\n')

    def repin_current(self):
        """An updated claimed hash is insufficient to authorize a larger delta."""
        row=self.row();path=self.root/'sup/baloot/closure.json'
        new=hashlib.sha256(path.read_bytes()).hexdigest()
        entry=self.root/'baloot.sh'
        entry.write_bytes(entry.read_bytes().replace(row['current_closure_sha256'].encode(),new.encode(),1))
        row['current_closure_sha256']=new
        row['current_entry_sha256']=hashlib.sha256(entry.read_bytes()).hexdigest()
        self.save_row(row)

    def test_real_full_verifier_reconstructs_original_with_explicit_current_gate(self):
        certificate=json.loads((self.root/'sup/baloot/extraction.json').read_bytes())
        result=verify(self.root)
        self.assertEqual(result['reconstruction'],'PASS')
        self.assertEqual(result['modules'],12)
        self.assertEqual(result['parent_blob'],certificate['parent_blob'])
        self.assertEqual(hashlib.sha256((self.root/ENTRY_HISTORY).read_bytes()).hexdigest(),certificate['entry_sha256'])
        self.assertEqual(hashlib.sha256((self.root/CLOSURE_HISTORY).read_bytes()).hexdigest(),certificate['closure_sha256'])

    def test_original_certificate_bytes_cannot_be_resealed_by_current_entry_pins(self):
        path=self.root/'sup/baloot/extraction.json';path.write_bytes(path.read_bytes()+b'\n')
        self.repin_current()
        with self.assertRaisesRegex(ValueError,'original baloot certificate changed'):verify(self.root)

    def test_historical_entry_or_closure_tamper_is_rejected(self):
        for name in (ENTRY_HISTORY,CLOSURE_HISTORY):
            with self.subTest(history=name):
                path=self.root/name;raw=path.read_bytes()
                try:
                    path.write_bytes(raw+b'\n')
                    with self.assertRaisesRegex(ValueError,'original baloot wiring history changed'):verify(self.root)
                finally:path.write_bytes(raw)

    def test_repinning_an_extra_entry_edit_does_not_authorize_it(self):
        path=self.root/'baloot.sh';path.write_bytes(path.read_bytes()+b'\n# unrelated entry edit\n')
        self.repin_current()
        with self.assertRaisesRegex(ValueError,'beyond the unique closure pin'):verify(self.root)

    def test_updated_extra_member_hash_cannot_expand_the_declared_closure_delta(self):
        name='threads.sh';path=self.root/name;path.write_bytes(path.read_bytes()+b'\n# unrelated member\n')
        closure=self.root/'sup/baloot/closure.json';row=json.loads(closure.read_bytes())
        row['files'][name]=hashlib.sha256(path.read_bytes()).hexdigest()
        closure.write_text(json.dumps(row,indent=2)+'\n');self.repin_current()
        with self.assertRaisesRegex(ValueError,'beyond the external gate revision'):verify(self.root)

    def test_updated_source_wiring_is_not_part_of_the_gate_hash_revision(self):
        path=self.root/'sup/baloot/closure.json';row=json.loads(path.read_bytes())
        row['source_wiring']['gate-summary.sh'].append(['old-unrelated','new-unrelated'])
        path.write_text(json.dumps(row,indent=2)+'\n');self.repin_current()
        with self.assertRaisesRegex(ValueError,'beyond the external gate revision'):verify(self.root)

    def test_resource_lifetime_fix_requires_the_exact_historical_descriptor_edits(self):
        result=verify(self.root)
        self.assertEqual(result['reconstruction'],'PASS')
        path=self.root/'sup/resource-lifetime.sh';path.write_bytes(path.read_bytes()+b'\n# unreviewed change\n')
        closure=self.root/'sup/baloot/closure.json';manifest=json.loads(closure.read_bytes())
        manifest['files']['sup/resource-lifetime.sh']=hashlib.sha256(path.read_bytes()).hexdigest()
        closure.write_text(json.dumps(manifest,indent=2)+'\n');self.repin_current()
        with self.assertRaisesRegex(ValueError,'resource-lifetime changed beyond the exact descriptor fix'):
            verify(self.root)

    def test_missing_unknown_or_malformed_sidecar_cannot_opt_out(self):
        original=self.sidecar.read_bytes()
        try:
            self.sidecar.unlink()
            with self.assertRaisesRegex(ValueError,'unreviewed extraction wiring'):verify(self.root)
        finally:self.sidecar.write_bytes(original)
        for change in (dict(schema='unrecognized'),dict(extra=True)):
            with self.subTest(change=change):
                row=json.loads(original);row.update(change);self.save_row(row)
                with self.assertRaisesRegex(ValueError,'revision schema'):verify(self.root)
        self.sidecar.write_text('{broken')
        with self.assertRaises(json.JSONDecodeError):verify(self.root)

    def test_foreign_external_revision_cannot_authorize_another_path(self):
        row=self.row();row['external_revision']['path']='threads.sh';self.save_row(row)
        with self.assertRaisesRegex(ValueError,'only the declared external gate'):verify(self.root)

    def test_gate_bytes_and_original_module_behavior_checks_remain_mandatory(self):
        path=self.root/'gate-summary.sh';original=path.read_bytes()
        path.write_bytes(original+b'\n# unreviewed gate edit\n')
        with self.assertRaisesRegex(ValueError,'changed baloot closure member'):verify(self.root)
        path.write_bytes(original)
        revision=self.root/'sup/baloot/mutation-revision.json'
        revision.write_bytes(revision.read_bytes()+b'\n')
        with self.assertRaisesRegex(ValueError,'unreviewed baloot behavior revision'):verify(self.root)
