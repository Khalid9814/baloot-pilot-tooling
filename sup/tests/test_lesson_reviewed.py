"""Stage 3 step 2: reviewed metadata, conservative stale review and writer paths."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from sup import lesson_index as li
from sup import lesson_select as ls
from sup.tests.test_lesson_select import TEXT
from sup.tests.test_audit8_b10_lessons import LessonAppend


def reviewed(row, status='reviewed', replacements=(), author='author', reviewer='reviewer'):
    row.update(review_status=status, tags=['testing'], superseded_by=list(replacements),
               review=dict(author=author, reviewer=reviewer, batch_id='batch-01',
                           source_sha256=row['source_sha256']))
    return row


def route(tags=('testing',), roles=None, flows=None, author='author', reviewer='reviewer'):
    item = dict(id='route-1', tags=list(tags),
                applicability=dict(roles=roles or li.ROLES, flows=flows or ['*']))
    item['review'] = dict(author=author, reviewer=reviewer, batch_id='routing-01',
                          source_sha256=li.metadata_review_hash(item))
    return item


class ReviewedSelection(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.rules = Path(self.tmp.name)
        (self.rules/'standing-lessons.md.lock').touch()
        self.text = TEXT
        self.index = li.bootstrap(TEXT, 2)
        self.core = li.empty_core(2)
        self.routing = li.empty_routing(2)

    def publish(self):
        (self.rules/'standing-lessons.md').write_bytes(self.text.encode())
        for name, data in zip(li.FILES, (self.index, self.core, self.routing)):
            (self.rules/name).write_text(json.dumps(data, ensure_ascii=False))

    def select(self, role='prep', flow='prep-fix'):
        self.publish()
        return ls.select(self.rules, role, flow)

    def ids(self, role='prep', flow='prep-fix'):
        return self.select(role, flow)['manifest']['selected_ids']

    def test_v1_to_v2_is_lossless_unreviewed_and_idempotent_with_dependencies(self):
        for text in (TEXT, TEXT.rstrip('\n'), TEXT.replace('\n', '\r\n')):
            v1 = li.bootstrap(text)
            v1['lessons'][1]['dependencies'] = [55]
            before = copy.deepcopy(v1)
            v2 = li.migrate_index(text, v1)
            self.assertEqual(v1, before)
            self.assertEqual(v2, li.migrate_index(text, v2))
            restored = copy.deepcopy(v2); restored['schema_version'] = 1
            for row in restored['lessons']:
                self.assertIsNone(row.pop('review')); self.assertEqual(row.pop('superseded_by'), [])
                self.assertEqual(row['review_status'], 'unreviewed')
            self.assertEqual(restored, v1)
            self.assertEqual(li.render_archive(v2).encode(), text.encode())
            self.text, self.index = text, v2
            self.publish()
            self.assertEqual(ls.check_shadow(self.rules), 2)
            self.assertEqual(self.select()['text'], text)

    def test_reviewed_omission_requires_route_and_matching_review_source(self):
        reviewed(self.index['lessons'][0])['tags'] = ['security']
        self.assertEqual(self.ids(), [55, 57])  # no route cannot justify omissions
        self.routing['routes'] = [route()]
        self.assertEqual(self.ids(), [57])
        self.routing['routes'] = [route(('security',))]
        self.assertEqual(self.ids(), [55, 57])
        # OR tags: any matching reviewed tag suffices.
        self.routing['routes'] = [route(('security', 'testing'))]
        self.assertEqual(self.ids(), [55, 57])

    def test_stale_review_reincludes_but_stale_publication_fails_closed(self):
        row = reviewed(self.index['lessons'][0]); row['tags'] = ['security']
        self.routing['routes'] = [route()]
        self.assertEqual(self.ids(), [57])
        after = self.text.replace('complete rule', 'complete obligation')
        self.index = li.appended_index(self.text, self.index, after)
        self.text = after
        self.assertEqual(li.review_status(self.index['lessons'][0]), 'unreviewed')
        self.assertEqual(self.ids(), [55, 57])
        self.publish(); (self.rules/'standing-lessons.md').write_text(after+'\n')
        with self.assertRaisesRegex(ValueError, 'hash|round-trip'):
            ls.select(self.rules, 'prep', 'prep-fix')

    def test_supported_append_keeps_version_and_makes_old_separator_review_stale(self):
        reviewed(self.index['lessons'][-1])
        after = self.text+'\n58. Preserve full source for every newly appended unreviewed lesson.\n'
        new = li.appended_index(self.text, self.index, after)
        self.assertEqual(new['schema_version'], 2)
        self.assertEqual(li.review_status(new['lessons'][1]), 'unreviewed')
        self.assertEqual(new['lessons'][1]['review'], self.index['lessons'][1]['review'])
        self.assertEqual(new['lessons'][2]['review_status'], 'unreviewed')

    def test_reviewed_applicability_routes_or_matching_and_unknown_context(self):
        row = reviewed(self.index['lessons'][0]); row['tags'] = ['security']
        row['applicability'] = dict(roles=['reviewer'], flows=['prep-review'])
        self.routing['routes'] = [route(('security',), ['reviewer'], ['prep-review'])]
        self.assertEqual(self.ids('cloud-review', 'prep-review'), [55, 57])
        self.assertEqual(self.ids('prep', 'prep-fix'), [57])
        self.assertEqual(self.ids('unknown', 'unknown'), [55, 57])
        self.assertEqual(self.ids('reviewer', 'prep-review'), [55, 57])
        # Unreviewed applicability and tags never justify omission.
        row.update(review_status='unreviewed', review=None)
        self.assertEqual(self.ids('prep', 'prep-fix'), [55, 57])

    def test_dependencies_restore_reviewed_lesson_even_when_tags_do_not_match(self):
        reviewed(self.index['lessons'][0])['tags'] = ['security']
        self.index['lessons'][1]['dependencies'] = [55]
        self.routing['routes'] = [route()]
        self.assertEqual(self.ids(), [55, 57])
        self.assertIn('dependency:57', self.select()['manifest']['reasons']['55'])

    def test_supersession_only_direct_fresh_reviewed_included_replacements(self):
        reviewed(self.index['lessons'][0], 'superseded', [57])
        reviewed(self.index['lessons'][1])
        self.routing['routes'] = [route()]
        self.assertEqual(self.ids(), [57])
        self.routing['routes'] = [route(('security',))]
        self.assertEqual(self.ids(), [55])  # replacement not included
        self.routing['routes'] = [route()]
        self.index['lessons'][1]['review']['source_sha256'] = '0'*64
        self.assertEqual(self.ids(), [55, 57])  # stale replacement included but cannot retire source
        self.index['lessons'][1]['review']['source_sha256'] = self.index['lessons'][1]['source_sha256']
        self.index['lessons'][0]['review']['source_sha256'] = '0'*64
        self.assertEqual(self.ids(), [55, 57])  # stale supersession loses all omission power

    def test_superseded_chains_dangling_cycles_and_dependency_priority(self):
        after = self.text+'\n58. The terminal replacement must be reviewed and included before omission.\n'
        self.index = li.appended_index(self.text, self.index, after); self.text = after
        a, b, c = self.index['lessons']
        reviewed(a, 'superseded', [57]); reviewed(b, 'superseded', [58]); reviewed(c)
        self.routing['routes'] = [route()]
        self.assertEqual(self.ids(), [55, 58])  # no inferred transitive coverage
        c['dependencies'] = [57]
        with self.assertRaisesRegex(ValueError, 'cycle'): self.ids()
        c['dependencies'] = []
        for replacements in ([55], [999], [58, 58], []):
            a['superseded_by'] = replacements
            with self.subTest(replacements=replacements), self.assertRaises(ValueError): self.ids()
        a['superseded_by'] = [57]; b['superseded_by'] = [55]
        with self.assertRaisesRegex(ValueError, 'cycle'): self.ids()
        b['superseded_by'] = [58]
        # An independent selected lesson can depend on the superseded source.
        a.update(review_status='unreviewed', review=None, superseded_by=[], dependencies=[57])
        self.assertEqual(self.ids(), [55, 57, 58])

    def test_core_citations_review_limits_and_stale_core_retains_sources(self):
        reviewed(self.index['lessons'][0])['tags'] = ['security']
        self.routing['routes'] = [route()]
        item = dict(id='core-1', source_ids=[55], text='Preserve every necessary exception.',
                    rationale='Universal preservation obligation.')
        item['review'] = dict(author='supervisor', reviewer='Sol', batch_id='core-01',
                              source_sha256=li.metadata_review_hash(item, {r['id']: r for r in self.index['lessons']}))
        self.core['rules'] = [item]
        self.assertEqual(self.ids(), [55, 57])
        self.assertIn('\nCORE\n'+item['text'], self.select()['text'])
        item['review']['source_sha256'] = '0'*64
        self.assertEqual(self.ids(), [55, 57])
        self.assertNotIn('\nCORE\n', self.select()['text'])
        item['text'] = ' '.join(['rule']*1201)
        with self.assertRaisesRegex(ValueError, '1200'): self.ids()
        item['text'] = 'Preserve exceptions.'
        item['review']['author'] = 'someone'
        with self.assertRaisesRegex(ValueError, 'supervisor'): self.ids()
        item['review']['author'] = 'supervisor'
        self.core['rules'] = [dict(item, id=f'core-{n}') for n in range(21)]
        with self.assertRaises(ValueError): self.ids()

    def test_malformed_v2_fails_closed_real_cli_emits_no_source(self):
        baseline = copy.deepcopy(self.index)
        row_changes = {'review_status': 'unknown', 'review': {}, 'superseded_by': [True],
                       'tags': ['host-name'], 'enforcement': {'command': 'echo bad'},
                       'applicability': {'roles': [], 'flows': ['*']}, 'unexpected': True}
        for field, value in row_changes.items():
            self.index = copy.deepcopy(baseline); self.index['lessons'][0][field] = value
            self.publish()
            result = subprocess.run([sys.executable, '-B', str(Path(ls.__file__)), 'select',
                                     str(self.rules), '--role', 'prep'], capture_output=True, text=True)
            with self.subTest(field=field):
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(result.stdout, '')
        self.index = baseline
        reviewed(self.index['lessons'][0], author='same', reviewer='SAME')
        with self.assertRaisesRegex(ValueError, 'distinct'): self.ids()
        self.index = baseline = li.bootstrap(self.text, 2)
        self.routing['routes'] = [route()]; self.routing['routes'][0]['tags'] = ['security']
        with self.assertRaisesRegex(ValueError, 'route review hash'): self.ids()

    def test_v2_inconsistent_states_duplicate_ids_and_dangling_core_fail_closed(self):
        original = copy.deepcopy(self.index)
        for change in ('missing-review', 'review-on-unreviewed', 'reviewed-replacement',
                       'superseded-empty', 'wildcard-mixed', 'missing-tags'):
            self.index = copy.deepcopy(original)
            row = self.index['lessons'][0]
            if change == 'missing-review': row['review_status'] = 'reviewed'
            if change == 'review-on-unreviewed': reviewed(row); row['review_status'] = 'unreviewed'
            if change == 'reviewed-replacement': reviewed(row); row['superseded_by'] = [57]
            if change == 'superseded-empty': reviewed(row, 'superseded')
            if change == 'wildcard-mixed': row['applicability']['flows'] = ['*', 'prep-fix']
            if change == 'missing-tags': reviewed(row); row['tags'] = []
            with self.subTest(change=change), self.assertRaises(ValueError): self.ids()
        self.index = original
        item = dict(id='core-1', source_ids=[999], text='Preserve necessary exceptions.',
                    rationale='Universal rule.', review=dict(author='supervisor', reviewer='Sol',
                    batch_id='core-01', source_sha256='0'*64))
        self.core['rules'] = [item]
        with self.assertRaisesRegex(ValueError, 'dangling'): self.ids()
        self.core['rules'] = []
        self.routing['routes'] = [route(), route()]
        with self.assertRaisesRegex(ValueError, 'duplicate'): self.ids()


    def test_v2_schema_definitions_are_valid(self):
        for schema in (li.INDEX_V2_SCHEMA, li.CORE_V2_SCHEMA, li.ROUTING_V2_SCHEMA):
            li.Draft202012Validator.check_schema(schema)


class ReviewedWriter(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.script, self.source, self.queue = LessonAppend().fixture(self.root)
        self.rules = self.source.parent
        self.index_path = self.rules/li.FILES[0]
        self.candidate = self.root/'candidate.json'

    def invoke(self, candidate, author='author', reviewer='reviewer', env=None):
        self.candidate.write_text(json.dumps(candidate))
        return subprocess.run(['bash', str(self.script), '--update-index', str(self.candidate), author, reviewer],
                              env=env, capture_output=True, text=True, timeout=20)

    def migrate(self):
        old = li.load_json(self.index_path)
        candidate = li.migrate_index(self.source.read_text(), old)
        before = self.source.read_bytes()
        result = self.invoke(candidate)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(li.load_json(self.index_path), candidate)
        self.assertEqual(before, self.source.read_bytes())
        return candidate

    def test_real_writer_migration_review_identity_binding_and_append_staleness(self):
        index = self.migrate()
        reviewed(index['lessons'][0])
        result = self.invoke(index)
        self.assertEqual(result.returncode, 0, result.stderr)
        reviewed(index['lessons'][0], author='other')
        self.assertNotEqual(self.invoke(index).returncode, 0)
        current = li.load_json(self.index_path)
        self.assertEqual(current['lessons'][0]['review']['author'], 'author')
        result = subprocess.run(['bash', str(self.script), 'Append a new incident while retaining every previously reviewed metadata record.'],
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        current = li.load_json(self.index_path)
        self.assertEqual(current['schema_version'], 2)
        self.assertEqual(li.review_status(current['lessons'][0]), 'unreviewed')
        self.assertEqual(ls.check_shadow(self.rules), 2)

    def test_same_or_blank_author_reviewer_refused_before_journal_or_effects(self):
        candidate = li.migrate_index(self.source.read_text(), li.load_json(self.index_path))
        (self.rules/'standing-lessons.md.lock').touch()
        before = {p.name: p.read_bytes() for p in self.rules.iterdir()}
        for author, reviewer in [('same', 'same'), ('same', 'SAME'), (' same ', 'same'), ('', 'reviewer')]:
            self.assertNotEqual(self.invoke(candidate, author, reviewer).returncode, 0)
            self.assertEqual(before, {p.name: p.read_bytes() for p in self.rules.iterdir()})
            self.assertFalse(list(self.queue.iterdir()))

    def test_malformed_v2_candidate_and_downgrade_refused_without_publication(self):
        index = self.migrate()
        before = self.index_path.read_bytes()
        for change in ('missing-review', 'dangling', 'downgrade'):
            bad = copy.deepcopy(index)
            if change == 'missing-review': bad['lessons'][0]['review_status'] = 'reviewed'
            if change == 'dangling': reviewed(bad['lessons'][0], 'superseded', [999])
            if change == 'downgrade': bad = li.bootstrap(self.source.read_text())
            self.assertNotEqual(self.invoke(bad).returncode, 0)
            self.assertEqual(before, self.index_path.read_bytes())
            self.assertFalse((self.rules/'.standing-lessons.pending').exists())

    def test_core_supported_writer_requires_supervisor_sol_and_current_coverage(self):
        index = self.migrate()
        item = dict(id='core-1', source_ids=[1], text='Preserve all necessary conditions.',
                    rationale='Universal obligation.')
        item['review'] = dict(author='supervisor', reviewer='Sol', batch_id='core-01',
                              source_sha256=li.metadata_review_hash(item, {1:index['lessons'][0]}))
        candidate = dict(index=index, core=li.empty_core(2), routing=li.empty_routing(2))
        candidate['core']['rules'] = [item]
        self.assertNotEqual(self.invoke(candidate).returncode, 0)
        result = self.invoke(candidate, 'supervisor', 'Sol')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('CORE', ls.select(self.rules, 'prep', 'prep-fix')['text'])
        item['text'] = 'Preserve the conditions after changing this rule.'
        self.assertNotEqual(self.invoke(candidate, 'supervisor', 'Sol').returncode, 0)


    def test_whole_metadata_writer_recovers_interrupted_core_route_publication(self):
        index = self.migrate(); reviewed(index['lessons'][0])
        candidate = dict(index=index, core=li.empty_core(2), routing=li.empty_routing(2))
        candidate['routing']['routes'] = [route()]
        hook = self.root/'hook'; hook.mkdir()
        (hook/'sitecustomize.py').write_text(
            'import os\noriginal=os.replace\n'
            'def replace(src,dst):\n'
            '    if str(dst)==os.environ["CRASH_DEST"]: os._exit(71)\n'
            '    return original(src,dst)\n'
            'os.replace=replace\n')
        env = dict(os.environ, PYTHONPATH=str(hook), CRASH_DEST=str(self.rules/li.FILES[2]))
        self.assertEqual(self.invoke(candidate, env=env).returncode, 71)
        with self.assertRaisesRegex(ValueError, 'pending'): ls.select(self.rules, 'prep', 'prep-fix')
        result = self.invoke(candidate)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.rules/'.standing-lessons.pending').exists())
        self.assertEqual(li.load_generation(self.rules)['routing'], candidate['routing'])
        self.assertEqual(ls.select(self.rules, 'prep', 'prep-fix')['manifest']['selected_ids'], [1])
        audit = [li.load_json(p) for p in self.rules.glob('.standing-lessons.update-*.json')]
        self.assertTrue(any(r['version'] == 4 and r['aux_after'][1] == candidate['routing'] for r in audit))
        candidate['routing']['routes'][0] = route(author='other')
        self.assertNotEqual(self.invoke(candidate).returncode, 0)


if __name__ == '__main__':
    unittest.main()
