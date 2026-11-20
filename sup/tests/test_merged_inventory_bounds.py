import gzip
import base64
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import merged_inventory as module

HEAD='a'*40
NOW=1_800_000_000

def row(number=1,body=''):
    return dict(number=number,title='fixture',base={'ref':'main'},body=body,updated_at='2026-01-01T00:00:00Z',merged_at='2026-01-01T00:00:00Z')

def cache(rows,observed=NOW):
    return gzip.compress(json.dumps(dict(rows=rows,observed=observed)).encode())

class MergedInventoryBoundsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.fetched=[row(90)]
        self.calls=[]
    def tearDown(self):self.temp.cleanup()
    def fetch(self,since):self.calls.append(since);return self.fetched
    def write(self,path,data):path.write_bytes(data)
    def assert_fetch_result(self,expected=None):
        self.assertTrue(self.calls);self.assertEqual(module.inventory(self.root,HEAD,self.fetch,NOW),expected or self.fetched)

    def test_valid_small_cache_control(self):
        self.write(self.root/f'inventory-{HEAD}.json.gz',cache([row(2)]))
        self.assertEqual(module.inventory(self.root,HEAD,self.fetch,NOW),[row(2)]);self.assertFalse(self.calls)

    def test_corrupt_cache_falls_back_to_live_fetch(self):
        malformed=json.dumps(dict(rows=[dict(row(),number='1')],observed=NOW)).encode()
        for corrupt in (cache([row()])[:-5],gzip.compress(b'not deflate')[:-8]+b'badcrc!!',gzip.compress(b'{"rows":['+b'['*10000+b'0'+b']'*10000+b'],"observed":1800000000}'),gzip.compress(malformed)):
            with self.subTest(size=len(corrupt)):
                for p in self.root.glob('*.json.gz'):p.unlink()
                self.write(self.root/f'inventory-{HEAD}.json.gz',corrupt);self.calls.clear()
                self.assertEqual(module.inventory(self.root,HEAD,self.fetch,NOW),self.fetched);self.assertTrue(self.calls)

    def test_valid_gzip_member_with_garbage_suffix_falls_back_to_live_fetch(self):
        self.write(self.root/f'inventory-{HEAD}.json.gz',cache([row(2)])+b'garbage')
        self.assertEqual(module.inventory(self.root,HEAD,self.fetch,NOW),self.fetched);self.assertTrue(self.calls)

    def test_valid_gzip_member_with_second_member_falls_back_to_live_fetch(self):
        self.write(self.root/f'inventory-{HEAD}.json.gz',cache([row(2)])+gzip.compress(b'{}'))
        self.assertEqual(module.inventory(self.root,HEAD,self.fetch,NOW),self.fetched);self.assertTrue(self.calls)

    def test_pre_fetch_symlink_cache_falls_back_to_live_fetch(self):
        outside=self.root/'outside.gz';self.write(outside,cache([row(2)]));self.assertEqual(module.inventory(self.root,HEAD,self.fetch,NOW),self.fetched)
        candidate=self.root/f'inventory-{HEAD}.json.gz';candidate.unlink();candidate.symlink_to(outside);self.calls.clear()
        self.assertEqual(module.inventory(self.root,HEAD,self.fetch,NOW),self.fetched);self.assertTrue(self.calls)

    def test_lock_time_exact_head_symlink_recheck_falls_back_to_fetch(self):
        observed=time.time();now=observed-1
        outside=self.root/'outside.gz';self.write(outside,cache([row(2)],observed))
        def replace(since):
            (self.root/f'inventory-{HEAD}.json.gz').symlink_to(outside);return self.fetched
        result=module.inventory(self.root,HEAD,replace,now)
        self.assertEqual(result,self.fetched)

    def test_compressed_over_limit_cache_falls_back_to_live_fetch(self):
        with patch.object(module,'MAX_COMPRESSED_CACHE_BYTES',200):
            self.write(self.root/f'inventory-{HEAD}.json.gz',cache([row(body=os.urandom(512).hex())]))
            self.assertEqual(module.inventory(self.root,HEAD,self.fetch,NOW),self.fetched);self.assertTrue(self.calls)

    def test_production_compressed_limit_plus_one_is_rejected(self):
        path=self.root/f'inventory-{HEAD}.json.gz'
        prefix=b'{"observed":1800000000,"rows":[{"number":2,"title":"fixture","base":{"ref":"main"},"body":"'
        suffix=b'","updated_at":"2026-01-01T00:00:00Z","merged_at":"2026-01-01T00:00:00Z"}]}'
        with path.open('wb') as raw, gzip.GzipFile(fileobj=raw,mode='wb',mtime=0) as zipped:
            zipped.write(prefix)
            for _ in range((32*1024*1024)//(3*1024*1024)+1):
                zipped.write(base64.b64encode(os.urandom(3*1024*1024)))
            zipped.write(suffix)
        self.assertGreater(path.stat().st_size,32*1024*1024)
        with patch.object(module.zlib,'decompressobj',wraps=module.zlib.decompressobj) as decoder:
            self.assertEqual(module.inventory(self.root,HEAD,self.fetch,NOW),self.fetched)
            decoder.assert_not_called()
        self.assertTrue(self.calls)

    def test_expansion_heavy_valid_json_cache_falls_back_to_live_fetch(self):
        expanded=json.dumps(dict(rows=[row()],observed=NOW)).encode()+b' '*1000
        with patch.object(module,'MAX_DECOMPRESSED_CACHE_BYTES',len(expanded)-10):
            path=self.root/f'inventory-{HEAD}.json.gz';self.write(path,gzip.compress(expanded))
            with self.assertRaises(module.CacheLimitError):module._decode_cache(path)
            self.assertEqual(module.inventory(self.root,HEAD,self.fetch,NOW),self.fetched);self.assertTrue(self.calls)

    def test_row_count_over_limit_cache_falls_back_to_live_fetch(self):
        with patch.object(module,'MAX_CACHE_ROWS',1):
            self.write(self.root/f'inventory-{HEAD}.json.gz',cache([row(1),row(2)]))
            self.assertEqual(module.inventory(self.root,HEAD,self.fetch,NOW),self.fetched);self.assertTrue(self.calls)

    def test_oversized_rows_are_purged_and_returned(self):
        self.fetched=[row(i) for i in range(1,4)]
        with patch.object(module,'MAX_CACHE_ROWS',2):self.assert_publish_rejected()

    def test_oversized_decoded_result_is_purged_and_returned(self):
        self.fetched=[row(body='x'*2000)]
        with patch.object(module,'MAX_DECOMPRESSED_CACHE_BYTES',1000):self.assert_publish_rejected()

    def test_oversized_compressed_result_is_purged_and_returned(self):
        self.fetched=[row(body='0123456789'*100)]
        with patch.object(module,'MAX_COMPRESSED_CACHE_BYTES',100):self.assert_publish_rejected()

    def assert_publish_rejected(self):
        prior=self.root/('inventory-'+'b'*40+'.json.gz')
        self.write(prior,cache([]))
        expected=self.fetched;self.assertEqual(module.inventory(self.root,HEAD,self.fetch,NOW),expected)
        self.assertTrue(self.calls);self.assertFalse(prior.exists());self.assertEqual(list(self.root.glob('*.json.gz')),[])

if __name__=='__main__':unittest.main()
