"""Integrated two-host proof for shared release revisions and ownership."""
import hashlib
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
import sup.tests.test_fix4_a_sync as sync_fixture


class Payload:
    def __init__(self, generation):
        self.generation = generation
        repo = SUP.parent
        package = SUP / 'state_generation_parts'
        sources = [SUP / 'state_generation.py', *sorted(package.glob('*.py'))]
        self.contents = {
            (Path('baloot-autopilot3') / source.relative_to(repo)).as_posix(): source.read_bytes()
            for source in sources
        }

    def identity(self):
        return self.generation


class ReleaseRevisionOwnership(unittest.TestCase):
    pr = 1726
    generation = 'a' * 64
    grant = 'a' * 64

    def fixture(self, root):
        fixture_case = sync_fixture.EvidenceCustodySync(
            'test_sidecar_conflict_is_never_installed_separately'
        )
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
        # This grant lock path is synthetic; the fabricated file does not prove verify_grant.
        with pr_lifecycle.claim_mutex(central):
            first = pr_lifecycle.apply_locked(central, self.pr, 'continue', grant=self.grant)
        self.assertEqual(first['epoch'], 5)
        self.first_grant = first
        return worker, central

    def transfer(self, worker, central):
        worker_before = state_generation.snapshot(worker, 'sknana')
        central_before = state_generation.snapshot(central, 'khalidWorks')
        previous = sync_fixture.record({'guidance-1727.md': b'old unrelated guidance'})['files']
        exchanged = state_generation.exchange(
            worker_before,
            central_before,
            {name: row['sha256'] for name, row in previous.items()},
            {'1726': sync_fixture.EvidenceCustodySync.head},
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
            evidence_names = ('evidence-1726.md', 'evidence-1726.md.identity.json')
            original_pair = {}
            for state in (worker, central):
                original_pair[state] = {
                    name: (state / name).read_bytes() if (state / name).exists() else None
                    for name in evidence_names
                }
            before = state_generation.pr_revision(state_generation.snapshot(worker, 'sknana'), self.pr)
            prior = sync_fixture.record({'guidance-1727.md': b'old unrelated guidance'})['files']
            first_plan = state_generation.exchange(
                state_generation.snapshot(worker, 'sknana'),
                state_generation.snapshot(central, 'khalidWorks'),
                {name: row['sha256'] for name, row in prior.items()},
                {'1726': sync_fixture.EvidenceCustodySync.head},
            )
            self.assertIn('guidance-1727.md', first_plan['pull']['files'])
            projection = worker / 'counter-projections' / f'{self.pr}.json'
            projection.parent.mkdir()
            projection.write_text('{"count":1}')
            churned = state_generation.pr_revision(state_generation.snapshot(worker, 'sknana'), self.pr)
            self.assertEqual(before, churned)
            with pr_lifecycle.claim_mutex(central):
                replay = pr_lifecycle.apply_locked(
                    central,
                    self.pr,
                    'continue',
                    grant=self.grant,
                )
            self.assertEqual(self.first_grant, replay)
            self.assertEqual(replay['epoch'], 5)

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
                        path = state / name
                        observed = path.read_bytes() if path.exists() else None
                        self.assertEqual(observed, original_pair[state][name])

            revision, manifest, manifest_path, row = self.export_install_publish(worker, central)
            self.assertTrue(sync_result.success(row, self.generation, revision, self.pr))
            expected_state = state_generation.snapshot(worker, 'sknana')
            _, installation = sync_result.outstanding(worker)
            expected_receipt = dict(
                version=1,
                attempt=row['attempt'],
                status='ok',
                transport='complete',
                converged=True,
                deferred_names=[],
                unresolved_prs=[],
                installation={
                    key: installation[key]
                    for key in (
                        'attempt',
                        'deferred',
                        'pending_deletions',
                        'expected_hashes',
                        'installed_hashes',
                        'peer',
                    )
                    if key in installation
                },
                observed_hashes={},
                observed=row['observed'],
                code_generation=self.generation,
                state_revision=expected_state['revision'],
                pr_revisions={
                    str(pr): state_generation.pr_revision(expected_state, pr)
                    for pr in (self.pr, 1727)
                },
                reason='',
                history=row['history'],
                supersedes=[],
            )
            self.assertEqual(row, expected_receipt)
            self.assertEqual(row['status'], 'ok')
            self.assertEqual(row['pr_revisions'][str(self.pr)], revision)
            self.assertEqual(manifest['requested_revision'], revision)
            self.assertEqual(state_generation.revision(manifest['files']), manifest['revision'])
            self.assertIn(grant_name, manifest['files'])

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

    def test_manifest_pr_must_match_requested_pr(self):
        with tempfile.TemporaryDirectory() as directory:
            worker, central = self.fixture(Path(directory))
            self.transfer(worker, central)
            revision, manifest, _, _ = self.export_install_publish(worker, central)
            wrong_pr = dict(manifest, pr=str(self.pr + 1))
            with self.assertRaises(ValueError) as caught:
                sync_result.install_exact(
                    worker,
                    wrong_pr,
                    self.pr,
                    revision,
                    self.generation,
                )
            self.assertEqual(
                str(caught.exception),
                'invalid exact authority manifest for requested PR revision',
            )

    def test_manifest_requested_revision_must_match_external_revision(self):
        with tempfile.TemporaryDirectory() as directory:
            worker, central = self.fixture(Path(directory))
            self.transfer(worker, central)
            revision, manifest, _, _ = self.export_install_publish(worker, central)
            stale = revision[:-1] + ('0' if revision[-1] != '0' else '1')
            wrong_receipt = dict(manifest, requested_revision=stale)
            with self.assertRaises(ValueError) as caught:
                sync_result.install_exact(
                    worker,
                    wrong_receipt,
                    self.pr,
                    revision,
                    self.generation,
                )
            self.assertEqual(
                str(caught.exception),
                'invalid exact authority manifest for requested PR revision',
            )

    def test_manifest_files_must_match_requested_revision(self):
        with tempfile.TemporaryDirectory() as directory:
            worker, central = self.fixture(Path(directory))
            self.transfer(worker, central)
            revision, manifest, _, _ = self.export_install_publish(worker, central)
            wrong_files = dict(manifest, files={})
            with self.assertRaises(ValueError) as caught:
                sync_result.install_exact(
                    worker,
                    wrong_files,
                    self.pr,
                    revision,
                    self.generation,
                )
            self.assertEqual(
                str(caught.exception),
                'invalid exact authority manifest for requested PR revision',
            )

    def test_changed_worker_authority_refuses_before_release(self):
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

    def test_publish_manifest_revision_must_match_external_revision(self):
        with tempfile.TemporaryDirectory() as directory:
            worker, central = self.fixture(Path(directory))
            self.transfer(worker, central)
            revision, _, manifest_path, _ = self.export_install_publish(worker, central)
            manifest = json.loads(manifest_path.read_text())
            stale = revision[:-1] + ('0' if revision[-1] != '0' else '1')
            manifest['requested_revision'] = stale
            manifest_path.write_text(json.dumps(manifest))
            refused = sync_result.publish(
                worker,
                'ok',
                self.generation,
                pr=self.pr,
                requested_revision=revision,
                requested_generation=self.generation,
                manifest_path=manifest_path,
            )
            reason = (
                f'worker PR revision mismatch: requested={revision} worker={revision}; '
                'differing files: '
            )
            self.assertEqual((refused['status'], refused['reason']), ('failed', reason))

    def test_success_requires_exact_complete_fresh_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            worker, central = self.fixture(Path(directory))
            self.transfer(worker, central)
            revision, _, _, row = self.export_install_publish(worker, central)
            cases = (
                ('wrong generation', row, 'b' * 64, revision, None),
                ('failed row', dict(row, status='failed'), self.generation, revision, None),
                (
                    'deferred PR authority',
                    dict(row, deferred_names=[f'guidance-{self.pr}.md']),
                    self.generation,
                    revision,
                    None,
                ),
                (
                    'stale receipt',
                    row,
                    self.generation,
                    revision,
                    row['observed'] + 10 ** 9,
                ),
            )
            for label, receipt, generation, requested, now in cases:
                with self.subTest(label=label):
                    self.assertFalse(
                        sync_result.success(
                            receipt,
                            generation,
                            requested,
                            self.pr,
                            now=now,
                        )
                    )

    def test_publish_rejects_wrong_requested_generation(self):
        with tempfile.TemporaryDirectory() as directory:
            worker, central = self.fixture(Path(directory))
            self.transfer(worker, central)
            revision, _, manifest_path, _ = self.export_install_publish(worker, central)
            refused = sync_result.publish(
                worker,
                'ok',
                'b' * 64,
                pr=self.pr,
                requested_revision=revision,
                requested_generation=self.generation,
                manifest_path=manifest_path,
            )
            self.assertEqual(
                (refused['status'], refused['reason']),
                ('failed', 'receipt code generation mismatch'),
            )

    def test_install_exact_rejects_wrong_manifest_generation(self):
        with tempfile.TemporaryDirectory() as directory:
            worker, central = self.fixture(Path(directory))
            self.transfer(worker, central)
            revision, manifest, _, _ = self.export_install_publish(worker, central)
            wrong_generation = dict(manifest, code_generation='b' * 64)
            with self.assertRaises(ValueError) as caught:
                sync_result.install_exact(
                    worker,
                    wrong_generation,
                    self.pr,
                    revision,
                    self.generation,
                )
            self.assertEqual(
                str(caught.exception),
                'code generation mismatch: requested='
                + self.generation
                + ' worker='
                + self.generation
                + ' central='
                + 'b' * 64,
            )

    def test_install_exact_rejects_wrong_authority_code(self):
        with tempfile.TemporaryDirectory() as directory:
            worker, central = self.fixture(Path(directory))
            self.transfer(worker, central)
            revision, manifest, _, _ = self.export_install_publish(worker, central)
            wrong_code = dict(manifest, authority_code='b' * 64)
            with self.assertRaises(ValueError) as caught:
                sync_result.install_exact(
                    worker,
                    wrong_code,
                    self.pr,
                    revision,
                    self.generation,
                )
            self.assertEqual(
                str(caught.exception),
                'state_generation.py authority code mismatch: worker rules differ from central',
            )

    def test_export_exact_rejects_stale_central_revision(self):
        with tempfile.TemporaryDirectory() as directory:
            worker, central = self.fixture(Path(directory))
            self.transfer(worker, central)
            central_record = state_generation.snapshot(central, 'khalidWorks')
            actual = state_generation.pr_revision(central_record, self.pr)
            stale = actual[:-1] + ('0' if actual[-1] != '0' else '1')
            with self.assertRaises(ValueError) as caught:
                sync_result.export_exact(
                    central,
                    self.pr,
                    stale,
                    self.generation,
                    captured_payload=Payload(self.generation),
                )
            self.assertEqual(
                str(caught.exception),
                f'central PR revision mismatch: requested={stale} central={actual}',
            )

    def test_export_exact_rejects_wrong_central_generation(self):
        with tempfile.TemporaryDirectory() as directory:
            worker, central = self.fixture(Path(directory))
            self.transfer(worker, central)
            central_record = state_generation.snapshot(central, 'khalidWorks')
            revision = state_generation.pr_revision(central_record, self.pr)
            with self.assertRaises(ValueError) as caught:
                sync_result.export_exact(
                    central,
                    self.pr,
                    revision,
                    'b' * 64,
                    captured_payload=Payload(self.generation),
                )
            self.assertEqual(
                str(caught.exception),
                'central code generation mismatch: requested='
                + 'b' * 64
                + ' central='
                + self.generation,
            )

    def test_install_exact_does_not_install_unrelated_pr_authority(self):
        with tempfile.TemporaryDirectory() as directory:
            worker, central = self.fixture(Path(directory))
            self.transfer(worker, central)
            revision, manifest, _, _ = self.export_install_publish(worker, central)
            unrelated = 'guidance-1727.md'
            if (worker / unrelated).exists():
                (worker / unrelated).unlink()
            extra = sync_fixture.record({unrelated: b'unrelated injected authority'})['files'][unrelated]
            manifest['files'][unrelated] = extra
            with self.assertRaises(ValueError) as caught:
                sync_result.install_exact(worker, manifest, self.pr, revision, self.generation)
            self.assertEqual(str(caught.exception), 'unsafe state member: ' + unrelated)

    def test_revision_hash_uses_file_hashes_and_authority_overlay(self):
        files = {
            'guidance-1726.md': {'sha256': '1' * 64},
            'counter-projections/1726.json': {'sha256': '2' * 64},
        }
        canonical = json.dumps(
            {'guidance-1726.md': '1' * 64},
            sort_keys=True,
            separators=(',', ':'),
        ).encode()
        expected = hashlib.sha256(canonical).hexdigest()
        self.assertEqual(state_generation.revision(files), expected)

        authority = {'guidance-1726.md': {'sha256': '3' * 64}}
        authority_canonical = json.dumps(
            {'guidance-1726.md': '3' * 64},
            sort_keys=True,
            separators=(',', ':'),
        ).encode()
        expected_pr = hashlib.sha256(authority_canonical).hexdigest()
        self.assertEqual(
            state_generation.pr_revision({'files': {}, 'authority': authority}, self.pr),
            expected_pr,
        )


if __name__ == '__main__':
    unittest.main()
