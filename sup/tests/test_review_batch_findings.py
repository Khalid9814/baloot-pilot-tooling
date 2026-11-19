"""Ledger identity, counting, pending and immutable publication regressions."""
import json
from pathlib import Path
import tempfile
import unittest
from sup.review_batch.findings import build_ledger, publish_ledger

HEAD='a'*40

def inputs():
    return [
        {'kind':'pre_review','source_id':'review-batch-7-'+HEAD+'.pre','data':b'P1 finding\n'},
        {'kind':'luna','source_id':'review-batch-7-'+HEAD+'.luna','data':b'no issue\n'},
        {'kind':'cloud_review','source_id':'review-comment:101','data':b'P1 first\n'},
        {'kind':'cloud_review','source_id':'review-comment:102','data':b'P2 second\n'},
        {'kind':'codex_inline','source_id':'inline-comment:201','data':b'P1 third\n'},
    ]

class FindingsLedger(unittest.TestCase):
    def test_identity_is_head_bound_and_duplicate_rejected(self):
        data=inputs();raw=build_ledger('run-1',HEAD,data);self.assertIn(HEAD.encode(),raw)
        data.append(dict(data[2]))
        with self.assertRaisesRegex(ValueError,'duplicate'):build_ledger('run-1',HEAD,data)
        data=inputs();data[0]['source_id']='sup/review-batch.sh'
        with self.assertRaisesRegex(ValueError,'stable'):build_ledger('run-1',HEAD,data)

    def test_distinct_cloud_comments_on_same_head_do_not_collide(self):
        ledger=json.loads(build_ledger('run-1',HEAD,inputs()))
        ids=[r['source_id'] for r in ledger['sources'] if r['source_kind']=='cloud_review']
        self.assertEqual(ids,['review-comment:101','review-comment:102'])

    def test_raw_record_and_parsed_finding_counts_are_independent(self):
        data=inputs();ledger=json.loads(build_ledger('run-1',HEAD,data))
        cloud=[r for r in ledger['sources'] if r['source_kind']=='cloud_review']
        self.assertEqual(sum(r['records_fetched'] for r in cloud),2)
        self.assertEqual(sum(r['findings_parsed'] for r in cloud),2)
        data[2]['data']=b'P1 one\nP2 two\nP3 three\n'
        ledger=json.loads(build_ledger('run-1',HEAD,data));cloud=[r for r in ledger['sources'] if r['source_kind']=='cloud_review']
        self.assertEqual(sum(r['records_fetched'] for r in cloud),2)
        self.assertEqual(sum(r['findings_parsed'] for r in cloud),4)

    def test_unavailable_source_is_pending_with_reason(self):
        for reason in ('absent','timeout','malformed response'):
            with self.subTest(reason=reason):
                data=inputs();data[1]={'kind':'luna','source_id':'review-batch-7-'+HEAD+'.luna','reason':reason}
                row=next(r for r in json.loads(build_ledger('run-1',HEAD,data))['sources'] if r['source_kind']=='luna')
                self.assertEqual(row['status'],'pending');self.assertTrue(row['reason'])

    def test_ledger_is_write_once_on_collision(self):
        with tempfile.TemporaryDirectory() as directory:
            path=publish_ledger(directory,'run-1',HEAD,inputs());before=path.read_bytes();inode=path.stat().st_ino
            changed=inputs();changed[0]['data']=b'changed\n'
            with self.assertRaisesRegex(ValueError,'collision'):publish_ledger(directory,'run-1',HEAD,changed)
            self.assertEqual(path.read_bytes(),before);self.assertEqual(path.stat().st_ino,inode)

    def test_run_requires_each_source_kind(self):
        data=[row for row in inputs() if row['kind']!='codex_inline']
        with self.assertRaisesRegex(ValueError,'each source kind'):build_ledger('run-1',HEAD,data)

if __name__=='__main__':unittest.main()
