"""Bound and validate pending owner journals before recovery."""
import json
import os
from pathlib import Path
import ast
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from sup.tests import owner_fixture

LIMIT = 256 * 1024
SHAPE_ERROR = ('owner plan must be an object with execution_policy.owner_answers_chain_seed as a list '
               'of objects containing string ledger_lines, block_sha256, and chain_sha256')


class OwnerRecordRecoveryBounds(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.paths = owner_fixture.write(self.root)
        self.journal = self.root / 'ledger.owner-record.pending.json'
        self.env = dict(os.environ, **self.paths, BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0',
                        PYTHONDONTWRITEBYTECODE='1')

    def cli(self, timeout=10, question='Authorize next?', answer='yes'):
        return subprocess.run([sys.executable, str(SUP / 'owner_record.py'), 'NEXT', question, answer],
                              env=self.env, capture_output=True, text=True, timeout=timeout)

    def assert_refused_unchanged(self, expected, *, answer='yes', journal=True, timeout=3):
        before = self.source_bytes()
        journal_before = self.journal.read_bytes() if self.journal.is_file() else None
        result = self.cli(timeout=timeout, answer=answer)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(expected, result.stderr)
        self.assertEqual(self.source_bytes(), before)
        if journal:
            self.assertTrue(self.journal.exists())
            if journal_before is not None:
                self.assertEqual(self.journal.read_bytes(), journal_before)
        else:
            self.assertFalse(self.journal.exists())

    def source_bytes(self):
        return tuple(Path(self.paths[key]).read_bytes() for key in
                     ('LEDGER', 'OWNER_CHAIN', 'OWNER_CHAIN_CHECKPOINT'))

    def pending(self, question='Authorize next?', answer='yes'):
        ledger_path = Path(self.paths['LEDGER'])
        chain_path = Path(self.paths['OWNER_CHAIN'])
        old = ledger_path.read_text()
        plan = json.loads(Path(self.paths['OWNER_CHAIN_PLAN']).read_text())
        from plan_owner import CHAIN
        head = CHAIN.verify(chain_path.read_text(), CHAIN.inventory(old, plan))
        stamp = '2026-11-20T00:00:00Z'
        block = f'- {stamp} OWNER chat NEXT Question: «{question}» Answer verbatim: «{answer}»'
        addition = block + '\n'
        return dict(before_length=len(old), before_sha256=CHAIN.digest(old),
                    after_sha256=CHAIN.digest(old + addition), addition=addition,
                    line=old.count('\n') + 1, stamp=stamp, head=head, block=block)

    def test_limit_plus_one_refuses_without_appending(self):
        raw = json.dumps(self.pending(), separators=(',', ':')).encode()
        self.assertLess(len(raw), LIMIT)
        self.journal.write_bytes(raw + b' ' * (LIMIT + 1 - len(raw)))
        self.assert_refused_unchanged('regular bounded repair record required: ledger.owner-record.pending.json')

    def test_exact_limit_valid_intent_recovers(self):
        raw = json.dumps(self.pending(), separators=(',', ':')).encode()
        self.assertLess(len(raw), LIMIT)
        self.journal.write_bytes(raw + b' ' * (LIMIT - len(raw)))
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.journal.exists())
        from plan_owner import CHAIN
        plan = json.loads(Path(self.paths['OWNER_CHAIN_PLAN']).read_text())
        CHAIN.verify(Path(self.paths['OWNER_CHAIN']).read_text(),
                     CHAIN.inventory(Path(self.paths['LEDGER']).read_text(), plan))

    def test_symlink_to_valid_intent_refuses_before_recovery(self):
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.journal.write_bytes(json.dumps(self.pending()).encode())
        target = self.root / 'valid-intent.json'
        self.journal.replace(target)
        self.journal.symlink_to(target)
        self.assert_refused_unchanged('regular bounded repair record required: ledger.owner-record.pending.json')

    def test_fifo_journal_refuses_without_blocking(self):
        os.mkfifo(self.journal)
        held = os.open(self.journal, os.O_RDWR | os.O_NONBLOCK)
        try:
            os.write(held, b'{}')
            self.assert_refused_unchanged('regular bounded repair record required: ledger.owner-record.pending.json')
        finally:
            os.close(held)

    def test_malformed_journal_refuses_without_appending(self):
        self.journal.write_bytes(b'{')
        self.assert_refused_unchanged('owner pending journal malformed JSON')

    def test_deeply_nested_journal_refuses_without_appending(self):
        self.journal.write_bytes(b'{"a":' * 10000 + b'0' + b'}' * 10000)
        self.assert_refused_unchanged('owner pending journal malformed JSON')

    def test_non_object_journal_refuses_before_recovery(self):
        self.journal.write_bytes(b'[]')
        self.assert_refused_unchanged('owner pending journal must be an object')

    def test_missing_journal_appends_and_verifies_chained_record(self):
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'OWNER chat NEXT', Path(self.paths['LEDGER']).read_bytes())
        from plan_owner import CHAIN
        plan = json.loads(Path(self.paths['OWNER_CHAIN_PLAN']).read_text())
        CHAIN.verify(Path(self.paths['OWNER_CHAIN']).read_text(),
                     CHAIN.inventory(Path(self.paths['LEDGER']).read_text(), plan))
        self.assertFalse(self.journal.exists())

    def test_oversized_new_record_refuses_before_persisting_or_appending(self):
        ledger = Path(self.paths['LEDGER'])
        chain = Path(self.paths['OWNER_CHAIN'])
        before = ledger.read_bytes(), chain.read_bytes()
        result = self.cli(timeout=10, question='q' * 70000, answer='a' * 70000)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('owner record too large to journal recoverably', result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertEqual((ledger.read_bytes(), chain.read_bytes()), before)
        self.assertFalse(self.journal.exists())

    def _pad_ledger(self, byte_length):
        ledger = Path(self.paths['LEDGER'])
        raw = ledger.read_bytes()
        self.assertTrue(raw.endswith(b'\n'))
        self.assertGreaterEqual(byte_length, len(raw))
        ledger.write_bytes(raw + b'\n' * (byte_length - len(raw)))

    def _chain_case(self, exact=False):
        import owner_record
        from plan_owner import CHAIN
        count = 1_350_000
        while count <= 1_400_000:
            each, remainder = divmod(count, 24)
            extra = ''.join('- 2026-11-20T00:00:00Z OWNER chat FIXTURE Question: «q» '
                            + 'Answer verbatim: «' + '"' * (each + (i < remainder)) + '»\n'
                            for i in range(24))
            self.paths.update(owner_fixture.write(self.root, extra=extra))
            chain = Path(self.paths['OWNER_CHAIN'])
            pending = self.pending(answer='a')
            old = Path(self.paths['LEDGER']).read_text()
            plan = json.loads(Path(self.paths['OWNER_CHAIN_PLAN']).read_text())
            rows = CHAIN.append_one(chain.read_text(), CHAIN.inventory(old + pending['addition'], plan),
                                    pending['line'], pending['stamp'], expected_head=pending['head'])
            size = len(CHAIN.encode(rows).encode())
            gap = owner_record.MAX_CHAIN_BYTES - size
            if 0 <= gap < 100_000 and (exact or gap < 25_000):
                pending = self.pending(answer='a' * (gap + 1 if exact else 25_000))
                old = Path(self.paths['LEDGER']).read_text()
                rows = CHAIN.append_one(chain.read_text(), CHAIN.inventory(old + pending['addition'], plan),
                                        pending['line'], pending['stamp'], expected_head=pending['head'])
                size = len(CHAIN.encode(rows).encode())
                if (size == owner_record.MAX_CHAIN_BYTES) if exact else (size > owner_record.MAX_CHAIN_BYTES):
                    return pending
            count += 5_000
        self.fail('could not construct requested bounded chain fixture')

    def test_ledger_append_at_cap_refuses_and_exact_fit_succeeds(self):
        import owner_record
        from plan_owner import CHAIN
        ledger = Path(self.paths['LEDGER'])
        base = ledger.read_text()
        self.assertTrue(base.endswith('\n'))
        probe = self.pending()
        addition_bytes = len(probe['addition'].encode('utf-8'))

        self._pad_ledger(owner_record.MAX_LEDGER_BYTES - addition_bytes + 1)
        pending = self.pending()
        self.journal.write_text(json.dumps(pending, ensure_ascii=False))
        self.assert_refused_unchanged('owner ledger would exceed byte limit', timeout=10)

        self.journal.unlink()
        ledger.write_text(base)
        self._pad_ledger(owner_record.MAX_LEDGER_BYTES - addition_bytes)
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(ledger.stat().st_size, owner_record.MAX_LEDGER_BYTES)
        plan = json.loads(Path(self.paths['OWNER_CHAIN_PLAN']).read_text())
        CHAIN.verify(Path(self.paths['OWNER_CHAIN']).read_text(),
                     CHAIN.inventory(ledger.read_text(), plan))

    def _crlf_recovery_case(self, site):
        import owner_record
        self.paths.update(owner_fixture.write(self.root)); ledger = Path(self.paths['LEDGER'])
        addition = len(self.pending()['addition'].encode())
        status = b'- 2026-11-20T00:00:00Z SUPERVISOR '+b'x'*32+b'\n'
        after = (status if site == 'own-reservation' else b'') + (self.pending()['addition'].encode() if site in ('own-reservation','final-verify') else b'')
        target = owner_record.MAX_LEDGER_BYTES+1-addition-len(status) if site == 'own-reservation' else owner_record.MAX_LEDGER_BYTES+1-addition if site == 'final-verify' else owner_record.MAX_LEDGER_BYTES-addition+1
        base = ledger.read_bytes(); prefix = b'- 2026-11-20T00:00:00Z SUPERVISOR '
        padding = target-len(base)-len(prefix)-base.count(b'\n')
        self.assertGreater(padding, 0); self.paths.update(owner_fixture.write(self.root,(prefix+b'x'*padding+b'\n').decode())); ledger=Path(self.paths['LEDGER'])
        ledger.write_bytes(ledger.read_bytes().replace(b'\n',b'\r\n'))
        pending = self.pending()
        if site != 'append': ledger.write_bytes(ledger.read_bytes()+(after if site in ('own-reservation','final-verify') else status))
        self.journal.write_text(json.dumps(pending,ensure_ascii=False))
        before, journal = self.source_bytes(), self.journal.read_bytes(); snapshot = owner_record._snapshot
        def bounded_snapshot(path,limit,**kwargs):
            if Path(path)!=ledger: return snapshot(path,limit,**kwargs)
            raw=ledger.read_bytes(); text=raw.decode().replace('\r\n','\n').replace('\r','\n')
            return (text,len(raw)) if kwargs.get('with_size') else text
        with patch.object(owner_record,'_snapshot',side_effect=bounded_snapshot), self.assertRaisesRegex(ValueError,'owner ledger would exceed byte limit'):
            owner_record._finish(ledger,Path(self.paths['OWNER_CHAIN']),Path(self.paths['OWNER_CHAIN_PLAN']),pending)
        self.assertEqual(self.source_bytes(),before); self.assertEqual(self.journal.read_bytes(),journal)

    def test_crlf_raw_bytes_refuse_at_each_pending_recovery_site(self):
        for site in ('append', 'suffix-reservation', 'own-reservation', 'final-verify'):
            with self.subTest(site=site): self._crlf_recovery_case(site)

    def test_fresh_ledger_append_over_cap_leaves_no_journal(self):
        import owner_record
        probe = self.pending()
        self._pad_ledger(owner_record.MAX_LEDGER_BYTES - len(probe['addition'].encode()) + 1)
        self.assert_refused_unchanged('owner ledger would exceed byte limit', journal=False)

    def test_own_reservation_chain_over_cap_refuses_without_rewrite(self):
        self._chain_case()
        ledger = Path(self.paths['LEDGER'])
        pending = self.pending(answer='a' * 25_000)
        ledger.write_text(ledger.read_text() + pending['addition'])
        pending['after_sha256'] = 'wrong'
        self.journal.write_text(json.dumps(pending, ensure_ascii=False))
        self.assert_refused_unchanged('owner chain would exceed byte limit', answer='a' * 25_000, timeout=10)

    def test_suffix_reservation_ledger_over_cap_refuses_unchanged(self):
        self._crlf_recovery_case('suffix-reservation')

    def test_chain_write_exactly_at_cap_succeeds(self):
        pending = self._chain_case(exact=True)
        ledger = Path(self.paths['LEDGER'])
        ledger.write_text(ledger.read_text() + pending['addition'])
        from plan_owner import CHAIN
        old = ledger.read_text()
        plan = json.loads(Path(self.paths['OWNER_CHAIN_PLAN']).read_text())
        rows = CHAIN.append_one(Path(self.paths['OWNER_CHAIN']).read_text(),
                                CHAIN.inventory(old, plan), pending['line'], pending['stamp'], pending['head'])
        self.assertEqual(len(CHAIN.encode(rows).encode()), 4 * 1024 * 1024)
        self.journal.write_text(json.dumps(pending, ensure_ascii=False))
        import owner_record
        owner_record._finish(ledger, Path(self.paths['OWNER_CHAIN']),
                             Path(self.paths['OWNER_CHAIN_PLAN']), pending)
        self.journal.unlink()
        self.assertEqual(Path(self.paths['OWNER_CHAIN']).stat().st_size, 256 * 1024 * 16)
        self.assertFalse(self.journal.exists())

    def test_final_chain_write_over_cap_refuses_unchanged(self):
        pending = self._chain_case()
        ledger = Path(self.paths['LEDGER'])
        ledger.write_text(ledger.read_text() + pending['addition'])
        self.journal.write_text(json.dumps(pending, ensure_ascii=False))
        self.assert_refused_unchanged('owner chain would exceed byte limit', answer='a' * 25_000, timeout=10)

    def test_chain_append_at_cap_refuses_pending_recovery(self):
        import owner_record
        from plan_owner import CHAIN
        answer = '"' * 25000
        quote_count = 1_350_000
        selected = None
        while quote_count <= 1_400_000:
            each, remainder = divmod(quote_count, 24)
            extra = ''.join(
                '- 2026-11-20T00:00:00Z OWNER chat FIXTURE Question: «q» '
                + 'Answer verbatim: «' + '"' * (each + (i < remainder)) + '»\n'
                for i in range(24))
            paths = owner_fixture.write(self.root, extra=extra)
            self.paths.update(paths)
            ledger = Path(self.paths['LEDGER'])
            chain = Path(self.paths['OWNER_CHAIN'])
            pending = self.pending(answer=answer)
            old = ledger.read_text()
            plan = json.loads(Path(self.paths['OWNER_CHAIN_PLAN']).read_text())
            proposed = old + pending['addition']
            expected = CHAIN.inventory(proposed, plan)
            rows = CHAIN.append_one(chain.read_text(), expected, pending['line'],
                                    pending['stamp'], expected_head=pending['head'])
            encoded_size = len(CHAIN.encode(rows).encode('utf-8'))
            if chain.stat().st_size < owner_record.MAX_CHAIN_BYTES and encoded_size > owner_record.MAX_CHAIN_BYTES:
                selected = pending
                break
            quote_count += 5000
        self.assertIsNotNone(selected, 'could not construct a below-cap chain whose append exceeds the cap')
        self.assertLess(Path(self.paths['LEDGER']).stat().st_size, owner_record.MAX_LEDGER_BYTES)
        self.assertLess(Path(self.paths['OWNER_CHAIN']).stat().st_size, owner_record.MAX_CHAIN_BYTES)
        self.journal.write_text(json.dumps(selected, ensure_ascii=False))
        before = self.source_bytes()
        journal_before = self.journal.read_bytes()
        result = self.cli(answer=answer)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('owner chain would exceed byte limit', result.stderr)
        self.assertEqual(self.source_bytes(), before)
        self.assertEqual(self.journal.read_bytes(), journal_before)

    def test_pending_recovery_validates_chain_and_plan_symlinks_before_append(self):
        for key in ('OWNER_CHAIN', 'OWNER_CHAIN_PLAN'):
            with self.subTest(path=key):
                self.journal.unlink(missing_ok=True)
                self.paths.update(owner_fixture.write(self.root))
                result = self.cli()
                self.assertEqual(result.returncode, 0, result.stderr)
                pending = self.pending()
                self.journal.write_text(json.dumps(pending, ensure_ascii=False))
                path = Path(self.paths[key])
                target = self.root / (key + '.pending-target')
                path.replace(target)
                path.symlink_to(target)
                before = self.source_bytes()
                journal_before = self.journal.read_bytes()
                try:
                    result = self.cli()
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('regular bounded repair record required: ' + path.name, result.stderr)
                    self.assertEqual(self.source_bytes(), before)
                    self.assertEqual(self.journal.read_bytes(), journal_before)
                finally:
                    path.unlink(missing_ok=True)
                    target.replace(path)
                    self.journal.unlink(missing_ok=True)

    def test_new_record_at_journal_cap_succeeds(self):
        question = 'q' * 65000
        answer = 'a' * 65000
        raw_pending = json.dumps(self.pending(question, answer), ensure_ascii=False).encode()
        self.assertLessEqual(len(raw_pending), LIMIT)
        self.assertLessEqual(LIMIT - len(raw_pending), 4096)
        result = self.cli(timeout=10, question=question, answer=answer)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.journal.exists())
        from plan_owner import CHAIN
        plan = json.loads(Path(self.paths['OWNER_CHAIN_PLAN']).read_text())
        ledger = Path(self.paths['LEDGER']).read_text()
        self.assertIn(f'Question: «{question}» Answer verbatim: «{answer}»', ledger)
        CHAIN.verify(Path(self.paths['OWNER_CHAIN']).read_text(), CHAIN.inventory(ledger, plan))

    def test_owner_read_sites_use_bounded_snapshots(self):
        source = (SUP / 'owner_record.py').read_text()
        tree = ast.parse(source)
        targets = {'record', '_finish'}
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name in targets:
                self.assertFalse(any(isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute)
                                    and child.func.attr == 'read_text' for child in ast.walk(node)), node.name)
        self.assertGreaterEqual(source.count('_snapshot('), 9)

    def test_source_caps_reject_oversized_ledger_and_plan(self):
        for key, cap, payload in (('LEDGER', 4 * 1024 * 1024, b'\n'),
                                  ('OWNER_CHAIN', 4 * 1024 * 1024, b'\n'),
                                  ('OWNER_CHAIN_PLAN', 16 * 1024 * 1024, b' ')):
            with self.subTest(path=key):
                path = Path(self.paths[key])
                before = path.read_bytes()
                path.write_bytes(before + payload * (cap - len(before) + 1))
                unchanged = self.source_bytes()
                result = self.cli(timeout=5)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('regular bounded repair record required: ' + path.name, result.stderr)
                self.assertEqual(self.source_bytes(), unchanged)
                path.write_bytes(before)

    def test_oversized_chain_at_recovery_verify_site_refuses_unchanged(self):
        import owner_record
        valid_chain = Path(self.paths['OWNER_CHAIN']).read_text()
        quote_answer = '"' * 1_500_000
        extra = ('- 2026-11-20T00:00:00Z OWNER chat FIXTURE Question: «q» '
                 f'Answer verbatim: «{quote_answer}»\n')
        paths = owner_fixture.write(self.root, extra=extra)
        self.paths.update(paths)
        ledger = Path(self.paths['LEDGER'])
        chain = Path(self.paths['OWNER_CHAIN'])
        self.assertLess(ledger.stat().st_size, 4 * 1024 * 1024)
        self.assertGreater(chain.stat().st_size, 4 * 1024 * 1024)
        base = ledger.read_text()
        old = base + '\n'
        ledger.write_text(old)
        stamp = '2026-11-20T00:00:00Z'
        block = f'- {stamp} OWNER chat NEXT Question: «Authorize next?» Answer verbatim: «yes»'
        addition = block + '\n'
        from plan_owner import CHAIN
        pending = dict(before_length=len(base), before_sha256=CHAIN.digest(base),
                       after_sha256=CHAIN.digest(base + addition), addition=addition,
                       line=old.count('\n') + 1, stamp=stamp, head='fixture-head', block=block)
        self.journal.write_text(json.dumps(pending, ensure_ascii=False))
        pending = json.loads(self.journal.read_text())
        before = self.source_bytes()
        snapshot = owner_record._snapshot
        calls = 0
        def first_chain_snapshot(path, limit, **kwargs):
            nonlocal calls
            if Path(path) == chain and calls == 0:
                calls += 1
                return valid_chain
            return snapshot(path, limit, **kwargs)
        from unittest.mock import patch
        with patch.object(owner_record, '_snapshot', first_chain_snapshot):
            with self.assertRaisesRegex(
                    ValueError, '^regular bounded repair record required: ' + chain.name + '$'):
                owner_record._finish(ledger, chain, Path(self.paths['OWNER_CHAIN_PLAN']), pending)
        self.assertEqual(calls, 1)
        self.assertEqual(self.source_bytes(), before)
        self.assertTrue(self.journal.exists())

    def test_source_fifo_members_refuse_without_blocking(self):
        for key in ('LEDGER', 'OWNER_CHAIN', 'OWNER_CHAIN_PLAN'):
            with self.subTest(path=key):
                path = Path(self.paths[key])
                original = path.read_bytes()
                before = self.source_bytes()
                path.unlink()
                os.mkfifo(path)
                held = os.open(path, os.O_RDWR | os.O_NONBLOCK)
                try:
                    os.write(held, original)
                    result = self.cli(timeout=3)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('regular bounded repair record required: ' + path.name, result.stderr)
                finally:
                    os.close(held)
                    path.unlink()
                    path.write_bytes(original)
                self.assertEqual(self.source_bytes(), before)

    def test_source_below_caps_is_valid(self):
        self.assertLess(Path(self.paths['LEDGER']).stat().st_size, 4 * 1024 * 1024)
        self.assertLess(Path(self.paths['OWNER_CHAIN']).stat().st_size, 4 * 1024 * 1024)
        self.assertLess(Path(self.paths['OWNER_CHAIN_PLAN']).stat().st_size, 16 * 1024 * 1024)
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_absent_plan_uses_chain_seed_fallback(self):
        path = Path(self.paths['OWNER_CHAIN_PLAN'])
        path.unlink()
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(Path(self.paths['OWNER_CHAIN']).is_file())

    def test_final_component_symlink_refuses_for_sources(self):
        for key in ('LEDGER', 'OWNER_CHAIN', 'OWNER_CHAIN_PLAN'):
            with self.subTest(path=key):
                path = Path(self.paths[key])
                before = self.source_bytes()
                target = self.root / (key + '.target')
                path.replace(target)
                path.symlink_to(target)
                result = self.cli(timeout=3)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('regular bounded repair record required: ' + path.name, result.stderr)
                path.unlink(); target.replace(path)
                self.assertEqual(self.source_bytes(), before)

    def test_missing_required_ledger_or_chain_names_path(self):
        for key in ('LEDGER', 'OWNER_CHAIN'):
            with self.subTest(path=key):
                path = Path(self.paths[key])
                saved = self.root / (key + '.saved')
                path.replace(saved)
                result = self.cli()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f"owner record refused: [Errno 2] No such file or directory: '{path}'", result.stderr)
                saved.replace(path)

    def test_plan_json_and_shape_fail_closed(self):
        path = Path(self.paths['OWNER_CHAIN_PLAN'])
        valid = path.read_bytes()
        malformed = 'owner plan malformed JSON'
        invalid = ((b'{', malformed), (b'{"a":' * 10000 + b'0' + b'}' * 10000, malformed),
                   (b'[]', SHAPE_ERROR), (b'{"execution_policy": []}', SHAPE_ERROR),
                   (b'{"execution_policy":{"owner_answers_chain_seed":{}}}', SHAPE_ERROR),
                   (b'{"execution_policy":{"owner_answers_chain_seed":[1]}}', SHAPE_ERROR),
                   (b'{"execution_policy":{"owner_answers_chain_seed":[{}]}}', SHAPE_ERROR),
                   (b'{"execution_policy":{"owner_answers_chain_seed":[{"ledger_lines":1,"block_sha256":"x","chain_sha256":"x"}]}}', SHAPE_ERROR))
        for raw, expected in invalid:
            with self.subTest(raw=raw[:40]):
                path.write_bytes(raw)
                result = self.cli(timeout=3)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(expected, result.stderr)
        path.write_bytes(valid)

    def test_snapshot_rejects_file_changed_during_read(self):
        from unittest.mock import patch
        import repair_lifecycle.records as records
        import owner_record
        probe = self.root / 'changing-snapshot'
        probe.write_bytes(b'a' * 70000)
        unchanged = self.source_bytes()
        actual = records.os.read
        changed = False
        def append_after_read(fd, size):
            nonlocal changed
            chunk = actual(fd, size)
            if not changed:
                changed = True
                with probe.open('ab') as stream:
                    stream.write(b'changed')
            return chunk
        with patch.object(records.os, 'read', append_after_read):
            with self.assertRaisesRegex(ValueError, '^repair record changed during read$'):
                owner_record._snapshot(probe, 100000)
        self.assertTrue(changed)
        self.assertEqual(self.source_bytes(), unchanged)

    def test_snapshot_open_requests_close_on_exec(self):
        from unittest.mock import patch
        import repair_lifecycle.records as records
        actual = records.os.open
        flags_seen = []
        def watched(path, flags, *args, **kwargs):
            flags_seen.append(flags)
            return actual(path, flags, *args, **kwargs)
        with patch.object(records.os, 'open', watched):
            records.read(Path(self.paths['LEDGER']), 4 * 1024 * 1024)
        self.assertTrue(flags_seen)
        self.assertTrue(flags_seen[0] & os.O_CLOEXEC)
        self.assertTrue(flags_seen[0] & os.O_NOFOLLOW)
        self.assertTrue(flags_seen[0] & os.O_NONBLOCK)


if __name__ == '__main__':
    unittest.main()
