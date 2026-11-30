"""Strict rollout receipt parsing and validation regressions."""
import hashlib
import io
import json
import os
from pathlib import Path
import queue
import shutil
import stat
import subprocess
import threading
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import sys

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from sup.tests import owner_fixture
from owner_worker import rollout


CAP = 16384
INVALID = 'owner rollout receipt invalid'


class RolloutReceipt(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.paths = owner_fixture.write(self.root)
        self.state = self.root / 'state'
        self.state.mkdir()
        self.path = self.state / 'owner-rollout-receipt.json'

    def canonical(self, value):
        return json.dumps(value, sort_keys=True, separators=(',', ':'),
                          ensure_ascii=False, allow_nan=False).encode('utf-8') + b'\n'

    def approval_fixture(self, *, stamp='2026-11-30T00:00:00Z', answer='اعتمد',
                         origin='central', marker=True):
        value = self.valid_payload()
        question = rollout.QUESTION.format(first='a' * 64, second='b' * 64,
                                           digest=value['readers_sha256'])
        telegram = ''
        if marker:
            telegram = (' TELEGRAM update_id=1 message_id=1 from=1 raw_sha256=' + 'a' * 64 +
                        ' question_sha256=' + hashlib.sha256(question.encode()).hexdigest())
        block = (f'- {stamp} OWNER chat R{telegram} Question: «{question}» '
                 f'Answer verbatim: «{answer}»')
        value['owner_approval']['reference'] = 'ledger:2026-11-30T00:00:00Z#L2312'
        value['owner_approval']['block_sha256'] = hashlib.sha256(block.encode()).hexdigest()
        value['owner_approval']['question_sha256'] = hashlib.sha256(question.encode()).hexdigest()
        row = ['1', '2312-2312', 'a' * 64, 'c' * 64, json.dumps(block), origin]
        return value, row

    def valid_payload(self):
        readers = ['sup/owner_worker/ingress.py']
        return {
            'schema': 1,
            'generations': {'khalidWorks': 'a' * 64, 'sknana': 'b' * 64},
            'chain_head': 'c' * 64,
            'row_count': 15,
            'readers': readers,
            'readers_sha256': hashlib.sha256(self.canonical(readers)[:-1]).hexdigest(),
            'owner_approval': {'reference': 'ledger:2026-11-30T00:00:00Z#L2312',
                               'block_sha256': 'd' * 64, 'question_sha256': 'e' * 64},
        }

    def test_receipt_read_exact_cap_accepts_bytes(self):
        self.path.write_bytes(b' ' * CAP)
        with patch.object(rollout.records, 'read', return_value=b' ' * CAP) as reader:
            self.assertEqual(rollout.read_receipt(self.state), b' ' * CAP)
            reader.assert_called_once_with(self.path, CAP, missing=None)

    def test_receipt_read_cap_plus_one_refuses(self):
        with patch.object(rollout.records, 'read', return_value=b'x' * (CAP + 1)):
            with self.assertRaises(ValueError) as raised:
                rollout.read_receipt(self.state)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_file_kinds_refuse(self):
        target = self.root / 'target'
        target.write_bytes(self.canonical(self.valid_payload()))
        self.path.symlink_to(target)
        with self.assertRaises(ValueError) as raised:
            rollout.read_receipt(self.state)
        self.assertEqual(str(raised.exception), INVALID)
        self.path.unlink()
        self.path.symlink_to(self.root / 'absent')
        with self.assertRaises(ValueError) as raised:
            rollout.read_receipt(self.state)
        self.assertEqual(str(raised.exception), INVALID)
        self.path.unlink()
        self.path.mkdir()
        with self.assertRaises(ValueError) as raised:
            rollout.read_receipt(self.state)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_fifo_refuses_without_blocking(self):
        os.mkfifo(self.path)
        result = queue.Queue()

        def read_fifo():
            try:
                rollout.read_receipt(self.state)
            except Exception as error:
                result.put(error)

        thread = threading.Thread(target=read_fifo, daemon=True)
        thread.start()
        thread.join(2)
        self.assertFalse(thread.is_alive())
        raised = result.get_nowait()
        self.assertIsInstance(raised, ValueError)
        self.assertEqual(str(raised), INVALID)

    def test_receipt_invalid_utf8_inside_json_string_refuses(self):
        raw = self.canonical(self.valid_payload()).replace(b'2312', b'23\xff12')
        with self.assertRaises(ValueError) as raised:
            rollout.decode_receipt(raw)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_invalid_utf8_is_rejected_by_decoder(self):
        raw = self.canonical(self.valid_payload()).replace(b'2312', b'23\xff12')
        with patch.object(rollout.json, 'loads', return_value=self.valid_payload()) as parser:
            with patch.object(rollout, 'canonical', return_value=raw[:-1]):
                with self.assertRaises(ValueError) as raised:
                    rollout.decode_receipt(raw)
        self.assertEqual(str(raised.exception), INVALID)
        parser.assert_not_called()

    def test_receipt_valid_utf8_twin_accepts(self):
        value = self.valid_payload()
        value['owner_approval']['reference'] = 'référence'
        raw = self.canonical(value)
        self.assertEqual(rollout.decode_receipt(raw), value)

    def test_receipt_bom_refuses(self):
        with self.assertRaises(ValueError) as raised:
            rollout.decode_receipt(b'\xef\xbb\xbf' + self.canonical(self.valid_payload()))
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_bom_rejected_before_json(self):
        raw = b'\xef\xbb\xbf' + self.canonical(self.valid_payload())
        with patch.object(rollout.json, 'loads', return_value=self.valid_payload()) as parser:
            with patch.object(rollout, 'canonical', return_value=raw[:-1]):
                with self.assertRaises(ValueError) as raised:
                    rollout.decode_receipt(raw)
        self.assertEqual(str(raised.exception), INVALID)
        parser.assert_not_called()

    def test_receipt_utf16_refuses(self):
        raw = self.canonical(self.valid_payload()).decode().encode('utf-16')
        with self.assertRaises(ValueError) as raised:
            rollout.decode_receipt(raw)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_utf16_rejected_by_utf8_decoder(self):
        raw = self.canonical(self.valid_payload()).decode().encode('utf-16')
        with patch.object(rollout.json, 'loads', return_value=self.valid_payload()) as parser:
            with patch.object(rollout, 'canonical', return_value=raw[:-1]):
                with self.assertRaises(ValueError) as raised:
                    rollout.decode_receipt(raw)
        self.assertEqual(str(raised.exception), INVALID)
        parser.assert_not_called()

    def test_receipt_empty_file_refuses(self):
        self.path.write_bytes(b'')
        with self.assertRaises(ValueError) as raised:
            rollout.read_receipt(self.state)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_state_root_symlink_refuses(self):
        target = self.root / 'state-target'
        target.mkdir()
        self.state.rmdir()
        self.state.symlink_to(target, target_is_directory=True)
        with self.assertRaises(ValueError) as raised:
            rollout.read_receipt(self.state)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_empty_and_non_object_roots_refuse(self):
        for raw in (b'', b'[]\n', b'null\n'):
            with self.subTest(raw=raw), self.assertRaises(ValueError) as raised:
                rollout.decode_receipt(raw)
            self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_empty_json_rejected_before_parser(self):
        with patch.object(rollout.json, 'loads', return_value=self.valid_payload()) as parser:
            with self.assertRaises(ValueError) as raised:
                rollout.decode_receipt(b'')
        self.assertEqual(str(raised.exception), INVALID)
        parser.assert_not_called()

    def test_receipt_noncanonical_bytes_refuse(self):
        raw = self.canonical(self.valid_payload()).replace(b':', b': ')
        with self.assertRaises(ValueError) as raised:
            rollout.decode_receipt(raw)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_custom_reader_absence_is_missing(self):
        def reader(path, *, missing):
            return b'' if missing == b'' else None

        self.assertIsNone(rollout.read_receipt(self.state, read_file=reader))

    def test_receipt_deep_json_refuses_exactly(self):
        with self.assertRaises(ValueError) as raised:
            rollout.decode_receipt(b'{"x":' * 100000 + b'0' + b'}' * 100000)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_duplicate_key_refuses(self):
        with self.assertRaises(ValueError) as raised:
            rollout.decode_receipt(b'{"schema":1,"schema":1}\n')
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_duplicate_full_record_rejected_by_hook(self):
        value = self.valid_payload()
        raw = self.canonical(value).replace(b'"schema":1', b'"schema":1,"schema":1')
        with patch.object(rollout, 'canonical', return_value=raw[:-1]):
            with self.assertRaises(ValueError) as raised:
                rollout.decode_receipt(raw)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_nonfinite_refuses(self):
        with self.assertRaises(ValueError) as raised:
            rollout.decode_receipt(b'{"schema":NaN}\n')
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_nonfinite_rejected_by_parse_hook(self):
        raw = b'{"schema":NaN}\n'
        with patch.object(rollout, 'validate_schema'):
            with patch.object(rollout, 'canonical', return_value=raw[:-1]):
                with self.assertRaises(ValueError) as raised:
                    rollout.decode_receipt(raw)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_schema_is_exact(self):
        value = self.valid_payload()
        missing = {key: item for key, item in value.items() if key != 'chain_head'}
        bad_path = {**value, 'readers': ['.']}
        for changed in ({**value, 'extra': 1}, missing, bad_path):
            with self.subTest(changed=changed), self.assertRaises(ValueError) as raised:
                rollout.validate_schema(changed)
            self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_schema_rejects_boolean_schema(self):
        value = self.valid_payload()
        value['schema'] = True
        with self.assertRaises(ValueError) as raised:
            rollout.validate_schema(value)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_schema_rejects_integer_valued_floats(self):
        for field, value in (('schema', 1.0), ('row_count', 5.0)):
            payload = self.valid_payload()
            payload[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError) as raised:
                rollout.validate_schema(payload)
            self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_schema_rejects_unsorted_readers(self):
        value = self.valid_payload()
        value['readers'] = ['sup/z.py', 'sup/a.py']
        with self.assertRaises(ValueError) as raised:
            rollout.validate_schema(value)
        self.assertEqual(str(raised.exception), INVALID)

    def test_reader_set_contains_rollout_module(self):
        readers = rollout.reader_set(SUP.parent)
        tree = Path(self.temp.name) / 'git-copy'
        shutil.copytree(SUP.parent, tree, ignore=shutil.ignore_patterns('.git', '__pycache__'))
        subprocess.run(['git', 'init', '-q'], check=True, cwd=tree)
        subprocess.run(['git', 'add', '-A', '-f'], check=True, cwd=tree)
        expression = (r'owner-ledger-chain|owner_chain_evidence|owner-answers\.chain|'
                      r'OWNER_CHAIN|from plan_owner import|\bCHAIN\b|\bOwner\(')
        result = subprocess.run(
            ['git', 'grep', '-lE', expression, '--', 'sup', 'companion', 'units',
             'gate.sh', 'prep.sh'], check=True, capture_output=True, text=True,
            cwd=tree)
        expected = {line for line in result.stdout.splitlines()
                    if '/tests/' not in line and not line.startswith('sup/tests/')}
        expected.add('sup/owner_worker/rollout.py')
        self.assertEqual(rollout.reader_set(tree), sorted(expected))
        self.assertEqual(readers, sorted(expected))
        self.assertIn('sup/owner_worker/rollout.py', readers)
        self.assertEqual(readers, sorted(readers))
        self.assertFalse(any(path.startswith('sup/tests/') for path in readers))

    def test_receipt_approval_row_ordinal_must_match(self):
        value, row = self.approval_fixture()
        row[0] = '2'
        with patch.object(rollout, '_inputs', return_value=('', '', [row], {})):
            with patch.object(rollout.owner_channel, 'require'):
                with self.assertRaises(ValueError) as raised:
                    rollout._approval(value, 'ledger', 'chain', 'plan', self.state)
        self.assertEqual(str(raised.exception), INVALID)

    def test_validate_receipt_requires_telegram_proof_for_selected_span(self):
        value, row = self.approval_fixture()
        value['row_count'] = 1
        raw = self.canonical(value)
        with patch.object(rollout, 'reader_set', return_value=value['readers']):
            with patch.object(rollout, '_inputs', return_value=('', '', [row], {})):
                with patch.object(rollout.owner_channel, 'require',
                                  side_effect=ValueError('telegram proof refused')) as require:
                    with self.assertRaises(ValueError) as raised:
                        rollout.validate_receipt(raw, 'ledger', 'chain', 'plan', self.state)
        self.assertEqual(str(raised.exception), INVALID)
        require.assert_called_once_with(json.loads(row[4]), [row], self.state,
                                        read_file=None, selected_span=row[1])

    def test_receipt_worker_approval_origin_refuses(self):
        value, row = self.approval_fixture(origin='worker')
        with patch.object(rollout, '_inputs', return_value=('', '', [row], {})):
            with patch.object(rollout.owner_channel, 'require'):
                with self.assertRaises(ValueError) as raised:
                    rollout._approval(value, 'ledger', 'chain', 'plan', self.state)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_approval_requires_telegram_marker(self):
        value, row = self.approval_fixture(marker=False)
        with patch.object(rollout, '_inputs', return_value=('', '', [row], {})):
            with patch.object(rollout.owner_channel, 'require'):
                with self.assertRaises(ValueError) as raised:
                    rollout._approval(value, 'ledger', 'chain', 'plan', self.state)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_approval_timestamp_must_match_reference(self):
        value, row = self.approval_fixture(stamp='2026-11-29T00:00:00Z')
        with patch.object(rollout, '_inputs', return_value=('', '', [row], {})):
            with patch.object(rollout.owner_channel, 'require'):
                with self.assertRaises(ValueError) as raised:
                    rollout._approval(value, 'ledger', 'chain', 'plan', self.state)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_approval_answer_must_be_affirmative(self):
        value, row = self.approval_fixture(answer='yes')
        with patch.object(rollout, '_inputs', return_value=('', '', [row], {})):
            with patch.object(rollout.owner_channel, 'require'):
                with self.assertRaises(ValueError) as raised:
                    rollout._approval(value, 'ledger', 'chain', 'plan', self.state)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_reader_digest_mismatch_refuses(self):
        value = self.valid_payload()
        value['readers_sha256'] = 'f' * 64
        rows = [[str(index), f'{index}-{index}', 'a' * 64,
                 ('c' * 64 if index == 15 else '1' * 64), '{}', 'central']
                for index in range(1, 16)]
        with patch.object(rollout, 'reader_set', return_value=value['readers']):
            with patch.object(rollout, '_approval', return_value=(rows, rows[-1])):
                with self.assertRaises(ValueError) as raised:
                    rollout.validate_receipt(self.canonical(value), self.paths['LEDGER'],
                                             self.paths['OWNER_CHAIN'], self.paths['OWNER_CHAIN_PLAN'],
                                             self.state)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_stale_reader_list_refuses_with_current_digest(self):
        current = rollout.reader_set(SUP.parent)
        value = self.valid_payload()
        value['row_count'] = 1
        value['readers'] = ['sup/old-reader.py']
        value['readers_sha256'] = hashlib.sha256(self.canonical(current)[:-1]).hexdigest()
        row = ['1', '2312-2312', 'a' * 64, 'c' * 64, '{}', 'central']
        with patch.object(rollout, 'reader_set', return_value=current):
            with patch.object(rollout, '_approval', return_value=([row], row)):
                with self.assertRaises(ValueError) as raised:
                    rollout.validate_receipt(self.canonical(value), 'ledger', 'chain',
                                             'plan', self.state)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_owner_approval_binding(self):
        value = self.valid_payload()
        question = rollout.QUESTION.format(first='a' * 64, second='b' * 64,
                                           digest=value['readers_sha256'])
        marker = (' TELEGRAM update_id=1 message_id=1 from=1 raw_sha256=' + 'a' * 64 +
                  ' question_sha256=' + hashlib.sha256(question.encode()).hexdigest())
        block = ('- 2026-11-30T00:00:00Z OWNER chat R' + marker +
                 ' Question: «' + question + '» Answer verbatim: «اعتمد»')
        value['owner_approval']['reference'] = 'ledger:2026-11-30T00:00:00Z#L2312'
        value['owner_approval']['block_sha256'] = hashlib.sha256(block.encode()).hexdigest()
        value['owner_approval']['question_sha256'] = hashlib.sha256(question.encode()).hexdigest()
        row = ['1', '2312-2312', 'a' * 64, 'c' * 64, json.dumps(block), 'central']
        with patch.object(rollout, '_inputs', return_value=('', '', [row], {})):
            with patch.object(rollout.owner_channel, 'require'):
                rollout._approval(value, 'ledger', 'chain', 'plan', self.state)
                value['owner_approval']['block_sha256'] = 'f' * 64
                with self.assertRaises(ValueError) as raised:
                    rollout._approval(value, 'ledger', 'chain', 'plan', self.state)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_question_digest_binding(self):
        value = self.valid_payload()
        question = rollout.QUESTION.format(first='a' * 64, second='b' * 64,
                                           digest=value['readers_sha256'])
        marker = (' TELEGRAM update_id=1 message_id=1 from=1 raw_sha256=' + 'a' * 64 +
                  ' question_sha256=' + hashlib.sha256(question.encode()).hexdigest())
        block = ('- 2026-11-30T00:00:00Z OWNER chat R' + marker +
                 ' Question: «' + question + '» Answer verbatim: «اعتمد»')
        value['owner_approval']['reference'] = 'ledger:2026-11-30T00:00:00Z#L2312'
        value['owner_approval']['block_sha256'] = hashlib.sha256(block.encode()).hexdigest()
        value['owner_approval']['question_sha256'] = 'f' * 64
        row = ['1', '2312-2312', 'a' * 64, 'c' * 64, json.dumps(block), 'central']
        with patch.object(rollout, '_inputs', return_value=('', '', [row], {})):
            with patch.object(rollout.owner_channel, 'require'):
                with self.assertRaises(ValueError) as raised:
                    rollout._approval(value, 'ledger', 'chain', 'plan', self.state)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_bad_approval_reference_refuses(self):
        value = self.valid_payload()
        value['owner_approval']['reference'] = 'not-a-ledger-reference'
        with self.assertRaises(ValueError) as raised:
            rollout._approval(value, 'ledger', 'chain', 'plan', self.state)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_approval_question_mismatch_refuses(self):
        value = self.valid_payload()
        question = rollout.QUESTION.format(first='a' * 64, second='b' * 64,
                                           digest=value['readers_sha256']) + ' altered'
        marker = (' TELEGRAM update_id=1 message_id=1 from=1 raw_sha256=' + 'a' * 64 +
                  ' question_sha256=' + hashlib.sha256(question.encode()).hexdigest())
        block = ('- 2026-11-30T00:00:00Z OWNER chat R' + marker +
                 ' Question: «' + question + '» Answer verbatim: «اعتمد»')
        value['owner_approval']['reference'] = 'ledger:2026-11-30T00:00:00Z#L2312'
        value['owner_approval']['block_sha256'] = hashlib.sha256(block.encode()).hexdigest()
        value['owner_approval']['question_sha256'] = hashlib.sha256(question.encode()).hexdigest()
        row = ['1', '2312-2312', 'a' * 64, 'c' * 64, json.dumps(block), 'central']
        with patch.object(rollout, '_inputs', return_value=('', '', [row], {})):
            with patch.object(rollout.owner_channel, 'require'):
                with self.assertRaises(ValueError) as raised:
                    rollout._approval(value, 'ledger', 'chain', 'plan', self.state)
        self.assertEqual(str(raised.exception), INVALID)

    def test_generation_requires_lowercase_sha256(self):
        with self.assertRaises(ValueError) as raised:
            rollout._generation('A' * 64)
        self.assertEqual(str(raised.exception),
                         'owner rollout generation must be lowercase SHA-256')

    def test_receipt_chain_head_mismatch_refuses(self):
        value = self.valid_payload()
        value['row_count'] = 15
        value['chain_head'] = 'f' * 64
        rows = [['%s' % index, f'{index}-{index}', 'a' * 64,
                 ('c' * 64 if index == 15 else '1' * 64), '{}', 'central']
                for index in range(1, 16)]
        with patch.object(rollout, 'reader_set', return_value=value['readers']):
            with patch.object(rollout, '_approval', return_value=(rows, rows[-1])):
                with self.assertRaises(ValueError) as raised:
                    rollout.validate_receipt(self.canonical(value), 'ledger', 'chain',
                                             'plan', self.state)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_row_count_mismatch_refuses(self):
        value = self.valid_payload()
        value['row_count'] = 14
        row = ['15', '2312-2312', 'a' * 64, 'c' * 64, '{}', 'central']
        rows = [row] * 15
        with patch.object(rollout, 'reader_set', return_value=value['readers']):
            with patch.object(rollout, '_approval', return_value=(rows, row)):
                with self.assertRaises(ValueError) as raised:
                    rollout.validate_receipt(self.canonical(value), 'ledger', 'chain',
                                             'plan', self.state)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_generation_mismatch_refuses(self):
        value = self.valid_payload()
        row = ['15', '2312-2312', 'a' * 64, 'c' * 64, '{}', 'central']
        rows = [row] * 15
        with patch.object(rollout, 'reader_set', return_value=value['readers']):
            with patch.object(rollout, '_approval', return_value=(rows, row)):
                with self.assertRaises(ValueError) as raised:
                    rollout.validate_receipt(self.canonical(value), 'ledger', 'chain',
                                             'plan', self.state, local_generation='f' * 64)
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_reader_set_mismatch_refuses(self):
        value = self.valid_payload()
        current = rollout.reader_set(SUP.parent)
        value['readers'] = current
        value['readers_sha256'] = 'f' * 64
        rows = [['%s' % index, f'{index}-{index}', 'a' * 64,
                 ('c' * 64 if index == 15 else '1' * 64), '{}', 'central']
                for index in range(1, 16)]
        with patch.object(rollout, 'reader_set', return_value=current):
            with patch.object(rollout, '_approval') as approval:
                with self.assertRaises(ValueError) as raised:
                    rollout.validate_receipt(self.canonical(value), 'ledger', 'chain',
                                             'plan', self.state)
        approval.assert_not_called()
        self.assertEqual(str(raised.exception), INVALID)

    def test_receipt_missing_is_only_absent_result(self):
        self.assertIsNone(rollout.read_receipt(self.state))

    def test_issue_and_install_canonical_receipt(self):
        first = 'a' * 64
        second = 'b' * 64
        readers = rollout.reader_set(SUP.parent)
        reader_digest = hashlib.sha256(self.canonical(readers)[:-1]).hexdigest()
        question = rollout.QUESTION.format(first=first, second=second,
                                           digest=reader_digest)
        marker = (' TELEGRAM update_id=1 message_id=1 from=1 raw_sha256=' + 'a' * 64 +
                  ' question_sha256=' + hashlib.sha256(question.encode()).hexdigest())
        block = ('- 2026-11-30T00:00:00Z OWNER chat R' + marker +
                 ' Question: «' + question + '» Answer verbatim: «اعتمد»')
        paths = owner_fixture.write(self.root, extra=block)
        reference = 'ledger:2026-11-30T00:00:00Z#L2312'
        with patch.object(rollout.owner_channel, 'require') as require:
            destination, digest = rollout.issue(first, second, reference,
                                               paths['LEDGER'], paths['OWNER_CHAIN'],
                                               paths['OWNER_CHAIN_PLAN'], self.state,
                                               root=SUP.parent)
            raw = destination.read_bytes()
            self.assertEqual(rollout.decode_receipt(raw)['row_count'], 15)
            self.assertEqual(digest, hashlib.sha256(raw).hexdigest())
            installed = self.root / 'installed'
            installed.mkdir()
            target = rollout.install(raw, second, paths['LEDGER'], paths['OWNER_CHAIN'],
                                      paths['OWNER_CHAIN_PLAN'], installed)
        self.assertEqual(require.call_count, 3)
        self.assertEqual([item.kwargs['selected_span'] for item in require.call_args_list],
                         ['2312-2312'] * 3)
        self.assertEqual(target.read_bytes(), raw)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)

    def test_issue_refuses_when_telegram_proof_fails(self):
        first = 'a' * 64
        second = 'b' * 64
        readers = rollout.reader_set(SUP.parent)
        reader_digest = hashlib.sha256(self.canonical(readers)[:-1]).hexdigest()
        question = rollout.QUESTION.format(first=first, second=second,
                                           digest=reader_digest)
        marker = (' TELEGRAM update_id=1 message_id=1 from=1 raw_sha256=' + 'a' * 64 +
                  ' question_sha256=' + hashlib.sha256(question.encode()).hexdigest())
        block = ('- 2026-11-30T00:00:00Z OWNER chat R' + marker +
                 ' Question: «' + question + '» Answer verbatim: «اعتمد»')
        paths = owner_fixture.write(self.root, extra=block)
        with patch.object(rollout, 'validate_receipt', return_value={}):
            with patch.object(rollout.owner_channel, 'require',
                              side_effect=ValueError('telegram proof refused')) as require:
                with self.assertRaises(ValueError) as raised:
                    rollout.issue(first, second, 'ledger:2026-11-30T00:00:00Z#L2312',
                                  paths['LEDGER'], paths['OWNER_CHAIN'],
                                  paths['OWNER_CHAIN_PLAN'], self.state, root=SUP.parent)
        self.assertEqual(str(raised.exception), 'telegram proof refused')
        require.assert_called_once_with(block, rollout._inputs(
            paths['LEDGER'], paths['OWNER_CHAIN'], paths['OWNER_CHAIN_PLAN'])[2],
            self.state, read_file=None, selected_span='2312-2312')

    def test_issue_cli_parses_and_prints_only_artifact_identity(self):
        output = io.StringIO()
        expected = f'{self.path} ' + 'f' * 64 + '\n'
        arguments = [
            '--ledger', self.paths['LEDGER'],
            '--chain', self.paths['OWNER_CHAIN'],
            '--plan', self.paths['OWNER_CHAIN_PLAN'],
            '--state', str(self.state),
            'issue',
            '--khalidworks-generation', 'a' * 64,
            '--sknana-generation', 'b' * 64,
            '--approval-reference', 'ledger:2026-11-30T00:00:00Z#L2312',
        ]
        with patch.object(rollout, 'issue', return_value=(self.path, 'f' * 64)):
            with redirect_stdout(output):
                self.assertEqual(rollout.main(arguments), 0)
        self.assertEqual(output.getvalue(), expected)


if __name__ == '__main__':
    unittest.main()
