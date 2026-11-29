"""Bound file-backed plans before completion evidence is constructed."""
import errno
import json
import os
import sys
import threading
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from plan_evidence import Provider
import plan_completion
from sup.tests import test_scope_default_routes as fixture
from sup.tests.scope_authority_fixture import AuthorityFixture
from plan_records import sha


class PlanCompletionInputBounds(AuthorityFixture):
    setup_measured = fixture.ScopeDefaultRoutes.setup_measured

    def setUp(self):
        super().setUp()
        self.env = patch.dict(os.environ, BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0')
        self.env.start()
        self.addCleanup(self.env.stop)

    def transport(self):
        def api(provider, path, *args, **kwargs):
            if path == 'pulls?state=open&per_page=100': return []
            raise AssertionError('unexpected external transport ' + path)
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(Provider, 'all_merged', return_value=[]))
        stack.enter_context(patch.object(Provider, 'api', api))

    def live(self, path=None):
        return plan_completion.live_completion(path or self.plan_path, self.state, self.f.root,
                                               completions=self.completion_path)

    def test_boundary_capture_is_hashed_from_same_bytes_and_oversize_stops_provider(self):
        self.transport()
        self.plan_path = self.f.root / 'bounded.json'
        self.completion_path = self.f.root / 'absent.tsv'
        raw = json.dumps(dict(slices=[], ext_sources={})).encode()
        at_limit = raw + b' ' * (plan_completion.MAX_PLAN_BYTES - len(raw))
        self.plan_path.write_bytes(at_limit)
        engine = self.live()
        self.assertEqual(engine.plan['_source_sha256'], sha(at_limit))
        self.plan_path.write_bytes(at_limit + b' ')
        with patch('plan_evidence.Provider', wraps=Provider) as provider:
            with self.assertRaisesRegex(ValueError, 'byte budget'):
                self.live()
            provider.assert_not_called()

    def test_symlinked_parent_is_allowed_but_symlink_leaf_is_refused(self):
        self.setup_measured(); self.transport()
        parent = self.f.root / 'parent-link'
        parent.symlink_to(self.plan_path.parent, target_is_directory=True)
        linked = parent / self.plan_path.name
        self.live(linked)
        leaf = self.f.root / 'leaf-link.json'
        leaf.symlink_to(self.plan_path)
        with patch('plan_evidence.Provider', wraps=Provider) as provider:
            with self.assertRaises((ValueError, OSError)):
                self.live(leaf)
            provider.assert_not_called()

    def test_measured_source_recheck_is_bounded(self):
        self.setup_measured(); self.transport()
        from plan_overlays import bind_sources
        original = bind_sources
        def grow(provider, source, completions, *, context=None):
            result = original(provider, source, completions, context=context)
            self.plan_path.write_bytes(b' ' * (plan_completion.MAX_PLAN_BYTES + 1))
            return result
        with patch('plan_overlays.bind_sources', side_effect=grow):
            with self.assertRaisesRegex(ValueError, 'byte budget'):
                self.live()

    def test_deep_json_recursion_is_translated(self):
        path = self.f.root / 'nested.json'
        path.write_bytes(b'{"slices":[' + b'[' * 10000 + b'0' + b']' * 10000 + b'] }')
        with self.assertRaisesRegex(ValueError, '^plan JSON nesting limit exceeded$'):
            plan_completion.live_completion(path, self.state, self.f.root,
                                            completions=self.f.root/'absent.tsv')

    def test_hash_uses_initial_capture_if_source_changes_during_decode(self):
        self.setup_measured(); self.transport()
        original = self.plan_path.read_bytes()
        loads = json.loads
        observed = []
        hashed = []
        digest = plan_completion.sha
        def replace_after_capture(raw, *args, **kwargs):
            if not observed:
                observed.append(raw)
                self.plan_path.write_bytes(original + b' ')
            return loads(raw, *args, **kwargs)
        with patch.object(plan_completion.json, 'loads', side_effect=replace_after_capture):
            with patch.object(plan_completion, 'sha', side_effect=lambda raw: (hashed.append(raw), digest(raw))[1]):
                with self.assertRaisesRegex(ValueError, 'changed while binding'):
                    self.live()
        self.assertEqual(observed, [original])
        self.assertEqual(hashed, [original])
        self.assertEqual(sha(observed[0]), sha(original))

    def fallback_setup(self):
        self.transport()
        self.plan_path = self.f.root / 'fallback-plan.json'
        self.plan_path.write_text(json.dumps(dict(slices=[], ext_sources={})))
        self.completion_path = self.f.root / 'fallback.tsv'

    def valid_tsv(self):
        from plan_records import COLUMNS
        return ('\t'.join(COLUMNS) + '\n').encode()

    def test_exact_cap_unbound_completion_is_accepted(self):
        self.fallback_setup()
        raw = self.valid_tsv()
        self.completion_path.write_bytes(raw + b'\n' * (plan_completion.MAX_PLAN_BYTES - len(raw)))
        self.assertEqual(self.live().records, [])

    def test_oversized_unbound_completion_refuses_before_decode(self):
        self.fallback_setup()
        raw = self.valid_tsv() + b'\n' * plan_completion.MAX_PLAN_BYTES
        self.completion_path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError,
                '^scope content-addressed input is not regular or exceeds byte budget$'):
            self.live()

    def test_symlink_leaf_completion_is_refused(self):
        self.fallback_setup()
        target = self.f.root / 'target.tsv'
        target.write_bytes(self.valid_tsv())
        self.completion_path.symlink_to(target)
        with self.assertRaises(OSError) as caught:
            self.live()
        self.assertEqual(caught.exception.errno, errno.ELOOP)

    def test_completion_cap_is_four_mebibytes_by_literal(self):
        self.assertEqual(plan_completion.MAX_PLAN_BYTES, 4194304)

    def test_cap_plus_one_unbound_completion_is_refused(self):
        self.fallback_setup()
        raw = self.valid_tsv()
        self.completion_path.write_bytes(raw + b'\n' * (plan_completion.MAX_PLAN_BYTES + 1 - len(raw)))
        self.assertEqual(self.completion_path.stat().st_size, 4194305)
        with self.assertRaisesRegex(ValueError,
                '^scope content-addressed input is not regular or exceeds byte budget$'):
            self.live()

    def test_dangling_symlink_completion_is_refused(self):
        self.fallback_setup()
        self.completion_path.symlink_to(self.f.root / 'nowhere.tsv')
        with self.assertRaises(OSError) as caught:
            self.live()
        self.assertEqual(caught.exception.errno, errno.ELOOP)

    def test_directory_completion_is_refused(self):
        self.fallback_setup()
        self.completion_path.mkdir()
        with self.assertRaises(IsADirectoryError):
            self.live()

    def test_fifo_completion_is_refused_without_blocking(self):
        self.fallback_setup()
        os.mkfifo(self.completion_path)
        errors = []

        def attempt():
            try:
                self.live()
            except BaseException as error:
                errors.append(error)

        worker = threading.Thread(target=attempt, daemon=True)
        worker.start()
        worker.join(5)
        self.assertFalse(worker.is_alive(), 'FIFO completion read blocked')
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], ValueError)

    def test_invalid_utf8_completion_is_refused(self):
        self.fallback_setup()
        self.completion_path.write_bytes(self.valid_tsv() + b'\xff\n')
        with self.assertRaises(UnicodeDecodeError):
            self.live()

    def test_dict_plan_reads_unbound_completion_fallback(self):
        self.fallback_setup()
        self.completion_path.write_bytes(self.valid_tsv())
        plan = dict(slices=[], ext_sources={})
        result = plan_completion.live_completion(
            plan, self.state, self.f.root, completions=self.completion_path)
        self.assertEqual(result.records, [])

    def test_symlinked_parent_completion_is_accepted(self):
        self.fallback_setup()
        self.completion_path.write_bytes(self.valid_tsv())
        parent = self.f.root / 'completion-parent'
        parent.symlink_to(self.f.root, target_is_directory=True)
        self.completion_path = parent / self.completion_path.name
        self.assertEqual(self.live().records, [])

    def test_missing_unbound_completion_is_empty(self):
        self.fallback_setup()
        self.assertEqual(self.live().records, [])

    def test_utf16_unbound_completion_is_rejected(self):
        self.fallback_setup()
        self.completion_path.write_bytes(self.valid_tsv().decode().encode('utf-16'))
        with self.assertRaises(UnicodeDecodeError):
            self.live()

    def test_provider_snapshot_completion_bytes_are_unchanged(self):
        self.setup_measured()
        self.transport()
        expected = self.completion_path.read_bytes()
        engine = self.live()
        self.assertEqual(engine.provider.inputs[str(self.completion_path)], expected)

    def test_growth_after_fstat_completion_is_refused(self):
        self.fallback_setup()
        self.completion_path.write_bytes(self.valid_tsv())
        import scope_production.storage as storage
        original = storage.os.fstat
        calls = []
        def grow_after_first_fstat(fd):
            result = original(fd)
            if result.st_size == len(self.valid_tsv()):
                calls.append(result)
            if len(calls) == 1:
                with open(self.completion_path, 'ab') as stream:
                    stream.write(b'\n')
            return result
        with patch.object(storage.os, 'fstat', side_effect=grow_after_first_fstat):
            with self.assertRaisesRegex(ValueError,
                    '^scope content-addressed input changed or exceeds byte budget$'):
                self.live()
