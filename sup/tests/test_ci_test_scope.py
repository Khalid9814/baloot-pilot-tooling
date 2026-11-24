import json
import fnmatch
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest


REPO = Path(__file__).resolve().parents[2]
SELECTOR = REPO/'sup/ci/select_tests.py'
SPEC = importlib.util.spec_from_file_location('scope_selector', SELECTOR)
SCOPE_SELECTOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SCOPE_SELECTOR)


class ScopeFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.name', 'Scope fixture')
        self.git('config', 'user.email', 'scope@example.invalid')
        self.write('sup/ci/select_tests.py', SELECTOR.read_text())
        runner = '\n'.join((
            'import sys',
            'ROOT = None',
            "IMPORT_ROOTS = ['', 'sup', 'sup/tests']",
            'sys.path.insert(0, str(ROOT))',
            "sys.path.insert(0, str(ROOT / 'sup'))",
            "sys.path.insert(0, str(ROOT / 'sup/tests'))",
            '',
        ))
        self.write('sup/ci/run_unittests.py', runner)
        self.write('sup/ci/test-scope.json', json.dumps({'core': ['test_core.py', 'e2e/smoke.py'],
            'high_risk': ['sup/checks/**', 'sup/prep/**', 'sup/landing_parts/**',
                          'sup/cmdlink/**', 'runtime-entry-inventory*',
                          '**/runtime-entry-inventory*'],
            'import_depth': 'transitive'}))
        self.write('sup/tests/test_core.py', 'import unittest\n')
        self.write('sup/tests/e2e/smoke.py', '# fixture\n')
        self.write('sup/tests/test_direct.py', 'import sup.alpha\n')
        self.write('sup/tests/test_transitive.py', 'from sup import alpha\n')
        self.write('sup/alpha.py', 'import sup.beta\n')
        self.write('sup/beta.py', 'VALUE = 1\n')
        literals = '\n'.join((
            "A = 'sup/data/config.json'",
            "B = 'run.sh'",
            "C = 'docs/readme.md'",
            '',
        ))
        self.write('sup/tests/test_literals.py', literals)
        self.write('sup/tests/test_relative.py', 'from .support import helper\n')
        self.write('sup/tests/support/__init__.py', '')
        self.write('sup/tests/support/helper.py', 'VALUE=1\n')
        self.write('sup/landing_parts/__init__.py', '')
        self.write('sup/landing_parts/x.py', 'VALUE=1\n')
        self.write('sup/tests/test_syspath.py', 'from landing_parts import x\n')
        self.write('sup/tests/helper_x.py', 'VALUE=1\n')
        self.write('sup/tests/test_bare_sibling.py', 'import helper_x\n')
        self.write('sup/checks/reader.py', "CERT='sup/landing_parts/extraction.json'\n")
        self.write(
            'sup/checks/pathreader.py',
            "PATHS = ('x:sup/cmdlink/source.py', 'x:sup/prep/source.py', "
            "'x:sup/checks/source.py')\n",
        )
        self.write('sup/checks/size_inventory.py', 'CERT="certificate_origin+\':sup/cmdlink/extraction.json"\n')
        self.write('sup/landing_parts/extraction.json', '{"items": ["assembly.py"]}\n')
        self.write('sup/cmdlink/extraction.json', '{"items": ["source.py"]}\n')
        self.write('sup/tests/test_reader.py', 'from sup.checks import reader\n')
        self.write('sup/tests/test_size_migration_landing.py', 'from sup.checks import size_inventory\n')
        self.write('sup/tests/test_landing_extraction.py', "TOKEN='sup/landing_parts/extraction.json'\n")
        self.write('sup/tests/test_landing_extraction_revisions.py', 'from sup.checks import reader\n')
        self.write('sup/tests/test_behavior_reason_required.py', 'from sup.checks import reader\n')
        self.write('sup/tests/test_cmdlink_extraction.py', 'from sup.checks import size_inventory\n')
        self.write('sup/tests/test_size_revision.py', 'from sup.checks import size_inventory\n')
        self.write('sup/tests/test_pathreader.py', 'from sup.checks import pathreader\n')
        self.base = self.commit('base')

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.root), *args], check=True,
                              text=True, capture_output=True).stdout.strip()

    def write(self, name, body):
        path = self.root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)

    def commit(self, message):
        self.git('add', '.')
        self.git('commit', '-qm', message)
        return self.git('rev-parse', 'HEAD')

    def select(self, base=None, extra=()):
        head = self.git('rev-parse', 'HEAD')
        result = subprocess.run(['python3', '-I', '-B', str(SELECTOR), '--root', str(self.root),
                                 '--base', base or self.base, '--head', head,
                                 '--config', str(self.root/'sup/ci/test-scope.json'), *extra],
                                capture_output=True, text=True)
        return result

    def modules(self, base=None):
        result = self.select(base)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)


class ScopeSelectionTests(ScopeFixture):
    def test_checkout_import_oracle_covers_modulefinder_selection(self):
        oracle_started = time.monotonic()
        test_paths = sorted((REPO/'sup/tests').glob('test_*.py'))
        imported, failures = {}, {}
        with tempfile.TemporaryDirectory(prefix='scope-oracle-') as temp:
            roots = [str(path) for path in SCOPE_SELECTOR.roots_from_runner(REPO)]
            chunks = [test_paths[index::8] for index in range(8)]
            workers = r'''import importlib, json, os, sys
from pathlib import Path
payload = json.loads(sys.stdin.read())
repo = Path(payload['repo']).resolve()
roots = payload['roots']
sys.path[:] = roots + [p for p in sys.path if p and not Path(p).resolve().is_relative_to(repo)]
os.chdir(repo)
results = {}
for name in payload['names']:
    for module_name, module in tuple(sys.modules.items()):
        filename = getattr(module, '__file__', None)
        if filename:
            try:
                if Path(filename).resolve().is_relative_to(repo):
                    del sys.modules[module_name]
            except (OSError, ValueError):
                pass
    os.environ.clear()
    os.environ.update(payload['env'])
    error = None
    try:
        importlib.import_module(name)
    except BaseException as exc:
        error = type(exc).__name__ + ': ' + str(exc)
    files = set()
    for module in tuple(sys.modules.values()):
        filename = getattr(module, '__file__', None)
        if filename:
            try:
                files.add(Path(filename).resolve().relative_to(repo).as_posix())
            except (OSError, ValueError):
                pass
    results[name] = {'error': error, 'files': sorted(files)}
print(json.dumps(results))
'''
            jobs = []
            for index, chunk in enumerate(chunks):
                home, state, scratch = (Path(temp)/str(index)/part for part in ('home', 'state', 'tmp'))
                for directory in (home, state, scratch):
                    directory.mkdir(parents=True)
                payload = {
                    'repo': str(REPO), 'roots': roots,
                    'names': [path.stem for path in chunk],
                    'env': {'PATH': '/usr/bin:/bin', 'HOME': str(home),
                            'XDG_STATE_HOME': str(state), 'XDG_CONFIG_HOME': str(state),
                            'TMPDIR': str(scratch), 'PYTHONNOUSERSITE': '1'},
                }
                jobs.append((chunk, payload))

            def import_batch(job):
                chunk, payload = job
                return subprocess.run(
                    ['python3', '-I', '-B', '-c', workers], cwd=REPO,
                    env={'PATH': '/usr/bin:/bin', 'HOME': payload['env']['HOME'],
                         'TMPDIR': payload['env']['TMPDIR'], 'PYTHONNOUSERSITE': '1'},
                    input=json.dumps(payload), text=True, capture_output=True, timeout=80,
                )

            started = time.monotonic()
            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(import_batch, jobs))
            wall = time.monotonic() - started
            for chunk, result in zip(chunks, results):
                self.assertEqual(result.returncode, 0, result.stderr)
                batch = json.loads(result.stdout)
                self.assertEqual(set(batch), {path.stem for path in chunk})
                for name, value in batch.items():
                    if value['error']:
                        failures[name + '.py'] = value['error']
                    else:
                        imported[name + '.py'] = set(value['files'])
        print('Isolated import exclusions (module: reason):', json.dumps(failures, sort_keys=True))
        print('Import oracle worker wall time:', round(wall, 2), 'seconds')
        self.assertLess(wall, 90, 'class-level import oracle exceeded 90 seconds')
        self.assertFalse(failures, 'test modules must import in isolation or have explicit exclusions')
        self.assertGreater(len(imported), 0)

        head = self.git('-C', str(REPO), 'rev-parse', 'HEAD')
        paths = sorted({REPO/relative for files in imported.values() for relative in files
                        if relative.endswith('.py')})
        parsed, refs, edges, unresolved, runtime_targets = SCOPE_SELECTOR.graph(REPO, paths)
        reverse = {}
        for source, targets in edges.items():
            for target in targets:
                reverse.setdefault(target, set()).add(source)
        config = json.loads((REPO/'sup/ci/test-scope.json').read_text())
        config['import_depth'] = 'transitive'
        json_paths = SCOPE_SELECTOR.tree_files(REPO, head, '.json')
        manifests = {path.resolve(): json.loads(path.read_text()) for path in json_paths}
        manifest_refs = {path: SCOPE_SELECTOR.json_strings(value)
                         for path, value in manifests.items()}

        def selector_for(selector, file_refs, file_reverse, candidates, fail_closed=False):
            cache = {}
            string_cache = {}
            token_cache = {}
            all_test_names = {path.relative_to(REPO/'sup/tests').as_posix() for path in candidates}

            def sources_for_token(token):
                if token not in token_cache:
                    token_cache[token] = {
                        source for source, literals in file_refs.items()
                        if any(token in literal for literal in literals)
                    }
                return token_cache[token]

            def string_edges(item):
                if item not in string_cache:
                    relative = item.relative_to(REPO).as_posix()
                    path_tokens = selector.tokens(relative)
                    string_cache[item] = set().union(
                        *(sources_for_token(token) for token in path_tokens))
                return string_cache[item]

            def selected(changed, depth):
                if fail_closed:
                    return all_test_names
                key = (changed, depth)
                if key not in cache:
                    target = (REPO/changed).resolve()
                    seeds = {target}
                    tokens = selector.tokens(changed)
                    seeds.update(source for source, literals in file_refs.items()
                                 if literals & tokens)
                    closure = selector.reverse_closure(
                        seeds, file_reverse, string_edges, depth)
                    cache[key] = {
                        path.relative_to(REPO/'sup/tests').as_posix()
                        for path in closure if path in candidates
                    }
                return cache[key]
            return selected

        candidate_tests = {path for path in parsed
                           if path.is_relative_to(REPO/'sup/tests')
                           and path.name.startswith('test_') and path.suffix == '.py'}
        select = selector_for(SCOPE_SELECTOR, refs, reverse, candidate_tests, unresolved)

        caught = direct = 0
        missing_pairs = set()
        for test_name, files in imported.items():
            module = test_name.removeprefix('test_')
            test_module = test_name
            for relative in files:
                path = (REPO/relative).resolve()
                if path not in parsed or path == REPO/'sup/tests'/test_name:
                    continue
                if test_module not in select(relative, 'transitive'):
                    missing_pairs.add((relative, test_name))
                caught += 1
            source = (REPO/'sup/tests'/test_name).resolve()
            for target in edges.get(source, set()):
                relative = target.relative_to(REPO).as_posix()
                self.assertIn(test_module, select(relative, 1),
                              f'direct import {relative} from {test_name} missed at depth 1')
                direct += 1
        self.assertFalse(
            missing_pairs,
            'ModuleFinder oracle misses: '+json.dumps(sorted(missing_pairs)),
        )
        self.assertGreater(caught, 0)
        self.assertGreater(direct, 0)

        baseline = subprocess.run(
            ['git', '-C', str(REPO), 'show', '4c952000:sup/ci/select_tests.py'],
            check=True, capture_output=True, text=True,
        ).stdout
        focus = (REPO/'sup/plan_live_inputs.py').resolve()
        focus_tests = {test_name for test_name, files in imported.items()
                       if focus.relative_to(REPO).as_posix() in files}
        focus_sources = {(REPO/'sup/tests'/name).resolve() for name in focus_tests}
        focus_loaders = set().union(*(edges.get(source, set()) & runtime_targets
                                      for source in focus_sources)) if focus_sources else set()
        old_paths = sorted(focus_sources | focus_loaders | {focus})
        with tempfile.TemporaryDirectory(prefix='scope-old-selector-') as temp:
            old_path = Path(temp)/'old_select_tests.py'
            old_path.write_text(baseline)
            spec = importlib.util.spec_from_file_location('old_scope_selector', old_path)
            old = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(old)
            old.roots_from_runner = SCOPE_SELECTOR.roots_from_runner
            old_parsed, old_refs, old_edges = old.graph(REPO, old_paths)
        old_reverse = {}
        for source, targets in old_edges.items():
            for target in targets:
                old_reverse.setdefault(target, set()).add(source)
        old_missing = set()
        old_select = selector_for(old, old_refs, old_reverse, candidate_tests & set(old_parsed))
        selected = old_select(focus.relative_to(REPO).as_posix(), 'transitive')
        for test_name in focus_tests:
            if test_name not in selected:
                old_missing.add((focus.relative_to(REPO).as_posix(), test_name))
        self.assertTrue(old_missing, 'the oracle unexpectedly passes on pushed head 4c952000')
        print(
            'Import oracle: current selection covered', caught, 'file/test pairs across',
            len(imported), 'tests; pushed head 4c952000 misses', len(old_missing),
            'pairs across', len({test for _, test in old_missing}), 'tests and',
            len({path for path, _ in old_missing}), 'files.'
        )
        elapsed = time.monotonic() - oracle_started
        print('Whole import oracle wall time:', round(elapsed, 2), 'seconds')
        self.assertLess(elapsed, 90, 'whole class-level import oracle exceeded 90 seconds')

    def test_shipped_default_import_depth_is_one(self):
        config = json.loads((REPO / 'sup/ci/test-scope.json').read_text())
        self.assertEqual(config['import_depth'], 1)

    def test_shipped_config_matches_issue_lists_and_every_risk_pattern(self):
        config = json.loads((REPO / 'sup/ci/test-scope.json').read_text())
        self.assertEqual(config['import_depth'], 1)
        self.assertEqual(config['core'], [
            'test_merge_slot_required_checks.py', 'test_main_known.py',
            'test_health_invariants.py', 'test_checks_judge_attempts.py',
            'test_size_migration_landing.py', 'test_baloot_enforcement_wiring.py',
            'test_isolation_setup.py', 'test_pilot_git_metadata_bounds.py', 'e2e/smoke.py',
        ])
        self.assertEqual(config['high_risk'], [
            'AGENTS.md', 'CLAUDE.md', '.codex/**', '.github/**',
            'sup/checks/**', 'sup/prep/**', 'sup/landing_parts/**', 'sup/cmdlink/**',
            'sup/enforce-0b-manifest.json', 'sup/enforce-0c-manifest.json',
            'sup/enforce-case-map.json', '*extraction*.json',
            '*behavior-revisions*.json', '*runtime-entry-inventory*',
            'sup/ci/select_tests.py', 'sup/ci/test-scope.json',
        ])
        paths = {
            'AGENTS.md',
            '.github/workflows/pilot-qualification.yml',
            'sup/checks/size_guard.py',
            'sup/prep/snapshot.py',
            'sup/landing_parts/__init__.py',
            'sup/cmdlink/source.py',
            'sup/landing_parts/extraction.json',
            'sup/tests/runtime-entry-inventory.json',
            'sup/enforce-0b-manifest.json',
            'sup/enforce-0c-manifest.json',
            'sup/enforce-case-map.json',
            'sup/ci/select_tests.py',
            'sup/ci/test-scope.json',
        }
        shipped = {path.relative_to(REPO).as_posix() for path in REPO.rglob('*') if path.is_file()}
        self.assertTrue(paths <= shipped)
        for path in paths:
            self.assertTrue(
                any(fnmatch.fnmatchcase(path, pattern)
                    for pattern in config['high_risk']),
                path,
            )
        no_current_path = {'CLAUDE.md', '.codex/**'}
        for pattern in set(config['high_risk']) - no_current_path:
            self.assertTrue(
                any(fnmatch.fnmatchcase(path, pattern) for path in shipped),
                pattern,
            )
        for path in ('root-extraction.json', 'sup/nested/extraction.json',
                     'root-behavior-revisions.json', 'sup/nested/behavior-revisions.json',
                     'runtime-entry-inventory.json',
                     'sup/tests/runtime-entry-inventory.json'):
            self.assertTrue(
                any(fnmatch.fnmatchcase(path, pattern)
                    for pattern in config['high_risk']),
                path,
            )

    def test_MUTATION_SYSPATH_ROOT_DROPPED(self):
        self.write('sup/landing_parts/x.py', 'VALUE=2\n')
        self.commit('change landing part')
        self.assertIn('test_syspath.py', self.modules()['modules'])

    def test_non_python_exact_path_and_basename_literals(self):
        for path, body in (('sup/data/config.json', '{}'), ('run.sh', ':\n'),
                           ('docs/readme.md', '# readme\n')):
            self.write(path, body)
            self.commit('change '+path)
            self.assertIn('test_literals.py', self.modules()['modules'])
            self.base = self.git('rev-parse', 'HEAD')

    def test_MUTATION_TRUSTED_DIFF_REPLACED(self):
        self.write('sup/alpha.py', 'VALUE=2\n')
        head = self.commit('change alpha')
        result = subprocess.run(['python3', '-I', '-B', str(SELECTOR), '--root', str(self.root),
                                 '--base', self.base, '--head', head, '--config',
                                 str(self.root/'sup/ci/test-scope.json'), '--changed-path', 'unrelated.py'],
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        moved = subprocess.run(['python3', '-I', '-B', str(SELECTOR), '--root', str(self.root),
                                '--base', self.base, '--head', self.base, '--config',
                                str(self.root/'sup/ci/test-scope.json')], capture_output=True, text=True)
        self.assertNotEqual(moved.returncode, 0)
        self.assertIn('checked-out HEAD', moved.stderr)
        self.assertIn('test_direct.py', json.loads(subprocess.run(
            ['python3', '-I', '-B', str(SELECTOR), '--root', str(self.root), '--base', self.base,
             '--head', head, '--config', str(self.root/'sup/ci/test-scope.json')],
            capture_output=True, text=True, check=True).stdout)['modules'])

    def test_high_risk_reader_expansion_covers_landing_and_cmdlink(self):
        self.write('sup/checks/indirect_only.py',
                   "SOURCE='reader-prefix:sup/landing_parts/other-part.py'\n")
        self.write('sup/tests/test_indirect_only.py', 'from sup.checks import indirect_only\n')
        self.commit('indirect reader fixture')
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/landing_parts/assembly.py', 'VALUE=2\n')
        self.commit('assembly change read only by indirect verifier')
        modules = set(self.modules()['modules'])
        self.assertIn('test_indirect_only.py', modules)
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/landing_parts/assembly.py', 'VALUE=3\n')
        self.commit('change assembly')
        modules = set(self.modules()['modules'])
        self.assertTrue({'test_landing_extraction.py', 'test_landing_extraction_revisions.py',
                         'test_behavior_reason_required.py'} <= modules)
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/cmdlink/source.py', 'VALUE=2\n')
        self.commit('change cmdlink source')
        modules = set(self.modules()['modules'])
        self.assertTrue({'test_size_migration_landing.py', 'test_cmdlink_extraction.py',
                         'test_size_revision.py'} <= modules)

    def test_MUTATION_INDIRECT_READER_DROPPED(self):
        self.write('sup/data/reader-manifest.json', '{"version": 1}\n')
        self.write('sup/checks/manifest_reader.py',
                   "MANIFEST='reader-path:sup/data/reader-manifest.json:active'\n")
        self.write('sup/tests/test_manifest_reader.py',
                   'from sup.checks import manifest_reader\n')
        config = json.loads((self.root/'sup/ci/test-scope.json').read_text())
        config['import_depth'] = 1
        (self.root/'sup/ci/test-scope.json').write_text(json.dumps(config))
        self.commit('manifest reader fixture')
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/data/reader-manifest.json', '{"version": 2}\n')
        self.commit('change manifest consumed by reader')
        self.assertIn('test_manifest_reader.py', self.modules()['modules'])

    def test_deleted_import_target_alone_selects_direct_and_transitive_importers(self):
        self.git('rm', 'sup/beta.py')
        self.commit('delete beta only')
        self.assertTrue({'test_direct.py', 'test_transitive.py'} <= set(self.modules()['modules']))

    def test_test_basename_outside_discovery_root_is_unmapped(self):
        path = 'companion/devtools/tests/test_gate_imports_ast.py'
        self.write(path, 'VALUE=1\n')
        self.commit('add out-of-scope test basename')
        result = self.modules()
        self.assertIn(path, result['unmapped'])
        self.assertTrue({'test_core.py', 'e2e/smoke.py'} <= set(result['modules']))

    def test_MUTATION_UNMAPPED_SILENT(self):
        self.write('opaque.bin', 'opaque\n')
        self.commit('add opaque')
        result = self.modules()
        self.assertIn('opaque.bin', result['unmapped'])
        self.assertTrue({'test_core.py', 'e2e/smoke.py'} <= set(result['modules']))
        self.assertNotIn('test_direct.py', result['modules'])

    def test_unreferenced_supported_paths_are_reported_unmapped(self):
        for path, body in (
            ('unmapped/script.sh', '#!/bin/sh\n'),
            ('unmapped/data.json', '{"unused": true}\n'),
            ('unmapped/notes.md', '# unused\n'),
        ):
            self.write(path, body)
            self.commit('add '+path)
            result = self.modules()
            self.assertIn(path, result['unmapped'], result)
            self.base = self.git('rev-parse', 'HEAD')

    def test_MUTATION_HIGH_RISK_NARROW(self):
        paths = ('sup/landing_parts/target.py', 'sup/checks/target.py',
                 'sup/prep/target.py', 'sup/cmdlink/target.py')
        self.write('sup/checks/high_risk_reader.py',
                   "SOURCE='reader-prefix:sup/landing_parts/;sup/checks/;"
                   "sup/prep/;sup/cmdlink/'\n")
        self.write('sup/tests/test_high_risk_reader.py',
                   'from sup.checks import high_risk_reader\n')
        for path in paths:
            self.write(path, 'VALUE=1\n')
        self.commit('high-risk reader fixture')
        self.base = self.git('rev-parse', 'HEAD')
        for path in paths:
            self.write(path, 'VALUE=2\n')
            self.commit('change '+path)
            result = self.modules()
            self.assertIn('test_high_risk_reader.py', result['modules'])
            self.assertIn(path, result['high_risk'])
            self.base = self.git('rev-parse', 'HEAD')

    def test_MUTATION_CORE_OMITTED(self):
        self.write('sup/alpha.py', 'VALUE=2\n')
        self.commit('ordinary change')
        self.assertTrue({'test_core.py', 'e2e/smoke.py'} <= set(self.modules()['modules']))


if __name__ == '__main__':
    unittest.main()
