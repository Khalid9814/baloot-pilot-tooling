"""Proof-scoped sync counter qualification; no ready/accounting authority mocked.

Actual maintenance/create/credit validators execute against private fixtures.
These tests are source proposals until hosted qualification executes them.
"""
import base64
import copy
import hashlib
import json
import os
import shutil
import shlex
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import state_generation as sg
from sup import decision_inventory
from repair_lifecycle import maintenance
from repair_lifecycle.records import digest, legacy_inventory
from repair_lifecycle.creation_ready import ready
from sup.tests import repair_credit_fixture as credit


def adopted(state, *, baseline=1, worker=None):
    """Actual reviewed fixture adoption; exact cross-host bytes are explicit."""
    state = Path(state)
    sources = {'legacy-counter:khalidWorks:fixcount-7': hashlib.sha256((state / 'fixcount-7').read_bytes()).hexdigest()}
    if worker is not None:
        sources['legacy-counter:sknana:fixcount-7'] = hashlib.sha256((Path(worker) / 'fixcount-7').read_bytes()).hexdigest()
    proof = dict(schema='repair-maintenance/v1', operation='adopt', repo='Khalid9814/baloot-platform',
                 pr=7, unknown=False, baseline=baseline, inventory=legacy_inventory(state, 7),
                 reason='Reviewed isolated migration explicitly covers the retained host counter inventories', sources=sources)
    path = state.parent / 'reviewed-counter-adoption.json'
    path.write_text(json.dumps(proof, sort_keys=True))
    (state / 'decision-inventory.json').write_text(json.dumps(decision_inventory.snapshot(state)))
    with patch.dict(os.environ, BALOOT_HOST='khalidWorks'):
        maintenance.perform(state, 7, 'adopt', path, hashlib.sha256(path.read_bytes()).hexdigest())
    if not ready(state, 7):
        raise AssertionError('actual reviewed maintenance adoption did not qualify')


def reviewed_counter_manifest(central, worker, values):
    """Narrow final-repair setup for the preserved legacy sync sentinel."""
    adopted(central, worker=worker)
    source = sg.snapshot(central, 'khalidWorks')
    files = {name: dict(data=base64.b64encode(raw).decode(), sha256=sg.sha(raw)) for name, raw in values.items()}
    for name in ('fixcount-7', 'pr-lifecycle-7.json'):
        files[name] = source['files'][name]
    return dict(version=1, files=files, revision=sg.revision(files),
                counter_projections=source['counter_projections'])


class CounterProjection(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.central_root = self.root / 'central-root'
        self.central = self.central_root / 'baloot-state'
        self.central.mkdir(parents=True)
        from sup import decision_inventory
        (self.central / 'decision-inventory.json').write_text(
            json.dumps(decision_inventory.snapshot(self.central))
        )
        self.worker = self.root / 'worker'
        self.worker.mkdir()

    def source(self, count=1):
        (self.central / 'fixcount-7').write_text(str(count) + '\n')
        adopted(self.central, baseline=count)
        return sg.snapshot(self.central, 'khalidWorks')

    def local(self):
        return sg.snapshot(self.worker, 'sknana')

    def exchange(self, remote, previous=None):
        local = self.local()
        result = sg.exchange(local, remote, previous)
        return local, result

    def install(self, remote, previous=None):
        before, result = self.exchange(remote, previous)
        sg.install(self.worker, result['pull'], before)
        return result

    def test_legacy_disagreement_is_quarantined_both_directions_without_worker_push(self):
        (self.worker / 'fixcount-7').write_bytes(b'99')
        (self.central / 'fixcount-7').write_bytes(b'1')
        (self.central / 'guidance-8.md').write_bytes(b'unrelated central policy')
        (self.worker / 'last-block-8').write_bytes(b'unrelated worker result')
        before, result = self.exchange(sg.snapshot(self.central, 'khalidWorks'))
        self.assertEqual(set(result['pull']['record_conflicts']), {'fixcount-7'})
        self.assertNotIn('fixcount-7', result['push']['files'])
        self.assertIn('last-block-8', result['push']['files'])
        sg.install(self.worker, result['pull'], before)
        self.assertEqual((self.worker / 'fixcount-7').read_bytes(), b'99')
        copies = list((self.worker / '.state-conflicts').rglob('fixcount-7'))
        self.assertEqual({p.read_bytes() for p in copies}, {b'99', b'1'})
        self.assertEqual((self.worker / 'guidance-8.md').read_bytes(), b'unrelated central policy')

    def test_one_sided_unknown_worker_counter_is_history_not_central_budget_authority(self):
        (self.worker / 'fixcount-7').write_bytes(b'99')
        _, result = self.exchange(sg.snapshot(self.central, 'khalidWorks'))
        self.assertIn('fixcount-7', result['pull']['record_conflicts'])
        self.assertNotIn('fixcount-7', result['push']['files'])
        self.assertNotIn('fixcount-7', result['pull']['deleted'])

    def test_actual_adopted_source_derives_count_instead_of_copying_raw_scalar(self):
        self.source(3)
        (self.central / 'fixcount-7').write_bytes(b'0\n')
        source = sg.snapshot(self.central, 'khalidWorks')
        self.assertTrue(ready(self.central, 7))
        self.assertEqual(base64.b64decode(source['files']['fixcount-7']['data']), b'3\n')
        self.assertEqual(source['counter_projections']['7']['count'], 3)
        self.install(source)
        self.assertEqual((self.worker / 'fixcount-7').read_bytes(), b'3\n')
        receipt = json.loads((self.worker / '.counter-projections/7.json').read_bytes())
        self.assertEqual(receipt['projection'], source['counter_projections']['7'])

    def test_actual_fresh_creation_validator_issues_zero_projection_without_scalar_fallback(self):
        from sup.tests.test_repair_creation_contract import Creation
        fixture = Creation(); fixture.setUp(); self.addCleanup(fixture.doCleanups)
        fixture.create()
        self.assertTrue(ready(fixture.state, 7))
        (fixture.state / 'fixcount-7').write_bytes(b'99\n')
        source = sg.snapshot(fixture.state, 'khalidWorks')
        self.assertEqual(source['counter_projections']['7']['count'], 0)
        self.assertEqual(base64.b64decode(source['files']['fixcount-7']['data']), b'0\n')
        self.assertEqual(len(fixture.posts()), 1)

    def test_ready_account_alone_does_not_overwrite_foreign_legacy_worker_counter(self):
        source = self.source(1)
        (self.worker / 'fixcount-7').write_bytes(b'99')
        result = self.install(source)
        self.assertIn('fixcount-7', result['pull']['record_conflicts'])
        self.assertEqual((self.worker / 'fixcount-7').read_bytes(), b'99')
        self.assertFalse((self.worker / '.counter-projections/7.json').exists())
        # A later copied central lifecycle cannot turn foreign99 into old-derived1.
        again = self.install(source)
        self.assertIn('fixcount-7', again['pull']['record_conflicts'])
        self.assertEqual((self.worker / 'fixcount-7').read_bytes(), b'99')

    def test_exact_reviewed_migration_covers_worker_hash_without_choosing_max(self):
        (self.central / 'fixcount-7').write_bytes(b'1')
        (self.worker / 'fixcount-7').write_bytes(b'99')
        source = reviewed_counter_manifest(self.central, self.worker, {'fixcount-7': b'1'})
        sg.install(self.worker, source, self.local(), exact_pr=7)
        self.assertEqual((self.worker / 'fixcount-7').read_bytes(), b'1\n')
        backups = [json.loads(p.read_text()) for p in (self.worker / '.state-conflicts').rglob('*.json')]
        self.assertTrue(any('fixcount-7' in row['versions']['local'] and
                            base64.b64decode(row['versions']['local']['fixcount-7']['data']) == b'99' for row in backups))

    def test_stale_migration_hash_and_bare_exact_pr_cannot_erase_changed_worker_bytes(self):
        (self.central / 'fixcount-7').write_bytes(b'1')
        (self.worker / 'fixcount-7').write_bytes(b'99')
        source = reviewed_counter_manifest(self.central, self.worker, {'fixcount-7': b'1'})
        (self.worker / 'fixcount-7').write_bytes(b'100')
        with self.assertRaisesRegex(ValueError, 'reviewed migration or exact prior'):
            sg.install(self.worker, source, self.local(), exact_pr=7)
        raw = b'1'; incoming = dict(version=1, files={'fixcount-7': dict(data=base64.b64encode(raw).decode(), sha256=sg.sha(raw))})
        with self.assertRaisesRegex(ValueError, 'bare counter replacement'):
            sg.install(self.worker, incoming, self.local(), exact_pr=7)
        self.assertEqual((self.worker / 'fixcount-7').read_bytes(), b'100')

    def seeded(self):
        attempts = credit.seed(self.central_root, baseline=1, attempts=2)
        source = sg.snapshot(self.central, 'khalidWorks')
        self.assertEqual(source['counter_projections']['7']['count'], 3)
        self.install(source)
        return attempts

    def credited(self, attempts):
        path, sha = credit.credit_proof(self.central_root, attempts)
        result = credit.credit(self.central_root, path, sha)
        self.assertEqual(result.returncode, 0, result.stderr)
        return sg.snapshot(self.central, 'khalidWorks')

    def test_legitimate_credit_uses_reviewed_history_prefix_and_preserves_losing_source(self):
        attempts = self.seeded()
        source = self.credited(attempts[:1])
        self.assertEqual(source['counter_projections']['7']['count'], 2)
        result = self.install(source)
        self.assertNotIn('fixcount-7', result['pull']['record_conflicts'])
        self.assertEqual((self.worker / 'fixcount-7').read_bytes(), b'2\n')
        receipt = json.loads((self.worker / '.counter-projections/7.json').read_bytes())
        self.assertEqual(len(receipt['ledger']['credits']), 1)
        backups = [json.loads(p.read_text()) for p in (self.worker / '.state-conflicts').rglob('*.json')]
        self.assertTrue(any('fixcount-7' in row['versions']['local'] and
                            base64.b64decode(row['versions']['local']['fixcount-7']['data']) == b'3\n' for row in backups))

    def test_missing_or_forged_credit_proof_never_grants_lower_projection(self):
        for fault in ('missing', 'changed-bytes'):
            with self.subTest(fault=fault):
                # Separate actual fixtures prevent one tampered source blessing another.
                case = CounterProjection(); case.setUp(); self.addCleanup(case.doCleanups)
                attempts = case.seeded(); case.credited(attempts[:1])
                path = case.central / 'pr-lifecycle-7.json'; row = json.loads(path.read_bytes())
                sha = row['rounds']['credits'][0]['request']['proof_sha256']
                if fault == 'missing': row['maintenance_proofs'].pop(sha)
                else: row['maintenance_proofs'][sha] = b'changed reviewed bytes'.hex()
                path.write_text(json.dumps(row))
                source = sg.snapshot(case.central, 'khalidWorks')
                self.assertNotIn('7', source['counter_projections'])
                _, result = case.exchange(source)
                self.assertIn('fixcount-7', result['pull']['record_conflicts'])
                self.assertEqual((case.worker / 'fixcount-7').read_bytes(), b'3\n')

    def test_worker_forged_prior_count_cannot_fit_actual_central_history(self):
        source = self.source(1)
        (self.worker / 'fixcount-7').write_bytes(b'99\n')
        local = self.local(); proof = copy.deepcopy(source['counter_projections']['7'])
        ledger = json.loads(base64.b64decode(source['files']['pr-lifecycle-7.json']['data']))['rounds']
        ledger['baseline'] = 99
        proof.update(count=99, ledger_sha256=digest(ledger), sha256=sg.sha(b'99\n'))
        local['counter_receipts'] = {'7': dict(schema='repair-counter-receipt/v1', pr=7, projection=proof, ledger=ledger)}
        local['counter_projections'] = {'7': proof}  # Worker metadata grants nothing.
        result = sg.exchange(local, source)
        self.assertIn('fixcount-7', result['pull']['record_conflicts'])
        self.assertNotIn('fixcount-7', result['push']['files'])

    def test_stale_source_hash_or_forged_projection_metadata_is_rejected(self):
        source = self.source(1)
        for field in ('count', 'lifecycle_sha256', 'ledger_sha256', 'source_sha256'):
            bad = copy.deepcopy(source)
            bad['counter_projections']['7'][field] = 99 if field == 'count' else 'f' * 64
            # Keep both transport representations consistent so the actual
            # field validator, not the redundancy check, rejects the forgery.
            bad['files']['counter-projections/7.json']=old_record(json.dumps(
                bad['counter_projections']['7'],sort_keys=True,separators=(',',':')).encode())
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'projection proof differs'):
                self.exchange(bad)
        self.assertFalse((self.worker / 'fixcount-7').exists())

    def test_central_receive_rejects_worker_counter_and_metadata_even_with_forged_host(self):
        source = self.source(1)
        current = sg.snapshot(self.central, 'khalidWorks')
        current['host'] = 'sknana'  # Request JSON cannot select the central receive role.
        for incoming in (dict(version=1, files={'fixcount-7': source['files']['fixcount-7']}),
                         dict(version=1, files={}, counter_projections=source['counter_projections']),
                         dict(version=1, files={'pr-lifecycle-7.json':source['files']['pr-lifecycle-7.json']}),
                         dict(version=1, files={'counter-projections/7.json':source['files']['counter-projections/7.json']})):
            with self.subTest(incoming=incoming), self.assertRaisesRegex(ValueError, 'worker cannot publish counter authority'):
                sg.install(self.central, incoming, current, worker_output=True)
        self.assertEqual((self.central / 'fixcount-7').read_bytes(), b'1\n')

    def test_central_dispatcher_refuses_worker_exact_install_before_any_child(self):
        import sync_dispatch
        command=shlex.join(['python3','/home/khalid/work/baloot-autopilot3/sup/sync_result.py',
                            'install-exact','/tmp/private-state','/tmp/private-manifest',
                            '7','a'*64,'b'*64])
        with patch('sync_dispatch.subprocess.call') as launch:
            with self.assertRaisesRegex(ValueError,'unreviewed remote sync operation'):
                sync_dispatch.dispatch(command)
            launch.assert_not_called()

    def test_hidden_receipts_never_become_transfer_or_revision_authority(self):
        self.install(self.source(1))
        before = self.local(); revision8 = sg.pr_revision(before, 8)
        receipt = self.worker / '.counter-projections/7.json'
        value = json.loads(receipt.read_bytes()); value['untrusted-extra'] = 'worker request'
        receipt.write_text(json.dumps(value))
        after = self.local()
        self.assertEqual(before['files'], after['files'])
        self.assertEqual(before['revision'], after['revision'])
        self.assertEqual(revision8, sg.pr_revision(after, 8))
        self.assertFalse(sg.selected('.counter-projections/7.json'))
        forged = dict(version=1, files={'.counter-projections/7.json': dict(data=base64.b64encode(b'{}').decode(), sha256=sg.sha(b'{}'))})
        with self.assertRaisesRegex(ValueError, 'unsafe state member'):
            sg.install(self.worker, forged, after)
        with self.assertRaisesRegex(ValueError, 'host-local'):
            sg.install(self.worker, dict(version=1, files={}, counter_receipts={}), after)

    def test_acknowledged_legacy_delete_still_defers_under_live_custody_and_preserves_bytes(self):
        name = 'fixcount-7'; raw = b'accepted'
        incoming = dict(version=1, files={name: dict(data=base64.b64encode(raw).decode(), sha256=sg.sha(raw))})
        sg.install(self.worker, incoming, self.local())
        (self.worker / 'working-7').write_text('active')
        (self.worker / name).write_bytes(b'local changes')
        before = self.local(); previous = sg.transfer_receipt(self.worker)['received_hashes']
        pull = sg.exchange(before, sg.snapshot(self.central, 'khalidWorks'), previous)['pull']
        sg.install(self.worker, pull, before)
        self.assertIn(name, sg.transfer_receipt(self.worker)['pending_deletions'])
        self.assertEqual((self.worker / name).read_bytes(), b'local changes')
        (self.worker / 'working-7').unlink()
        before = self.local()
        pull = sg.exchange(before, sg.snapshot(self.central, 'khalidWorks'), previous)['pull']
        sg.install(self.worker, pull, before)
        self.assertFalse((self.worker / name).exists())
        self.assertIn(b'local changes', {p.read_bytes() for p in (self.worker / '.state-conflicts').rglob(name)})

    def test_exact_authority_export_carries_proof_without_top_level_metadata(self):
        from sync_result import authority_files
        source = self.source(1)
        exact = dict(version=1, files=authority_files(source, 7))
        self.assertIn('counter-projections/7.json', exact['files'])
        self.assertNotIn('counter_projections', exact)
        sg.install(self.worker, exact, self.local(), exact_pr=7)
        self.assertEqual((self.worker / 'fixcount-7').read_bytes(), b'1\n')
        self.assertTrue((self.worker / '.counter-projections/7.json').exists())
        without = dict(source['files']); without.pop('counter-projections/7.json')
        self.assertEqual(sg.revision(without), source['revision'])
        self.assertEqual(sg.pr_revision(source, 8), sg.pr_revision(dict(files=without), 8))

    def test_prefix_rejects_changed_steps_completion_and_forged_credit(self):
        attempts = self.seeded()
        old = self.local()['counter_receipts']['7']
        current = self.credited(attempts[:1])
        for fault in ('steps', 'completion', 'credits'):
            receipt = copy.deepcopy(old)
            ledger = receipt['ledger']
            if fault == 'steps':
                ledger['attempts'][0]['steps'][0]['prompt_sha256'] = 'f' * 64
            elif fault == 'completion':
                ledger['attempts'][0]['completion']['head'] = 'f' * 40
            else:
                request = dict(attempts=[], reason='unreviewed credit', proof_sha256='f' * 64, checkpoint='')
                ledger['credits'] = [dict(id=digest(request), request=request, lease={})]
            receipt['projection']['ledger_sha256'] = digest(ledger)
            local = dict(files={'fixcount-7':old_record(b'3\n')}, counter_receipts={'7':receipt})
            result = sg.exchange(local, current)
            with self.subTest(fault=fault):
                self.assertIn('fixcount-7', result['pull']['record_conflicts'])
                self.assertNotIn('fixcount-7', result['pull']['files'])

    def test_central_reader_derives_counter_and_keeps_legacy_shape_without_account(self):
        (self.central / 'evidence-7.md').write_bytes(b'private external evidence input')
        (self.central / 'fixcount-7').write_bytes(b'1')
        from sup import decision_inventory; (self.central / 'decision-inventory.json').write_text(json.dumps(decision_inventory.snapshot_locked(self.central)))
        env = dict(os.environ, PYTHONPATH=str(Path(sg.__file__).parent))
        def collect():
            return subprocess.run([sys.executable,'-B',str(Path(sg.__file__).parent/'claim_snapshot.py'),
                                   'central-snapshot',str(self.central),'7'],env=env,capture_output=True,text=True,timeout=10)
        legacy = collect(); self.assertEqual(legacy.returncode,0,legacy.stderr)
        value = json.loads(legacy.stdout)
        self.assertEqual(set(value), {'pr','records','sha256'})
        self.assertIsNone(value['records']['counter-projections/7.json'])
        adopted(self.central, baseline=1)
        (self.central / 'fixcount-7').write_bytes(b'99\n')
        actual = collect(); self.assertEqual(actual.returncode,0,actual.stderr)
        value = json.loads(actual.stdout)
        self.assertIn('counter-projections/7.json', value['records'])
        self.assertEqual(base64.b64decode(value['records']['fixcount-7']['data']), b'1\n')

    def test_claim_refresh_cannot_erase_foreign_numeric_counter_or_accept_foreign_metadata(self):
        import claim_snapshot
        from repair_projection import claim_source
        self.source(1)
        (self.worker / 'fixcount-7').write_bytes(b'99')
        values = {'evidence-7.md':dict(old_record(b'private evidence'),mtime_ns=1),
                  'evidence-7.md.identity.json':None}
        values = claim_source(self.central,7,values)
        payload = dict(pr='7',records=values,sha256=claim_snapshot.digest(json.dumps(values,sort_keys=True).encode()))
        path=self.root/'claim.json';path.write_text(json.dumps(payload))
        with self.assertRaisesRegex(ValueError,'reviewed migration or exact prior'):
            claim_snapshot.install(path,self.worker,7)
        self.assertEqual((self.worker/'fixcount-7').read_bytes(),b'99')
        payload['counter_projections']={};path.write_text(json.dumps(payload))
        with self.assertRaisesRegex(ValueError,'snapshot revision mismatch'):
            claim_snapshot.install(path,self.worker,7)
        self.assertEqual((self.worker/'fixcount-7').read_bytes(),b'99')

    def test_claim_refresh_bare_ledger_without_projection_cannot_create_budget_authority(self):
        import claim_snapshot
        source=self.source(1)
        values={'evidence-7.md':dict(old_record(b'private evidence'),mtime_ns=1),'evidence-7.md.identity.json':None,
                'fixcount-7':dict(source['files']['fixcount-7'],mtime_ns=1),
                'pr-lifecycle-7.json':dict(source['files']['pr-lifecycle-7.json'],mtime_ns=1)}
        payload=dict(pr='7',records=values,sha256=claim_snapshot.digest(json.dumps(values,sort_keys=True).encode()))
        path=self.root/'bare-ledger-claim.json';path.write_text(json.dumps(payload))
        with self.assertRaisesRegex(ValueError,'accounting source cannot downgrade without proof'):
            claim_snapshot.install(path,self.worker,7)
        self.assertFalse((self.worker/'fixcount-7').exists())
        self.assertFalse((self.worker/'pr-lifecycle-7.json').exists())

    def test_claim_refresh_reviewed_migration_retains_exact_losing_counter_bytes(self):
        import claim_snapshot
        from repair_projection import claim_source
        (self.central/'fixcount-7').write_bytes(b'1');(self.worker/'fixcount-7').write_bytes(b'99')
        adopted(self.central,worker=self.worker)
        values={'evidence-7.md':dict(old_record(b'private evidence'),mtime_ns=1),'evidence-7.md.identity.json':None}
        values=claim_source(self.central,7,values)
        payload=dict(pr='7',records=values,sha256=claim_snapshot.digest(json.dumps(values,sort_keys=True).encode()))
        path=self.root/'claim.json';path.write_text(json.dumps(payload))
        claim_snapshot.install(path,self.worker,7)
        self.assertEqual((self.worker/'fixcount-7').read_bytes(),b'1\n')
        backups=[json.loads(p.read_text()) for p in (self.worker/'.state-conflicts').rglob('*.json')]
        self.assertTrue(any(base64.b64decode(row['versions']['local']['fixcount-7']['data'])==b'99'
                            for row in backups if 'fixcount-7' in row['versions']['local']))

    def test_dispatcher_denies_remote_pull_roles_and_budget_mutating_helpers(self):
        import sync_dispatch
        commands={'state_generation.py':('install','baseline','exchange'),
                  'sync_result.py':('install-exact','record-peer','publish'),
                  'decision_inventory.py':('reconcile','publish')}
        for helper,operations in commands.items():
            for operation in operations:
                command='python3 /home/khalid/work/baloot-autopilot3/sup/'+helper+' '+operation+' /tmp/request'
                with self.subTest(helper=helper,operation=operation),patch.object(sync_dispatch.subprocess,'call') as call:
                    with self.assertRaisesRegex(ValueError,'unreviewed remote sync operation'):
                        sync_dispatch.dispatch(command)
                    call.assert_not_called()
        with patch.object(sync_dispatch.subprocess,'call',return_value=0) as call:
            for helper,operation in (('state_generation.py','snapshot'),('state_generation.py','receive'),
                                     ('sync_result.py','export-exact'),('decision_inventory.py','snapshot')):
                self.assertEqual(sync_dispatch.dispatch('python3 /home/khalid/work/baloot-autopilot3/sup/'+helper+' '+operation+' /tmp/request'),0)
            self.assertEqual(call.call_count,4)

    def test_dispatcher_pinned_payload_cannot_reverse_code_or_capacity_direction(self):
        import sync_dispatch
        from cmdlink.source import read_cmdlink
        source=read_cmdlink(Path(sg.__file__).parent/'cmdlink-worker.sh')
        payloads=[source.split(name+"=$(cat <<'PY'\n",1)[1].split('\nPY\n)',1)[0]
                  for name in ('AP3_SYNC_PY','AP3_CAPACITY_PY')]
        requests=[(payloads[0],['install','/home/khalid/work','/tmp/worker-archive']),
                  (payloads[1],['write','/home/khalid/work/baloot-autopilot3/baloot-state','khalidWorks']),
                  (payloads[1],['write','/tmp/foreign-state','sknana'])]
        for payload,args in requests:
            with self.subTest(args=args),self.assertRaisesRegex(ValueError,'unreviewed remote sync payload operation'):
                sync_dispatch.dispatch(shlex.join(['python3','-c',payload,*args]))

    def test_claim_scope_and_nested_grants_remain_ordinary_authority(self):
        import copy
        import claim_snapshot
        from repair_projection import claim_preflight, preflight
        names=('owner-scope-42','owner-grants/continue-42-'+'a'*64+'.json',
               'owner-grants/scope-42-'+'b'*64+'.json')
        raw=b'{}'
        values={name:dict(data=base64.b64encode(raw).decode(),sha256=hashlib.sha256(raw).hexdigest(),mtime_ns=0)
                for name in names}
        before={name:None for name in names}
        for name in names:
            claim_snapshot.member(self.worker,name,'42')
            self.assertTrue(sg.authoritative(name,'42'))
        checked=claim_preflight(self.worker,values,before)
        preflight(self.worker,copy.deepcopy(checked),dict(files={},counter_receipts={}))
        self.assertFalse(checked.get('counter_projections'))

    def test_standalone_legacy_copy_needs_no_accounting_package_and_keeps_unrelated_records(self):
        tools=self.root/'tools';tools.mkdir()
        source=Path(sg.__file__).parent
        for name in ('state_generation.py','pr_lifecycle.py'):
            shutil.copyfile(source/name,tools/name)
        shutil.copytree(source/'repair_projection',tools/'repair_projection')
        shutil.copytree(source/'state_generation_parts',tools/'state_generation_parts')
        self.assertFalse((tools/'repair_lifecycle').exists())
        (self.worker/'fixcount-7').write_bytes(b'99')
        (self.central/'fixcount-7').write_bytes(b'1');(self.central/'guidance-8.md').write_bytes(b'unrelated policy')
        (self.central/'pr-lifecycle-7.json').write_text(json.dumps(dict(rounds={})))
        env=dict(os.environ,PYTHONPATH='',BALOOT_HOST='sknana')
        def run(operation,*args,payload=None):
            return subprocess.run([sys.executable,str(tools/'state_generation.py'),operation,str(self.worker),*args],
                                  input=payload,cwd=tools,env=env,capture_output=True,text=True,timeout=10)
        before=run('snapshot','sknana');self.assertEqual(before.returncode,0,before.stderr)
        remote=sg.snapshot(self.central,'khalidWorks')
        result=run('exchange','sknana',payload=json.dumps(remote));self.assertEqual(result.returncode,0,result.stderr)
        pull=json.loads(result.stdout)['pull']
        self.assertIn('fixcount-7',pull['record_conflicts'])
        baseline=tools/'baseline.json';baseline.write_text(before.stdout)
        installed=run('install',str(baseline),payload=json.dumps(pull));self.assertEqual(installed.returncode,0,installed.stderr)
        self.assertEqual((self.worker/'fixcount-7').read_bytes(),b'99')
        self.assertEqual((self.worker/'guidance-8.md').read_bytes(),b'unrelated policy')


def old_record(raw):
    return dict(data=base64.b64encode(raw).decode(),sha256=sg.sha(raw))


if __name__ == '__main__':
    unittest.main()
