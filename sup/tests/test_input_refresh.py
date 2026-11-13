"""Retained manifests upgraded by the production generator, without live state."""
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch

from sup.tests import test_agreement_inputs as fixture
import agreement_inputs as ai
import agreement_sources as sources

FIXTURES = Path(__file__).parent/'fixtures/input-refresh'


class RefreshInputs(unittest.TestCase):
    def setUp(self):
        self.f = fixture.AgreementInputs(); self.f.setUp(); self.addCleanup(self.f.doCleanups)

    def test_four_retained_manifests_upgrade_and_keep_real_authority_failure(self):
        f = self.f
        f.pin_patch.stop()
        raw = gzip.decompress((FIXTURES/'adopted-plan.json.gz').read_bytes())
        self.assertEqual(hashlib.sha256(raw).hexdigest(), sources.V53_SHA256)
        (f.root/sources.V53_FILE).write_bytes(raw)
        directory = f.root/'agreement-inputs'; directory.mkdir()
        metadata = json.loads((FIXTURES/'sources.json').read_text())
        for sid in metadata['slices']:
            with self.subTest(sid=sid):
                target = directory/(sid+'.json'); shutil.copyfile(FIXTURES/target.name, target)
                before = target.read_bytes()
                self.assertEqual(hashlib.sha256(before).hexdigest(), metadata['originals'][sid])
                old = json.loads(before)
                f.files = {}
                for item in old['scope_constraints']:
                    f.files[item['source'][5:]] = f.files.get(item['source'][5:], '')+item['verbatim']+'\n\n'
                reviewed = json.loads((FIXTURES/(sid+'-reviewed.json')).read_text())
                blocks = {r['source']:r['verbatim'] for r in reviewed['owner_instructions']}
                blocks[ai.APPROVAL] += ' (master-plan-v53.json sha256 '+sources.V53_SHA256+')'
                invalid = 'ledger:2026-11-12T21:39:40Z#L3001'
                if sid == 'LR119-F0':
                    blocks[invalid] = '- 2026-11-12T21:39:40Z OWNER chat LR119-F0 Question: «Acceptance?» Answer verbatim: «reply»'
                f.blocks = [(ref.rsplit('#L')[1]+'-'+ref.rsplit('#L')[1], block) for ref,block in blocks.items()]
                def verify(ref):
                    if ref == invalid: raise ValueError('Telegram archived answer mismatch')
                    return blocks[ref]
                f.owner.block.side_effect = verify
                result = ai.generate(sid, tasks=f.root, repo=f.root, base=f.base, owner=f.owner, refresh=True)
                self.assertEqual(result['version'], 2)
                self.assertEqual(Path(result['archive']).read_bytes(), before)
                upgraded = json.loads(target.read_text())
                self.assertFalse(any('what measurable acceptance' in q for q in upgraded['open_questions']))
                self.assertIn(sources.acceptance_constraint(), upgraded['scope_constraints'])
                for instruction in old['owner_instructions']:
                    self.assertIn(instruction, upgraded['owner_instructions'])
                if sid == 'LR119-F0':
                    self.assertIn('Telegram archived answer mismatch', str(upgraded['open_questions']))
                    self.assertIn('missing-owner-authority', str(upgraded['open_questions']))
                else:
                    self.assertEqual(upgraded['open_questions'], [])
                stable = target.read_bytes()
                ai.generate(sid, tasks=f.root, repo=f.root, base=f.base, owner=f.owner, refresh=True)
                self.assertEqual(target.read_bytes(), stable)

    def test_projection_refresh_preserves_additions_and_verified_old_reply(self):
        f = self.f
        f.generate()
        target = f.root/'agreement-inputs/S1.json'
        old = json.loads(target.read_text())
        obsolete = 'S1: what measurable acceptance or cited primary source establishes completion of objective '+json.dumps(f.row['objective'])+'?'
        reply = f.answer(obsolete, 'Keep the deadline; remove the workload cause.')
        old['open_questions'] = [obsolete, 'Owner-supplied decision gap']
        old['scope_constraints'].remove(sources.acceptance_constraint())
        target.write_text(json.dumps(old)); before = target.read_bytes()
        result = f.generate(refresh=True)
        self.assertEqual(Path(result['archive']).read_bytes(), before)
        upgraded = json.loads(target.read_text())
        self.assertEqual(upgraded['open_questions'], ['Owner-supplied decision gap'])
        self.assertTrue(any(r['verbatim'] == reply for r in upgraded['owner_instructions']))
        upgraded['open_questions'].append('A later authorized addition')
        target.write_text(json.dumps(upgraded))
        previous = f.files['AGENTS.md']
        f.files['AGENTS.md'] = previous.replace('never widen the timeout', 'keep the full workload')
        f.base = 'c'*40
        f.generate(refresh=True)
        current = json.loads(target.read_text())
        self.assertEqual(current['open_questions'], ['Owner-supplied decision gap', 'A later authorized addition'])
        self.assertIn('keep the full workload', str(current['scope_constraints']))
        self.assertNotIn('never widen the timeout', str(current['scope_constraints']))

    def test_interrupted_switch_retains_old_bytes_and_retries(self):
        f = self.f; f.generate()
        target = f.root/'agreement-inputs/S1.json';old = json.loads(target.read_text())
        old['scope_constraints'].remove(sources.acceptance_constraint())
        target.write_text(json.dumps(old)); before = target.read_bytes()
        replace = ai.os.replace
        def interrupt(source, destination):
            if Path(destination) == target: raise OSError('interrupted manifest switch')
            return replace(source, destination)
        with patch.object(ai.os, 'replace', interrupt), self.assertRaisesRegex(OSError, 'interrupted'):
            f.generate(refresh=True)
        self.assertEqual(target.read_bytes(), before)
        f.generate(refresh=True)
        self.assertIn(sources.acceptance_constraint(), json.loads(target.read_text())['scope_constraints'])

    def test_symlinked_history_and_manifest_refuse_without_writes(self):
        f = self.f; f.generate()
        directory = f.root/'agreement-inputs';outside = f.root/'outside';outside.mkdir()
        (directory/'.history').symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'symlinked input history'): f.generate(refresh=True)
        self.assertEqual(list(outside.iterdir()), [])
        target = directory/'S1.json';target.unlink();target.symlink_to(outside/'missing')
        with self.assertRaises(OSError): f.generate(refresh=True)


if __name__ == '__main__': unittest.main()
