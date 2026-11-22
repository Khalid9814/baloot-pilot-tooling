"""A prep behavior update cannot rewrite the immutable extraction certificate."""
import difflib
import json
from pathlib import Path
import tempfile
import unittest
from sup.checks.prep_certificate import certificate, digest, verify_wiring


class PrepRevisions(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.domain=self.root/'sup/prep';self.domain.mkdir(parents=True)
        self.original=dict(entry_sha256='old-entry',closure_sha256='old-closure',
                           ranges=[dict(path='stage.sh')],behavior_revisions=[])
        self.raw=(json.dumps(self.original)+'\n').encode()
        (self.domain/'extraction.json').write_bytes(self.raw)
        (self.domain/'wiring.diff').write_text('frozen wiring proof\n')
        self.current='frozen wiring proof\nexplicit new behavior\n'
        delta=''.join(difflib.unified_diff(['frozen wiring proof\n'],self.current.splitlines(True),
                    fromfile='frozen prep wiring proof',tofile='current prep behavior wiring',n=0))
        (self.domain/'behavior-wiring.diff').write_text(delta)
        self.revision=dict(version=1,base_certificate_sha256=digest(self.raw),
                           base_wiring_sha256=digest((self.domain/'wiring.diff').read_bytes()),
                           entry_sha256='new-entry',closure_sha256='new-closure',
                           current_wiring_sha256=digest(self.current.encode()),wiring_delta_sha256=digest(delta.encode()),
                           behavior_revisions=[dict(path='stage.sh',historical_path='history/stage.before',
                                                    historical_sha256='old-stage',current_sha256='new-stage',
                                                    reason='Explicit reviewed behavior repair.')])
        self.save()

    def save(self):
        (self.domain/'behavior-revisions.json').write_text(json.dumps(self.revision))

    def test_small_revision_retains_original_certificate_and_exact_delta(self):
        effective=certificate(self.root)
        self.assertEqual(effective['entry_sha256'],'new-entry')
        self.assertEqual(effective['ranges'],self.original['ranges'])
        self.assertEqual((self.domain/'extraction.json').read_bytes(),self.raw)
        verify_wiring(self.root,self.current)

    def test_changed_original_or_unrecorded_delta_is_rejected(self):
        (self.domain/'extraction.json').write_bytes(self.raw+b' ')
        with self.assertRaisesRegex(ValueError,'frozen prep proof changed'):certificate(self.root)
        (self.domain/'extraction.json').write_bytes(self.raw)
        with self.assertRaisesRegex(ValueError,'wiring mismatch'):verify_wiring(self.root,self.current+'tamper\n')

    def test_unknown_duplicate_and_unexplained_stage_are_rejected(self):
        row=self.revision['behavior_revisions'][0]
        for changed in [{**row,'path':'not-extracted.sh'},{**row,'reason':''}]:
            self.revision['behavior_revisions']=[changed];self.save()
            with self.assertRaises(ValueError):certificate(self.root)
        self.revision['behavior_revisions']=[row,row];self.save()
        with self.assertRaises(ValueError):certificate(self.root)

    def test_revision_cannot_replace_an_existing_historical_proof(self):
        self.original['behavior_revisions']=[{**self.revision['behavior_revisions'][0],
                                              'historical_sha256':'real-old-stage'}]
        raw=json.dumps(self.original).encode();(self.domain/'extraction.json').write_bytes(raw)
        self.revision['base_certificate_sha256']=digest(raw);self.save()
        with self.assertRaisesRegex(ValueError,'changed historical'):certificate(self.root)

    def test_current_prep_reseal_retains_superseded_entry_and_closure_hashes(self):
        current=json.loads((Path(__file__).resolve().parents[2]/'sup/prep/behavior-revisions.json').read_bytes())
        # These are the exact entry and closure identities immediately before
        # this revision. Omitting either append breaks the reseal history chain.
        self.assertIn('e681aa7beee41d650161f31e19d57f6bff8d3fe1936646758d7afb8b3d241f79',
                      current.get('prior_entry_sha256', []))
        self.assertIn('baa1ecf4c1b8c3e604ecdcb84e9249e3f755edd6219fd10be94d3f89b6bade85',
                      current.get('prior_closure_sha256', []))
