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
        return {p.name: p.read_bytes() for p in [self.source, *(self.rules / n for n in li.FILES)]}

    def assert_refused_untouched(self, before, result):
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn('metadata size cap', result.stderr)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.pending.exists())
        self.assertFalse(list(self.queue.iterdir()))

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

    def test_oversized_routing_update_refuses_before_journal(self):
        index = li.load_json(self.index_path)
        core = li.load_json(self.rules / li.FILES[1])
        routing = li.empty_routing(2)
        route = dict(id='R' * (li.MAX_METADATA_BYTES + 1), tags=['authority'],
                     applicability=dict(roles=['reviewer'], flows=['prep-review']),
                     review=dict(author='author', reviewer='reviewer', batch_id='b', source_sha256='0'*64))
        route['review']['source_sha256'] = li.metadata_review_hash(route)
        routing['routes'] = [route]
        candidate = self.root / 'candidate.json'
        candidate.write_text(json.dumps(dict(index=index, core=core, routing=routing)))
        before = self.snapshot()
        self.assert_refused_untouched(before, self.invoke('--update-index', str(candidate), 'author', 'reviewer'))

    def test_below_cap_append_and_index_only_update_succeed(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        old = li.load_json(self.index_path)
        new = copy.deepcopy(old)
        new['lessons'][1]['dependencies'] = [1]
        candidate = self.root / 'candidate.json'
        candidate.write_text(json.dumps(new))
        result = self.invoke('--update-index', str(candidate), 'author', 'reviewer')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(li.load_json(self.index_path), new)
        self.assertEqual(len(list(self.queue.glob('*.cmd'))), 2)


def member_file(member):
    return {'core': li.FILES[1], 'routing': li.FILES[2]}[member]


if __name__ == '__main__':
    unittest.main()
