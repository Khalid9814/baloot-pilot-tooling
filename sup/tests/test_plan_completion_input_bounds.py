"""Bound file-backed plans before completion evidence is constructed."""
import json
import os
import sys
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
