"""Integrated two-host proof for shared release revisions and ownership."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))

import pr_lifecycle
import state_generation
import sync_result
from sup.tests.test_fix4_a_sync import EvidenceCustodySync
from sup.tests.test_fix4_a_sync import record


class Payload:
    def __init__(self, generation):
        self.generation = generation
        package = SUP / 'state_generation_parts'
        sources = [SUP / 'state_generation.py', *sorted(package.glob('*.py'))]
        self.contents = {
            (Path('baloot-autopilot3') / source.relative_to(SUP)).as_posix(): source.read_bytes()
            for source in sources
        }

    def identity(self):
        return self.generation


class ReleaseRevisionOwnership(unittest.TestCase):
    pr = 1726
    generation = 'a' * 64
    grant = 'b' * 64

    def fixture(self, root):
        fixture_case = EvidenceCustodySync('test_sidecar_conflict_is_never_installed_separately')
        worker, central = fixture_case.fixture(root)
        (worker / 'working-1726').write_text('stale active worker claim')
        (worker / 'pr-lifecycle-1726.json').write_text(json.dumps(
            dict(epoch=3, count=1, signature='old', regate='', stopped=True, grant='')
        ))
        (central / 'pr-lifecycle-1726.json').write_text(json.dumps(
            dict(epoch=4, count=1, signature='central', regate='', stopped=True, grant='')
        ))
        grants = central / 'owner-grants'
        grants.mkdir()
        (grants / f'continue-{self.pr}-{self.grant}.json').write_text(
            json.dumps(dict(version=1, identity=self.grant, pr=self.pr))
        )
        with pr_lifecycle.claim_mutex(central):
            first = pr_lifecycle.apply_locked(central, self.pr, 'continue', grant=self.grant)
            second = pr_lifecycle.apply_locked(central, self.pr, 'continue', grant=self.grant)
        self.assertEqual(first, second)
        self.assertEqual(first['epoch'], 5)
        return worker, central

    def transfer(self, worker, central):
        worker_before = state_generation.snapshot(worker, 'sknana')
        central_before = state_generation.snapshot(central, 'khalidWorks')
        previous = record({'guidance-1727.md': b'old unrelated guidance'})['files']
        exchanged = state_generation.exchange(
            worker_before,
            central_before,
            {name: row['sha256'] for name, row in previous.items()},
            {'1726': EvidenceCustodySync.head},
        )
        state_generation.install(worker, exchanged['pull'], worker_before)
        state_generation.install(central, exchanged['push'], central_before)
        return exchanged

    def export_install_publish(self, worker, central):
        generation_root = worker.parent.parent
        tasks = generation_root / 'codex-tasks'
        tasks.mkdir(parents=True, exist_ok=True)
        (tasks / '.ap3-current.json').write_text(json.dumps({'generation': self.generation}))
        central_record = state_generation.snapshot(central, 'khalidWorks')
        revision = state_generation.pr_revision(central_record, self.pr)
        manifest = sync_result.export_exact(
            central,
            self.pr,
            revision,
            self.generation,
            captured_payload=Payload(self.generation),
        )
        manifest_path = worker.parent.parent / 'exact-authority.json'
        manifest_path.write_text(json.dumps(manifest))
        sync_result.install_exact(worker, manifest, self.pr, revision, self.generation)
        row = sync_result.publish(
            worker,
            'ok',
            self.generation,
            pr=self.pr,
            requested_revision=revision,
            requested_generation=self.generation,
            manifest_path=manifest_path,
        )
        return revision, manifest, manifest_path, row

    def test_two_host_duplicate_grant_churn_converges_before_exact_release(self):
        with tempfile.TemporaryDirectory() as directory:
            worker, central = self.fixture(Path(directory))
            original_pair = {
                state: {
                    name: (state / name).read_bytes()
                    for name in ('evidence-1726.md', 'evidence-1726.md.identity.json')
                }
                for state in (worker, central)
            }
            before = state_generation.pr_revision(state_generation.snapshot(worker, 'sknana'), self.pr)
            projection = worker / 'counter-projections' / f'{self.pr}.json'
            projection.parent.mkdir()
            projection.write_text('{"count":1}')
            churned = state_generation.pr_revision(state_generation.snapshot(worker, 'sknana'), self.pr)
            self.assertEqual(before, churned)

            exchange = self.transfer(worker, central)
            self.assertIn('guidance-1727.md', exchange['pull']['files'])
            self.assertEqual(
                (worker / 'guidance-1727.md').read_bytes(),
                (central / 'guidance-1727.md').read_bytes(),
            )
            self.assertEqual(
                (worker / f'pr-lifecycle-{self.pr}.json').read_bytes(),
                (central / f'pr-lifecycle-{self.pr}.json').read_bytes(),
            )
            grant_name = f'owner-grants/continue-{self.pr}-{self.grant}.json'
            self.assertEqual((worker / grant_name).read_bytes(), (central / grant_name).read_bytes())
            self.assertEqual(
                state_generation.pr_revision(state_generation.snapshot(worker, 'sknana'), self.pr),
                state_generation.pr_revision(state_generation.snapshot(central, 'khalidWorks'), self.pr),
            )
            alerts = {
                state: json.loads((state / 'ALERTS-state-evidence-1726.json').read_text())
                for state in (worker, central)
            }
            self.assertEqual(alerts[worker]['status'], alerts[central]['status'])
            self.assertIn(alerts[worker]['status'], ('resolved', 'quarantined'))
            for name in ('evidence-1726.md', 'evidence-1726.md.identity.json'):
                if alerts[worker]['status'] == 'resolved':
                    self.assertEqual((worker / name).read_bytes(), (central / name).read_bytes())
                else:
                    for state in (worker, central):
                        self.assertEqual((state / name).read_bytes(), original_pair[state][name])

            revision, manifest, manifest_path, row = self.export_install_publish(worker, central)
            self.assertTrue(sync_result.success(row, self.generation, revision, self.pr))
            self.assertEqual(row['status'], 'ok')
            self.assertEqual(row['pr_revisions'][str(self.pr)], revision)
            self.assertEqual(manifest['requested_revision'], revision)
            self.assertEqual(state_generation.revision(manifest['files']), manifest['revision'])
            self.assertTrue(manifest_path.is_file())

    def test_wrong_receipt_refuses_before_release(self):
        with tempfile.TemporaryDirectory() as directory:
            worker, central = self.fixture(Path(directory))
            self.transfer(worker, central)
            revision, manifest, _, row = self.export_install_publish(worker, central)
            self.assertTrue(sync_result.success(row, self.generation, revision, self.pr))
            stale = revision[:-1] + ('0' if revision[-1] != '0' else '1')
            with self.assertRaises(ValueError) as caught:
                sync_result.install_exact(worker, manifest, self.pr, stale, self.generation)
            self.assertEqual(
                str(caught.exception),
                'invalid exact authority manifest for requested PR revision',
            )
            self.assertFalse(sync_result.success(row, self.generation, stale, self.pr))

    def test_wrong_worker_claim_refuses_before_release(self):
        with tempfile.TemporaryDirectory() as directory:
            worker, central = self.fixture(Path(directory))
            self.transfer(worker, central)
            revision, _, manifest_path, row = self.export_install_publish(worker, central)
            self.assertTrue(sync_result.success(row, self.generation, revision, self.pr))
            changed = worker / f'guidance-{self.pr}.md'
            changed.write_bytes(b'changed after exact authority installation')
            actual = state_generation.pr_revision(state_generation.snapshot(worker, 'sknana'), self.pr)
            reason = (
                f'worker PR revision mismatch: requested={revision} worker={actual}; '
                f'differing files: guidance-{self.pr}.md'
            )
            refused = sync_result.publish(
                worker,
                'ok',
                self.generation,
                pr=self.pr,
                requested_revision=revision,
                requested_generation=self.generation,
                manifest_path=manifest_path,
            )
            self.assertEqual((refused['status'], refused['reason']), ('failed', reason))
            self.assertFalse(sync_result.success(refused, self.generation, revision, self.pr))


if __name__ == '__main__':
    unittest.main()
