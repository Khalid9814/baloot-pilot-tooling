"""Current proof parts preserve the exact canonical delta and frozen certificate."""
import copy
import difflib
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from sup.checks import prep_certificate as proof
from sup.checks import verify_prep_extraction as extraction

ROOT=Path(__file__).resolve().parents[2]


class PrepWiringParts(unittest.TestCase):
    def test_bootstrap_pins_match_both_closure_manifests(self):
        for entry, closure in (("prep.sh", "sup/prep/closure.json"),
                ("baloot.sh", "sup/baloot/closure.json")):
            with self.subTest(entry=entry):
                raw=(ROOT/closure).read_bytes()
                pin=re.search(r"hexdigest\(\) != '([0-9a-f]{64})'",(ROOT/entry).read_text()).group(1)
                self.assertEqual(pin,proof.digest(raw))

    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name);self.directory=self.root/'sup/prep';self.directory.mkdir(parents=True)
        self.frozen='old wiring\n';self.current='new wiring\n'
        self.delta=''.join(difflib.unified_diff(self.frozen.splitlines(True),self.current.splitlines(True),
                  fromfile='frozen prep wiring proof',tofile='current prep behavior wiring',n=0)).encode()
        (self.directory/'extraction.json').write_bytes(b'{}\n')
        (self.directory/'wiring.diff').write_text(self.frozen)
        lines=self.delta.splitlines(True);self.raw=[b''.join(lines[:2]),b''.join(lines[2:])]
        self.paths=[self.directory/'behavior-wiring.diff',self.directory/'behavior-wiring-02.diff']
        for path,raw in zip(self.paths,self.raw):path.write_bytes(raw)
        self.row=dict(version=1,base_certificate_sha256=proof.digest(b'{}\n'),
            base_wiring_sha256=proof.digest(self.frozen.encode()),wiring_delta_sha256=proof.digest(self.delta),
            current_wiring_sha256=proof.digest(self.current.encode()),wiring_delta_parts=[
                dict(path=str(path.relative_to(self.root)),sha256=proof.digest(raw)) for path,raw in zip(self.paths,self.raw)])
        self.save()

    def save(self):(self.directory/'behavior-revisions.json').write_text(json.dumps(self.row))

    def verify(self):return proof.verify_wiring(self.root,self.current)

    def test_current_full_certificate_reconstructs_with_exact_ordered_parts(self):
        row=json.loads((ROOT/'sup/prep/behavior-revisions.json').read_bytes())
        parts=[(ROOT/r['path']).read_bytes() for r in row['wiring_delta_parts']]
        raw=b''.join(parts)
        self.assertEqual(proof.digest(raw),row['wiring_delta_sha256'])
        self.assertEqual(raw,proof.wiring_delta(ROOT,row).encode())
        canonical=extraction.wiring_diff(ROOT)
        self.assertEqual(raw,''.join(difflib.unified_diff((ROOT/'sup/prep/wiring.diff').read_text().splitlines(True),
            canonical.splitlines(True),fromfile='frozen prep wiring proof',tofile='current prep behavior wiring',n=0)).encode())
        self.assertTrue(all(len(x.splitlines())<=600 and len(x)<=256*1024 for x in parts))
        self.assertEqual(extraction.verify(ROOT)['wiring'],'PASS')

    def test_valid_parts_and_legacy_single_file_use_the_same_canonical_delta(self):
        self.assertIsNone(self.verify())
        self.row.pop('wiring_delta_parts');self.paths[0].write_bytes(self.delta);self.paths[1].unlink();self.save()
        self.assertIsNone(self.verify())
        self.assertEqual(proof.wiring_delta(self.root,self.row).encode(),self.delta)

    def test_missing_empty_null_and_unbounded_inventory_refuse(self):
        valid=copy.deepcopy(self.row['wiring_delta_parts'])
        for bad in (None,[],{},valid[:1],valid*5):
            with self.subTest(bad=bad):
                self.row['wiring_delta_parts']=bad;self.save()
                with self.assertRaisesRegex(ValueError,'inventory'):self.verify()

    def test_duplicate_reordered_traversal_and_skipped_names_refuse(self):
        valid=copy.deepcopy(self.row['wiring_delta_parts'])
        cases=[list(reversed(valid)),[valid[0],valid[0]]]
        for name in ('../outside.diff','sup/prep/../behavior-wiring-02.diff',
                     '/tmp/behavior-wiring-02.diff','sup/prep/behavior-wiring-03.diff','sup/prep/other.diff'):
            other=copy.deepcopy(valid);other[1]['path']=name;cases.append(other)
        for bad in cases:
            with self.subTest(bad=bad):
                self.row['wiring_delta_parts']=bad;self.save()
                with self.assertRaisesRegex(ValueError,'canonical'):self.verify()

    def test_closed_record_schema_and_exact_lowercase_hash_are_required(self):
        valid=copy.deepcopy(self.row['wiring_delta_parts'])
        for bad in (dict(valid[1],trusted=True),dict(path=valid[1]['path']),None,
                    dict(valid[1],sha256='A'*64),dict(valid[1],sha256=1)):
            with self.subTest(bad=bad):
                self.row['wiring_delta_parts']=[valid[0],bad];self.save()
                with self.assertRaisesRegex(ValueError,'canonical'):self.verify()

    def test_missing_part_and_final_symlink_are_not_followed(self):
        self.paths[1].unlink()
        with self.assertRaises(FileNotFoundError):self.verify()
        outside=self.root/'outside';outside.write_bytes(self.raw[1]);self.paths[1].symlink_to(outside)
        with self.assertRaises(OSError):self.verify()
        self.assertEqual(outside.read_bytes(),self.raw[1])

    def test_symlink_directory_and_nonregular_parts_refuse(self):
        self.paths[1].unlink();self.paths[1].mkdir()
        with self.assertRaises((ValueError,OSError)):self.verify()
        self.paths[1].rmdir();os.mkfifo(self.paths[1])
        with self.assertRaisesRegex(ValueError,'bounded'):self.verify()
        self.paths[1].unlink();self.paths[1].write_bytes(self.raw[1])
        saved=self.root/'kept';self.directory.rename(saved);self.directory.symlink_to(saved,target_is_directory=True)
        with self.assertRaises(OSError):self.verify()
        self.assertEqual((saved/'behavior-wiring-02.diff').read_bytes(),self.raw[1])

    def test_each_part_is_bounded_before_hash_or_canonical_acceptance(self):
        for raw in (b'x'*(256*1024+1),b'\n'*601):
            with self.subTest(size=len(raw)):
                self.paths[1].write_bytes(raw)
                self.row['wiring_delta_parts'][1]['sha256']=proof.digest(raw);self.save()
                with self.assertRaisesRegex(ValueError,'bounded|oversized'):self.verify()

    def test_tamper_or_rebound_part_hash_cannot_waive_canonical_bytes(self):
        self.paths[1].write_bytes(self.raw[1]+b'+forged\n')
        with self.assertRaisesRegex(ValueError,'hash mismatch'):self.verify()
        self.row['wiring_delta_parts'][1]['sha256']=proof.digest(self.paths[1].read_bytes());self.save()
        with self.assertRaisesRegex(ValueError,'wiring mismatch'):self.verify()

    def test_whole_delta_current_and_frozen_proof_hashes_remain_required(self):
        original=copy.deepcopy(self.row)
        for key in ('wiring_delta_sha256','current_wiring_sha256','base_certificate_sha256','base_wiring_sha256'):
            with self.subTest(key=key):
                self.row=copy.deepcopy(original);self.row[key]='0'*64;self.save()
                with self.assertRaisesRegex(ValueError,'wiring mismatch|frozen prep proof changed'):self.verify()
