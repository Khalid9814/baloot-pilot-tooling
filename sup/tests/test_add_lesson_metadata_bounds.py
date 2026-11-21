"""The real lesson writer refuses metadata generations above the reader cap."""
import copy
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from sup import lesson_index as li
from sup.tests.test_audit8_b10_lessons import LessonAppend, TEXT


class MetadataBounds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.script, self.source, self.queue = LessonAppend().fixture(self.root)
        self.rules = self.source.parent
        self.index_path = self.rules / li.FILES[0]
        self.pending = self.rules / '.standing-lessons.pending'
        index = li.bootstrap(self.source.read_text(), schema_version=2)
        self.index_path.write_text(json.dumps(index))
        (self.rules / li.FILES[1]).write_text(json.dumps(li.empty_core(2)))
        (self.rules / li.FILES[2]).write_text(json.dumps(li.empty_routing(2)))

    def invoke(self, *args):
        env = dict(os.environ, BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0')
        return subprocess.run(['bash', str(self.script), *(args or (TEXT,))], env=env,
                              capture_output=True, text=True, timeout=60)

    def snapshot(self):
        files = {p.name: p.read_bytes() for p in [self.source, *(self.rules / n for n in li.FILES)]}
        files['queue'] = {p.name: p.read_bytes() for p in self.queue.iterdir()}
        return files

    def assert_refused_untouched(self, before, result):
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn('metadata size cap', result.stderr)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.pending.exists())

    def test_generated_index_over_cap_refuses_before_journal(self):
        lesson = 'A' * (li.MAX_METADATA_BYTES - 1000)
        archive = 'STANDING LESSONS\n1. ' + lesson + '\n'
        self.source.write_text(archive)
        index = li.bootstrap(archive, schema_version=2)
        self.index_path.write_text(json.dumps(index, ensure_ascii=False, indent=2) + '\n')
        self.assertLess(len((json.dumps(index, ensure_ascii=False, indent=2) + '\n').encode()),
                        li.MAX_METADATA_BYTES)
        before = self.snapshot()
        self.assert_refused_untouched(before, self.invoke(TEXT))

    def test_oversized_retained_core_and_routing_refuse_append(self):
        for member in ('core', 'routing'):
            with self.subTest(member=member):
                self.setUp()
                base = li.load_json(self.rules / member_file(member))
                if member == 'core':
                    item = dict(id='large', source_ids=[1], text='A valid reviewed core rule.',
                                rationale='R' * (li.MAX_METADATA_BYTES + 1),
                                review=dict(author='supervisor', reviewer='Sol', batch_id='b', source_sha256='0'*64))
                    item['review']['source_sha256'] = li.metadata_review_hash(item, {1: li.load_json(self.index_path)['lessons'][0]})
                    base.update(schema_version=2, rules=[item])
                else:
                    route = dict(id='route', tags=['authority'], applicability=dict(roles=['reviewer'], flows=['prep-review']),
                                 review=dict(author='a', reviewer='b', batch_id='b', source_sha256='0'*64))
                    route['id'] = 'R' * (li.MAX_METADATA_BYTES + 1)
                    route['review']['source_sha256'] = li.metadata_review_hash(route)
                    base.update(schema_version=2, routes=[route])
                path = self.rules / member_file(member)
                path.write_text(json.dumps(base, ensure_ascii=False))
                before = self.snapshot()
                self.assert_refused_untouched(before, self.invoke(TEXT))

    def test_oversized_core_and_routing_updates_refuse_before_journal(self):
        for member in ('core', 'routing'):
            with self.subTest(member=member):
                self.setUp()
                index = li.load_json(self.index_path)
                core = li.load_json(self.rules / li.FILES[1])
                routing = li.load_json(self.rules / li.FILES[2])
                if member == 'core':
                    item = dict(id='large', source_ids=[1], text='A valid reviewed core rule.',
                                rationale='R' * (li.MAX_METADATA_BYTES + 1),
                                review=dict(author='supervisor', reviewer='Sol', batch_id='b', source_sha256='0'*64))
                    item['review']['source_sha256'] = li.metadata_review_hash(
                        item, {1: index['lessons'][0]})
                    core['rules'] = [item]
                else:
                    route = dict(id='R' * (li.MAX_METADATA_BYTES + 1), tags=['authority'],
                                 applicability=dict(roles=['reviewer'], flows=['prep-review']),
                                 review=dict(author='supervisor', reviewer='Sol', batch_id='b', source_sha256='0'*64))
                    route['review']['source_sha256'] = li.metadata_review_hash(route)
                    routing['routes'] = [route]
                candidate = self.root / 'candidate.json'
                candidate.write_text(json.dumps(dict(index=index, core=core, routing=routing)))
                before = self.snapshot()
                result = self.invoke('--update-index', str(candidate), 'supervisor', 'Sol')
                self.assert_refused_untouched(before, result)
                self.assertIn(f'{li.FILES[1 if member == "core" else 2]} exceeds metadata size cap of '
                              f'{li.MAX_METADATA_BYTES} bytes', result.stderr)

    def test_index_only_update_measures_retained_core_disk_bytes_at_exact_cap(self):
        core_path = self.rules / li.FILES[1]

        def update():
            index = li.load_json(self.index_path)
            index['lessons'][1]['dependencies'] = [1]
            candidate = self.root / 'candidate.json'
            candidate.write_text(json.dumps(index))
            return self.invoke('--update-index', str(candidate), 'author', 'reviewer')

        compact = json.dumps(li.empty_core(2), ensure_ascii=False, indent=2) + '\n'
        self.assertEqual(self.invoke().returncode, 0)
        core_path.write_bytes(compact.encode() + b' ' * (li.MAX_METADATA_BYTES - len(compact.encode())))
        self.assertEqual(core_path.stat().st_size, li.MAX_METADATA_BYTES)
        self.assertLess(len(json.dumps(li.load_json(core_path), ensure_ascii=False, indent=2).encode()),
                        li.MAX_METADATA_BYTES)
        accepted = update()
        self.assertEqual(accepted.returncode, 0, accepted.stderr)

        self.setUp()
        self.assertEqual(self.invoke().returncode, 0)
        core_path = self.rules / li.FILES[1]
        core_path.write_bytes(compact.encode() + b' ' * (li.MAX_METADATA_BYTES + 1 - len(compact.encode())))
        self.assertEqual(core_path.stat().st_size, li.MAX_METADATA_BYTES + 1)
        self.assertLess(len(json.dumps(li.load_json(core_path), ensure_ascii=False, indent=2).encode()),
                        li.MAX_METADATA_BYTES)
        before = self.snapshot()
        refused = update()
        self.assert_refused_untouched(before, refused)
        self.assertIn(f'{li.FILES[1]} exceeds metadata size cap of {li.MAX_METADATA_BYTES} bytes', refused.stderr)

    def reviewed_core(self, index):
        item = dict(id='new-rule', source_ids=[1], text='A reviewed rule.',
                    rationale='Keep the metadata publication bounded.',
                    review=dict(author='supervisor', reviewer='Sol', batch_id='b', source_sha256='0'*64))
        item['review']['source_sha256'] = li.metadata_review_hash(
            item, {row['id']: row for row in index['lessons']})
        return dict(schema_version=2, rules=[item])

    def reviewed_routing(self):
        route = dict(id='new-route', tags=['authority'],
                     applicability=dict(roles=['reviewer'], flows=['prep-review']),
                     review=dict(author='supervisor', reviewer='Sol', batch_id='b', source_sha256='0'*64))
        route['review']['source_sha256'] = li.metadata_review_hash(route)
        return dict(schema_version=2, vocabulary_version=1, tags=li.TAGS,
                    roles=li.ROLES, flows=li.FLOWS, routes=[route])

    def write_candidate(self, index, core, routing):
        candidate = self.root / 'candidate.json'
        candidate.write_text(json.dumps(dict(index=index, core=core, routing=routing)))
        return candidate

    def update(self, candidate):
        return self.invoke('--update-index', str(candidate), 'supervisor', 'Sol')

    def test_aux_only_update_measures_unchanged_compact_index_on_disk(self):
        archive = 'STANDING LESSONS\n1. ' + 'X' * (li.MAX_METADATA_BYTES - 5000) + '\n'
        self.source.write_text(archive)
        index = li.bootstrap(archive, schema_version=2)
        compact = json.dumps(index, ensure_ascii=False, separators=(',', ':')).encode()
        adjustment = li.MAX_METADATA_BYTES - 100 - len(compact)
        archive = 'STANDING LESSONS\n1. ' + 'X' * (li.MAX_METADATA_BYTES - 5000 + adjustment) + '\n'
        self.source.write_text(archive)
        index = li.bootstrap(archive, schema_version=2)
        compact = json.dumps(index, ensure_ascii=False, separators=(',', ':')).encode()
        pretty = (json.dumps(index, ensure_ascii=False, indent=2) + '\n').encode()
        self.assertLess(len(compact), li.MAX_METADATA_BYTES)
        self.assertGreater(len(pretty), li.MAX_METADATA_BYTES)
        self.index_path.write_bytes(compact)
        candidate = self.write_candidate(index, self.reviewed_core(index), li.empty_routing(2))
        result = self.update(candidate)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.index_path.read_bytes(), compact)

    def test_aux_only_update_refuses_unchanged_oversized_index_on_disk(self):
        index = li.load_json(self.index_path)
        compact = json.dumps(index, ensure_ascii=False, indent=2) + '\n'
        self.index_path.write_bytes(compact.encode() + b' ' * (li.MAX_METADATA_BYTES + 1 - len(compact.encode())))
        candidate = self.write_candidate(index, self.reviewed_core(index), li.empty_routing(2))
        before = self.snapshot()
        result = self.update(candidate)
        self.assert_refused_untouched(before, result)
        self.assertIn(f'{li.FILES[0]} exceeds metadata size cap of {li.MAX_METADATA_BYTES} bytes', result.stderr)

    def test_full_candidate_update_measures_unchanged_oversized_aux_on_disk(self):
        appended = self.invoke()
        self.assertEqual(appended.returncode, 0, appended.stderr)
        index = li.load_json(self.index_path)
        core = li.empty_core(2)
        item = dict(id='large', source_ids=[1], text='A valid reviewed core rule.',
                    rationale='A compact reviewed rationale.',
                    review=dict(author='supervisor', reviewer='Sol', batch_id='b', source_sha256='0'*64))
        item['review']['source_sha256'] = li.metadata_review_hash(
            item, {row['id']: row for row in index['lessons']})
        core['rules'] = [item]
        core_path = self.rules / li.FILES[1]
        core_bytes = json.dumps(core, ensure_ascii=False).encode()
        core_path.write_bytes(core_bytes + b' ' * (li.MAX_METADATA_BYTES + 1 - len(core_bytes)))
        updated_index = copy.deepcopy(index)
        updated_index['lessons'][1]['dependencies'] = [1]
        candidate = self.write_candidate(updated_index, core, self.reviewed_routing())
        before = self.snapshot()
        result = self.update(candidate)
        self.assert_refused_untouched(before, result)
        self.assertIn(f'{li.FILES[1]} exceeds metadata size cap of {li.MAX_METADATA_BYTES} bytes', result.stderr)

    def test_below_cap_append_and_index_only_update_succeed(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        old = li.load_json(self.index_path)
        new = copy.deepcopy(old)
        new['lessons'][1]['dependencies'] = [1]
        candidate = self.root / 'candidate.json'
        candidate.write_text(json.dumps(new))
        result = self.invoke('--update-index', str(candidate), 'supervisor', 'Sol')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(li.load_json(self.index_path), new)
        self.assertEqual(len(list(self.queue.glob('*.cmd'))), 2)


def member_file(member):
    return {'core': li.FILES[1], 'routing': li.FILES[2]}[member]


if __name__ == '__main__':
    unittest.main()
