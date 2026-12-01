import os
import json
import hashlib
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[2]
SUP = ROOT / 'sup'
sys.path.insert(0, str(SUP))

class ClaimLeaseConsumers(unittest.TestCase):
    def adopted_fixture(self):
        from sup.tests.test_p0_18_claim_lease_adoption import ClaimLeaseAdoption
        fixture = ClaimLeaseAdoption()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        return fixture

    def cloud_shell(self, fixture, body, *, stale_state=None):
        binary = fixture.root / 'bin'
        binary.mkdir(exist_ok=True)
        gh = binary / 'gh'
        gh.write_text('#!/bin/sh\nprintf \'{"state":"open","head":{"sha":"' + 'a' * 40 + '"}}\\n\'\n')
        gh.chmod(0o755)
        claims = shlex.quote(str(SUP / 'cloud_review/claims.sh'))
        publication = shlex.quote(str(SUP / 'cloud_review/publication.sh'))
        state = shlex.quote(str(fixture.state))
        root = shlex.quote(str(ROOT))
        script = '\n'.join((
            f'A={root}',
            f'S={state}',
            'n=7',
            f'h={"a" * 40}',
            'export S',
            f'. {claims}',
            f'. {publication}',
            body,
        ))
        env = dict(os.environ, BALOOT_STATE=str(stale_state or fixture.state),
                   BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0',
                   PATH=str(binary) + os.pathsep + os.environ['PATH'])
        return subprocess.run(['bash', '-c', script], env=env, capture_output=True,
                              text=True, timeout=40)

    def test_publisher_rejects_generation_only_invocation(self):
        for lease_flag, token in ((False, None), (True, ''), (False, 'provided-token')):
            with self.subTest(lease_flag=lease_flag, token=token):
                self.assert_publisher_refuses_missing_token(lease_flag, token)

    def assert_publisher_refuses_missing_token(self, lease_flag, token):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / 'state'
            state.mkdir()
            command = [sys.executable, str(SUP / 'lease-publish.py'), '--state', str(state),
                       '--pr', '7', '--host', 'khalidWorks', '--pid', str(os.getpid()),
                       '--generation', '0' * 32]
            if lease_flag:
                command.append('--lease-token')
            command.extend(['--', sys.executable, '-c', 'pass'])
            env = dict(os.environ)
            env.pop('CLAIM_TOKEN', None)
            if token is not None:
                env['CLAIM_TOKEN'] = token
            result = subprocess.run(command, env=env, input='', capture_output=True,
                                    text=True, timeout=20)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stderr.strip(), 'claim lease token required')

    def test_cloud_review_stale_replica_uses_central_revision(self):
        fixture = self.adopted_fixture()
        central = fixture.state / 'required-7.txt'
        central.write_text('central.py\tcentral requirement\n')
        stale = fixture.root / 'stale'
        stale.mkdir()
        (stale / 'required-7.txt').write_text('worker.py\tstale requirement\n')
        output = stale / 'published.txt'
        code = '\n'.join((
            'import os',
            'import sys',
            'from pathlib import Path',
            'source = Path(os.environ["S"]) / "required-7.txt"',
            'Path(sys.argv[1]).write_bytes(source.read_bytes())',
        ))
        command = shlex.join([sys.executable, '-c', code, str(output)])
        body = f'review_claim 7 || exit 21\ncloud_publish {command}\nresult=$?\nreview_release\nexit "$result"'
        body = body.replace(
            'review_claim 7 || exit 21',
            'set -e\n'
            'review_claim 7 || exit 21\n'
            'test -n "$REVIEW_CLAIM_IDENTITY"\n'
            'test -n "$REVIEW_CLAIM_REVISION"\n'
            'test "$(printf %s \"$REVIEW_CLAIM_IDENTITY\" | jq -er .revision)" = "$REVIEW_CLAIM_REVISION"\n'
            'test "$REVIEW_CLAIM_REVISION" = "$(jq -er .revision "$S/.claim-lease-7.json")"',
        )
        result = self.cloud_shell(fixture, body, stale_state=stale)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(output.read_bytes(), central.read_bytes())

    def test_cloud_review_release_without_claim_is_a_noop(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'sup').mkdir()
            called = root / 'release-called'
            claim = root / 'sup/claim.sh'
            claim.write_text('printf called >> "$CALLS"\nprintf \'release called\\n\'\n')
            result = subprocess.run(
                ['bash', '-c', f'S={shlex.quote(str(root))}\nA={shlex.quote(str(root))}\n'
                 f'. {shlex.quote(str(SUP / "cloud_review/claims.sh"))}\nreview_release'],
                env=dict(os.environ, CALLS=str(called)), capture_output=True, text=True, timeout=20,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, '')
            self.assertFalse(called.exists())

    def test_cloud_review_publication_requires_claim_identity(self):
        cases = (
            ('REVIEW_CLAIM=7', 'REVIEW_CLAIM_TOKEN='),
            ('REVIEW_CLAIM=', 'REVIEW_CLAIM_TOKEN=token'),
        )
        for claim, token in cases:
            with self.subTest(claim=claim, token=token):
                shell = '\n'.join((
                    '. "$A/sup/cloud_review/publication.sh"',
                    'n=7',
                    'h=',
                    claim,
                    token,
                    'cloud_publish true',
                ))
                result = subprocess.run(
                    ['bash', '-c', shell],
                    env=dict(os.environ, A=str(ROOT), S='/tmp/unused'),
                    capture_output=True, text=True, timeout=20,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stderr.strip(), 'claim lease token required')

    def test_cloud_review_stale_requirement_refuses_before_publication(self):
        fixture = self.adopted_fixture()
        required = fixture.state / 'required-7.txt'
        required.write_text('before.py\trequirement\n')
        output = fixture.root / 'published.txt'
        code = '\n'.join((
            'from pathlib import Path',
            'import sys',
            'Path(sys.argv[1]).write_text("published")',
        ))
        command = shlex.join([sys.executable, '-c', code, str(output)])
        body = (
            f'review_claim 7 || exit 21\n'
            'printf "after.py\\trequirement\\n" > "$S/required-7.txt"\n'
            f'cloud_publish {command}\nresult=$?\nreview_release\nexit "$result"'
        )
        result = self.cloud_shell(fixture, body)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stderr.strip(), 'lease digest mismatch')
        self.assertFalse(output.exists())

    def test_retained_remote_incident_change_invalidates_real_consumer_lease(self):
        fixture = self.adopted_fixture()
        marker = fixture.state / 'ESCALATE-task-task-incident-private'
        marker.write_text('incident pr=7\n')
        incident = fixture.state / 'task-incident-private'
        incident.mkdir()
        history = incident / 'history.bundle'
        history.write_bytes(b'original incident bytes')
        claim = fixture.claimed_row()
        history.write_bytes(b'changed incident bytes')
        output = fixture.root / 'published.txt'
        result = subprocess.run(
            [sys.executable, str(SUP / 'lease-publish.py'), '--state', str(fixture.state),
             '--pr', '7', '--host', 'khalidWorks', '--pid', str(os.getpid()),
             '--generation', claim['holder']['claim_generation'], '--lease-token',
             '--', sys.executable, '-c',
             'from pathlib import Path\nimport sys\nPath(sys.argv[1]).write_text("published")',
             str(output)],
            env=dict(os.environ, CLAIM_TOKEN=claim['token']), capture_output=True,
            text=True, timeout=40,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stderr.strip(), 'lease digest mismatch')
        self.assertFalse(output.exists())
        self.assertEqual(history.read_bytes(), b'changed incident bytes')

    def test_creation_stale_amendment_keeps_custody_unchanged(self):
        from sup.tests.test_repair_creation_contract import Creation
        import claim_snapshot
        import decision_inventory
        from repair_lifecycle import creation, records
        fixture = Creation()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        original = creation.transport.observe
        observations = 0
        prior_journal = []
        saves_after_claim = []
        original_save = creation.records.save

        def observe(*args, **kwargs):
            nonlocal observations
            result = original(*args, **kwargs)
            observations += 1
            if observations == 2:
                prior_journal.append(fixture.journal().read_bytes())
                before = claim_snapshot._capture(fixture.state, '7')
                (fixture.state / 'packet-amendment-7.json').write_text('{"version":1}')
                decision_inventory.publish_current(fixture.state)
                after = claim_snapshot._capture(fixture.state, '7')
                self.assertNotEqual(before, after)
                lease = json.loads((fixture.state / '.claim-lease-7.json').read_text())
                self.assertNotEqual(lease['digest'], after)
            return result

        def record_save(*args, **kwargs):
            if observations == 2:
                saves_after_claim.append(args[0])
            return original_save(*args, **kwargs)

        with patch.object(creation.transport, 'observe', side_effect=observe):
            with patch.object(creation.records, 'save', side_effect=record_save):
                with self.assertRaisesRegex(ValueError, '^lease digest mismatch$'):
                    fixture.create()
        self.assertEqual(observations, 2)
        self.assertEqual(saves_after_claim, [])
        self.assertEqual(fixture.journal().read_bytes(), prior_journal[0])
        self.assertFalse((fixture.state / 'pr-lifecycle-7.json').exists())
        self.assertFalse((fixture.state / 'fixcount-7').exists())

    def test_creation_rejects_each_incomplete_claim_identity_field(self):
        from sup.tests.test_repair_creation_contract import Creation
        from repair_lifecycle import creation
        fixture = Creation()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        req = fixture.request
        holder = dict(
            host=req['host'], pid=req['pid'], boot_id='boot-id', start_time=123.0,
            claim_generation='a' * 32,
        )
        claimed = dict(holder=holder, token='b' * 32)
        invalid = []

        def add(name, *, returncode=0, identity=None, row_holder=None, revision=1):
            identity = json.loads(json.dumps(claimed)) if identity is None else identity
            if row_holder is None:
                row_holder = identity.get('holder') if isinstance(identity, dict) else holder
            row = dict(revision=revision, holder=row_holder)
            invalid.append((name, returncode, identity, row))
        add('nonzero claim status', returncode=1)
        add('claim root is not an object', identity=[])
        add('holder is not an object', identity=dict(holder=[], token='b' * 32))
        add('holder list has required keys', identity=dict(holder=list(holder), token='b' * 32))
        extra_holder = dict(holder, extra='field')
        add('holder has extra field', identity=dict(holder=extra_holder, token='b' * 32))
        wrong_host = dict(holder, host='sknana')
        add('wrong host', identity=dict(holder=wrong_host, token='b' * 32))
        wrong_pid = dict(holder, pid=str(holder['pid']))
        add('pid is not an integer', identity=dict(holder=wrong_pid, token='b' * 32))
        wrong_boot_type = dict(holder, boot_id=7)
        add('boot id is not text', identity=dict(holder=wrong_boot_type, token='b' * 32))
        empty_boot = dict(holder, boot_id='')
        add('boot id is empty', identity=dict(holder=empty_boot, token='b' * 32))
        wrong_start = dict(holder, start_time='123')
        add('start time is not numeric', identity=dict(holder=wrong_start, token='b' * 32))
        add('generation is not text', identity=dict(holder=dict(holder, claim_generation=None), token='b' * 32))
        add('generation is numeric', identity=dict(holder=dict(holder, claim_generation=7), token='b' * 32))
        add('generation is malformed', identity=dict(holder=dict(holder, claim_generation='z' * 32), token='b' * 32))
        add('revision is not integer', revision='1')
        add('revision is below one', revision=0)
        add('token is not text', identity=dict(holder=holder, token=7))
        add('token is malformed', identity=dict(holder=holder, token='z' * 32))
        add('lease holder differs', row_holder=dict(holder, pid=holder['pid'] + 1))
        add('revision is boolean', revision=True)
        for name, returncode, identity, row in invalid:
            with self.subTest(field=name):
                (fixture.state / '.claim-lease-7.json').write_text(json.dumps(row))
                response = subprocess.CompletedProcess([], returncode, json.dumps(identity), '')
                with patch.object(creation.subprocess, 'run', return_value=response):
                    with self.assertRaises(ValueError) as raised:
                        creation.acquired(fixture.state, req, 7)
                self.assertEqual(
                    str(raised.exception),
                    'actual fresh PR claim unavailable; creation receipt retained',
                )

    def test_creation_rejects_missing_claim_and_retains_receipt(self):
        from sup.tests.test_repair_creation_contract import Creation
        from repair_lifecycle import creation
        fixture = Creation()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        response = subprocess.CompletedProcess([], 0, '{}\n', '')
        with patch.object(creation.subprocess, 'run', return_value=response):
            with self.assertRaisesRegex(
                ValueError, '^actual fresh PR claim unavailable; creation receipt retained$'
            ):
                creation.acquired(fixture.state, fixture.request, 7)

    def test_creation_rejects_nonobject_lease_row_with_exact_message(self):
        from sup.tests.test_repair_creation_contract import Creation
        from repair_lifecycle import creation
        fixture = Creation()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        holder = dict(host=fixture.request['host'], pid=fixture.request['pid'],
                      boot_id='boot-id', start_time=123.0, claim_generation='a' * 32)
        response = subprocess.CompletedProcess(
            [], 0, json.dumps(dict(holder=holder, token='b' * 32)), ''
        )
        (fixture.state / '.claim-lease-7.json').write_text('[]')
        with patch.object(creation.subprocess, 'run', return_value=response):
            with self.assertRaisesRegex(
                ValueError, '^actual fresh PR claim unavailable; creation receipt retained$'
            ):
                creation.acquired(fixture.state, fixture.request, 7)

    def test_creation_retains_complete_claim_identity(self):
        from sup.tests.test_repair_creation_contract import Creation
        from repair_lifecycle import creation, records

        fixture = Creation()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        with patch.object(records, 'lease_identity', wraps=records.lease_identity) as identity:
            prior_calls = identity.call_count
            claim = creation.acquired(fixture.state, fixture.request, 7)
            calls = identity.call_args_list[prior_calls:]
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].args, (fixture.state, 7, claim['claim']))
        self.assertGreaterEqual(claim['revision'], 1)
        self.assertEqual(claim['holder']['claim_generation'], claim['claim']['generation'])
        self.assertEqual(claim['holder']['host'], claim['claim']['host'])
        creation.released(fixture.state, 7, claim)

    def test_maintenance_snapshot_acquire_failure_releases_claim(self):
        import claim_snapshot
        from repair_lifecycle import maintenance
        fixture = self.adopted_fixture()
        state = fixture.state
        proof = state / 'adoption.json'
        raw = proof.read_bytes()
        expected = hashlib.sha256(raw).hexdigest()
        env = patch.dict(os.environ, BALOOT_HOST='khalidWorks')
        with env, patch.object(claim_snapshot, 'acquire', side_effect=ValueError('lease unavailable')):
            with self.assertRaisesRegex(ValueError, '^lease unavailable$'):
                maintenance.perform(state, 7, 'adopt', proof, expected)
        self.assertFalse((state / 'claimlock-7').exists())

    def creation_boundary(self, target):
        from sup.tests.test_repair_creation_contract import Creation
        import claim_snapshot
        from repair_lifecycle import creation
        fixture = Creation()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        validate = claim_snapshot.validate_locked
        calls = 0
        observed_journal = []
        observations = 0
        saves_after_claim = []
        save = creation.records.save
        observe = creation.transport.observe

        def observe_and_record(*args, **kwargs):
            nonlocal observations
            result = observe(*args, **kwargs)
            observations += 1
            if observations == 2:
                observed_journal.append(fixture.journal().read_bytes())
            return result

        def record_save(*args, **kwargs):
            if observations == 2:
                saves_after_claim.append(True)
            return save(*args, **kwargs)

        def fail_at_boundary(*args):
            nonlocal calls
            calls += 1
            if calls == target:
                raise ValueError('lease digest mismatch')
            return validate(*args)
        with patch.object(creation.transport, 'observe', side_effect=observe_and_record):
            with patch.object(creation.records, 'save', side_effect=record_save):
                with patch.object(claim_snapshot, 'validate_locked', side_effect=fail_at_boundary):
                    with self.assertRaisesRegex(ValueError, '^lease digest mismatch$'):
                        fixture.create()
        if target == 1:
            self.assertEqual(saves_after_claim, [])
            self.assertEqual(fixture.journal().read_bytes(), observed_journal[0])
        if target == 2:
            self.assertFalse((fixture.state / 'pr-lifecycle-7.json').exists())
        if target == 3:
            self.assertFalse((fixture.state / 'fixcount-7').exists())
        if target == 4:
            row = json.loads(fixture.journal().read_text())
            self.assertNotEqual(row['phase'], 'completed')

    def test_creation_validation_precedes_provider_receipt_amendment(self):
        self.creation_boundary(1)

    def test_creation_validation_before_lifecycle_initialization(self):
        self.creation_boundary(2)

    def test_creation_validation_before_fixcount_write(self):
        self.creation_boundary(3)

    def test_creation_validation_before_completion_receipt(self):
        self.creation_boundary(4)

    def test_maintenance_stale_scope_keeps_lifecycle_unchanged(self):
        import claim_snapshot
        from repair_lifecycle import maintenance
        fixture = self.adopted_fixture()
        state = fixture.state
        lease_path = state / 'owner-scope-7'
        lease_path.write_text('{"scope":"before"}\n')
        raw = json.dumps(dict(
            schema='repair-maintenance/v1', operation='credit', repo='Khalid9814/baloot-platform',
            pr=7, reason='stale scope fixture', sources={'fixture': 'a' * 64},
        ), sort_keys=True).encode() + b'\n'
        proof = state / 'maintenance-proof.json'
        proof.write_bytes(raw)
        before = {
            name: (state / name).read_bytes()
            for name in ('pr-lifecycle-7.json', 'fixcount-7')
            if (state / name).exists()
        }
        acquire = claim_snapshot.acquire

        def acquire_then_change(*args):
            row = acquire(*args)
            lease_path.write_text('{"scope":"after"}\n')
            return row
        env = patch.dict(os.environ, BALOOT_HOST='khalidWorks')
        with env, patch.object(claim_snapshot, 'acquire', side_effect=acquire_then_change):
            with self.assertRaisesRegex(ValueError, '^lease digest mismatch$'):
                maintenance.perform(state, 7, 'credit', proof, hashlib.sha256(raw).hexdigest())
        for name, value in before.items():
            self.assertEqual((state / name).read_bytes(), value)

    def maintenance_boundary(self, target):
        import claim_snapshot
        from repair_lifecycle import maintenance
        fixture = self.adopted_fixture()
        state = fixture.state
        proof = state / 'adoption.json'
        raw = proof.read_bytes()
        expected = hashlib.sha256(raw).hexdigest()
        fixcount = state / 'fixcount-7'
        prior_fixcount = fixcount.read_bytes()
        lifecycle = state / 'pr-lifecycle-7.json'
        prior_lifecycle = lifecycle.read_bytes()
        validate = claim_snapshot.validate_locked
        calls = 0
        import pr_lifecycle
        save_calls = []
        save = pr_lifecycle.save

        def record_save(*args, **kwargs):
            save_calls.append(args[0])
            return save(*args, **kwargs)

        def fail_at_boundary(*args):
            nonlocal calls
            calls += 1
            if calls == target:
                raise ValueError('lease digest mismatch')
            return validate(*args)
        env = patch.dict(os.environ, BALOOT_HOST='khalidWorks')
        with env, patch.object(pr_lifecycle, 'save', side_effect=record_save):
            with patch.object(claim_snapshot, 'validate_locked', side_effect=fail_at_boundary):
                with self.assertRaisesRegex(ValueError, '^lease digest mismatch$'):
                    maintenance.perform(state, 7, 'adopt', proof, expected)
        if target == 2:
            self.assertEqual(save_calls, [])
        self.assertEqual(fixcount.read_bytes(), prior_fixcount)
        if target == 2:
            self.assertEqual(lifecycle.read_bytes(), prior_lifecycle)

    def test_maintenance_validation_before_lifecycle_save(self):
        self.maintenance_boundary(2)

    def test_maintenance_validation_before_fixcount_save(self):
        self.maintenance_boundary(3)

    def test_all_production_consumers_require_leases(self):
        from sup.tests.test_p0_18_claim_lease_adoption import legacy_consumers
        self.assertEqual(legacy_consumers(ROOT), set())

    def test_cloud_review_expired_lease_retains_verdict_and_retries(self):
        fixture = self.adopted_fixture()
        verdict = fixture.root / 'verdict.txt'
        verdict.write_text('review verdict retained\n')
        failure = fixture.root / 'publication-error.txt'
        output = fixture.root / 'published.txt'
        rewrite = '\n'.join((
            'import json',
            'import sys',
            'import time',
            'from pathlib import Path',
            'path = Path(sys.argv[1])',
            'row = json.loads(path.read_text())',
            'row["expires_at_ns"] = time.time_ns() + 60000000000',
            'path.write_text(json.dumps(row, sort_keys=True, separators=(",", ":")))',
        ))
        expire = '\n'.join((
            'import json',
            'import sys',
            'from pathlib import Path',
            'path = Path(sys.argv[1])',
            'row = json.loads(path.read_text())',
            'row["expires_at_ns"] = row["issued_at_ns"]',
            'path.write_text(json.dumps(row, sort_keys=True, separators=(",", ":")))',
        ))
        child = '\n'.join((
            'from pathlib import Path',
            'import sys',
            'Path(sys.argv[1]).write_text("published")',
        ))
        body = '\n'.join((
            'review_claim 7 || exit 21',
            f'{shlex.join([sys.executable, "-c", expire, str(fixture.state / ".claim-lease-7.json")])}',
            f'cloud_publish {shlex.join([sys.executable, "-c", child, str(output)])} 2> {shlex.quote(str(failure))}',
            f'{shlex.join([sys.executable, "-c", rewrite, str(fixture.state / ".claim-lease-7.json")])}',
            'review_release',
            'review_claim 7 || exit 22',
            f'cloud_publish {shlex.join([sys.executable, "-c", child, str(output)])}',
            'result=$?',
            'review_release',
            'exit "$result"',
        ))
        result = self.cloud_shell(fixture, body)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(failure.read_text().strip(), 'lease expired')
        self.assertEqual(verdict.read_text(), 'review verdict retained\n')
        self.assertEqual(output.read_text(), 'published')

if __name__ == '__main__':
    unittest.main()
