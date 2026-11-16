"""Fixed installed-plan query translations retain real REST identities, no GO."""
import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from health_parts import merge_probe_reads as reads


def pr(number=7):
    return dict(number=number,title='Actual PR',state='open',merged=False,changed_files=1,
                head=dict(sha='a'*40,ref='topic',repo=dict(full_name=reads.REPOSITORY)),
                base=dict(sha='b'*40,ref='main',repo=dict(full_name=reads.REPOSITORY)))


class InstalledReads(unittest.TestCase):
    def service(self,changes=None):
        rows={'pulls?state=open&per_page=100&page=1':[pr()],
              'pulls/7':pr(),'pulls/7/files?per_page=100&page=1':[dict(filename='src/a.py')]}
        rows.update(changes or {});calls=[]
        def get(path):
            calls.append(path)
            if path not in rows:raise AssertionError('unexpected external read '+path)
            value=rows[path]
            return copy.deepcopy(value() if callable(value) else value)
        return get,calls

    def test_open_query_preserves_exact_head_branch_files_and_rechecks(self):
        get,calls=self.service()
        result=json.loads(reads.request(reads.LIST,get))
        self.assertEqual(result,[dict(number=7,title='Actual PR',headRefName='topic',headRefOid='a'*40,
                                      files=[dict(path='src/a.py')])])
        self.assertEqual(calls.count('pulls/7'),2)
        self.assertEqual(calls[0],'pulls?state=open&per_page=100&page=1')

    def test_fixed_merged_alias_query_uses_exact_pull_get_and_boolean(self):
        row=pr();row.update(state='closed',merged=True)
        get,calls=self.service({'pulls/7':row})
        query=['api','graphql','-f','query='+reads.PREFIX+'p7:pullRequest(number:7){merged}}}']
        self.assertEqual(json.loads(reads.request(query,get)),{'data':{'repository':{'p7':{'merged':True}}}})
        self.assertEqual(calls,['pulls/7'])
        row.pop('merged');get,_=self.service({'pulls/7':row})
        with self.assertRaisesRegex(ValueError,'merged fact'):reads.request(query,get)

    def test_no_arbitrary_query_mutation_repository_field_or_alias(self):
        variants=[['api','graphql','-f','query=mutation{deleteSomething}'],
                  ['api','graphql','-f','query='+reads.PREFIX+'p7:pullRequest(number:8){merged}}}'],
                  ['api','graphql','-f','query='+reads.PREFIX+'p7:pullRequest(number:7){merged} p7:pullRequest(number:7){merged}}}'],
                  [*reads.LIST[:-1],'number,title,body'],
                  [value.replace(reads.REPOSITORY,'other/repo') for value in reads.LIST]]
        for argv in variants:
            with self.subTest(argv=argv),self.assertRaises(ValueError):
                reads.request(argv,lambda path:self.fail('refusal must precede external GET'))

    def test_open_limit_and_repeated_page_fail_closed(self):
        get,_=self.service({'pulls?state=open&per_page=100&page=1':[pr(7),pr(7)]})
        with self.assertRaisesRegex(ValueError,'duplicated'):reads.request(reads.LIST,get)
        pages={f'pulls?state=open&per_page=100&page={p}':[pr(n) for n in range((p-1)*100+1,p*100+1)] for p in (1,2,3)}
        get,calls=self.service(pages)
        with self.assertRaisesRegex(ValueError,'bound'):reads.request(reads.LIST,get)
        self.assertEqual(len(calls),3)

    def test_wrong_identity_and_incomplete_file_inventory_never_return_rows(self):
        for changes in ({'number':8},{'changed_files':2},{'changed_files':3000},
                        {'base':dict(sha='b'*40,ref='main',repo=dict(full_name='other/repo'))}):
            row=pr();row.update(changes);get,_=self.service({'pulls/7':row})
            with self.subTest(changes=changes),self.assertRaises(ValueError):reads.request(reads.LIST,get)

    def test_head_race_after_file_read_is_not_rebound_to_new_head(self):
        observations=[pr(),pr()];observations[1]['head']['sha']='c'*40
        get,calls=self.service({'pulls/7':lambda:observations.pop(0)})
        with self.assertRaisesRegex(ValueError,'changed across'):reads.request(reads.LIST,get)
        self.assertEqual(calls.count('pulls/7'),2)

    def test_file_pages_preserve_paths_and_reject_duplicate_or_traversal(self):
        row=pr();row['changed_files']=101
        first=[dict(filename=f'src/{n}.py') for n in range(100)]
        get,_=self.service({'pulls/7':row,'pulls/7/files?per_page=100&page=1':first,
                           'pulls/7/files?per_page=100&page=2':[dict(filename='last.py')]})
        self.assertEqual(len(json.loads(reads.request(reads.LIST,get))[0]['files']),101)
        for paths in ([dict(filename='../outside')],[dict(filename='/outside')],
                      [dict(filename='src/a.py'),dict(filename='src/a.py')]):
            row=pr();row['changed_files']=len(paths)
            get,_=self.service({'pulls/7':row,'pulls/7/files?per_page=100&page=1':paths})
            with self.subTest(paths=paths),self.assertRaises(ValueError):reads.request(reads.LIST,get)
