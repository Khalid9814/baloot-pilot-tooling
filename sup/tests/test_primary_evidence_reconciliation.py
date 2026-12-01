import base64
import hashlib
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SUP = ROOT / 'sup'
if str(SUP) not in sys.path:
    sys.path.insert(0, str(SUP))

import state_generation as sg
import sync_result
from primary_evidence_parts import evidence


class PrimaryEvidenceReconciliation(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def publish(self, state, run, transcript):
        state.mkdir(exist_ok=True)
        (state / 'evidence').mkdir(exist_ok=True)
        evidence.publish(state, 8, 'a' * 40, run, transcript)

    def exact_manifest(self, state, pr=8):
        record = sg.snapshot(state)
        requested = sg.pr_revision(record, pr)
        with patch('code_generation.source_generation', return_value={'generation': 'g'}):
            with patch.object(sync_result, 'authority_code', return_value='code'):
                return sync_result.export_exact(state, pr, requested, 'g'), requested

    def test_exchange_uploads_every_tuple_referenced_by_pushed_index(self):
        worker = self.root / 'worker'
        central = self.root / 'central'
        self.publish(worker, 'shared-run', b'shared')
        self.publish(central, 'shared-run', b'shared')
        self.publish(worker, 'worker-run', b'worker')

        exchange = sg.exchange(sg.snapshot(worker), sg.snapshot(central))
        for direction, source in (('push', worker), ('pull', central)):
            files = exchange[direction]['files']
            if 'evidence/index.sqlite3' not in files:
                continue
            database = files['evidence/index.sqlite3']
            raw = base64.b64decode(database['data'], validate=True)
            rows = evidence.transferred_rows(raw, source)
            tuples = evidence.tuple_digests(rows)
            missing = sorted(set(tuples) - files.keys())

            self.assertEqual(missing, [])

    def test_exchange_refuses_index_without_source_tuple_exactly(self):
        state = self.root / 'state'
        self.publish(state, 'shared-run', b'shared')
        record = sg.snapshot(state)
        database = record['files']['evidence/index.sqlite3']
        tuple_name = 'evidence/8/' + 'a' * 40 + '/shared-run/transcript.md'
        source = dict(record, files=dict(record['files']))
        del source['files'][tuple_name]
        manifest = {'evidence/index.sqlite3': database}

        with self.assertRaises(ValueError) as error:
            sg._state_policy.IndexTransfer.complete_manifest(
                vars(sg), manifest, source, {'files': {}},
            )

        self.assertEqual(str(error.exception), 'indexed evidence tuple incomplete or stale')

    def test_exact_install_preserves_worker_only_run_and_artifacts(self):
        central = self.root / 'central'
        worker = self.root / 'worker'
        self.publish(central, 'central-run', b'central')
        self.publish(worker, 'worker-run', b'worker')
        manifest, requested = self.exact_manifest(central)

        with patch.object(sync_result, 'check_exact_code'):
            installed = sync_result.install_exact(worker, manifest, 8, requested, 'g')

        transcript = 'evidence/8/' + 'a' * 40 + '/worker-run/transcript.md'
        self.assertIn(transcript, installed['files'])
        self.assertNotIn(transcript, installed['reconciliation']['pending_deletions'])
        with sqlite3.connect(worker / 'evidence' / 'index.sqlite3') as connection:
            runs = connection.execute('SELECT run FROM evidence ORDER BY run').fetchall()
        self.assertEqual(runs, [('central-run',), ('worker-run',)])

    def test_exact_install_defers_index_with_owned_tuple_members(self):
        central = self.root / 'central'
        worker = self.root / 'worker'
        self.publish(central, 'central-run', b'central')
        worker.mkdir()
        (worker / 'evidence').mkdir()
        manifest, requested = self.exact_manifest(central)
        (worker / 'claimlock-8').touch()

        with patch.object(sync_result, 'check_exact_code'):
            installed = sync_result.install_exact(worker, manifest, 8, requested, 'g')

        tuple_name = 'evidence/8/' + 'a' * 40 + '/central-run/transcript.md'
        self.assertIn('evidence/index.sqlite3', installed['reconciliation']['deferred'])
        self.assertIn(tuple_name, installed['reconciliation']['deferred'])
        self.assertNotIn('evidence/index.sqlite3', installed['files'])
        self.assertNotIn(tuple_name, installed['files'])
        self.assertFalse((worker / 'evidence' / 'index.sqlite3').exists())

    def test_deferred_tuple_defers_the_complete_index_group(self):
        state = self.root / 'state'
        self.publish(state, 'shared-run', b'shared')
        record = sg.snapshot(state)
        tuple_name = 'evidence/8/' + 'a' * 40 + '/shared-run/transcript.md'
        deferred = {tuple_name}

        group = sg._state_policy.IndexTransfer.reconcile_install(
            vars(sg), record, record, deferred,
        )

        self.assertEqual(group, {tuple_name, tuple_name.replace('transcript.md', 'identity.json')})
        self.assertIn('evidence/index.sqlite3', deferred)
        self.assertTrue(group <= deferred)
