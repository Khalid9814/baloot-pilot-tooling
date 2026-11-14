"""Transient gh failures and durable, SHA-bound merged evidence at the real API boundary."""
import copy
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import plan_evidence as evidence


PR=dict(number=7,merged_at='2026-11-12T00:00:00Z',merge_commit_sha='a'*40,
        head=dict(sha='b'*40),created_at='2026-11-01T00:00:00Z')
FILES='pulls/7/files?per_page=100'


def provider(merged=None):
    p=evidence.Provider.__new__(evidence.Provider)
    p.inputs={};p.memo={};p.api_budget=20
    p.merged=copy.deepcopy([PR] if merged is None else merged);p.open_prs=[]
    return p


def result(value=None,stderr=b'',rc=0,raw=None):
    return subprocess.CompletedProcess([],rc,json.dumps(value).encode() if raw is None else raw,stderr)


class Retry(unittest.TestCase):
    def test_transient_failures_retry_through_wrapper_and_spend_budget(self):
        for error in (b'gh: Bad Gateway (HTTP 502)',b'HTTP 503 Service Unavailable',
                      b'gh: connection reset by peer',b'net/http: TLS handshake timeout',
                      b'HTTP 429 Too Many Requests',b'gh: secondary rate limit (HTTP 403)'):
            with self.subTest(error=error),patch.object(evidence.subprocess,'run',
                    side_effect=[result(stderr=error,rc=1),result({'number':7})]) as run, \
                    patch('time.sleep') as sleep:
                p=provider();self.assertEqual(p.api('pulls/7'),{'number':7})
                self.assertEqual(p.api_budget,18);self.assertEqual(run.call_count,2)
                self.assertEqual(run.call_args_list[0],run.call_args_list[1])
                self.assertIn('_gh_call',run.call_args.args[0][2]);sleep.assert_called_once()
                self.assertEqual(json.loads(p.inputs['github:pulls/7']),{'number':7})

    def test_retry_after_seconds_and_http_date_are_capped(self):
        for header,expected in [('3',3),('999',5),('Thu, 12 Nov 2099 00:00:00 GMT',5)]:
            with self.subTest(header=header),patch.object(evidence.subprocess,'run',side_effect=[
                    result(stderr=('HTTP 429\nRetry-After: '+header).encode(),rc=1),result([])]), \
                    patch('time.sleep') as sleep:
                provider().api('fixture');sleep.assert_called_once_with(expected)

    def test_timeout_exception_retries(self):
        with patch.object(evidence.subprocess,'run',side_effect=[
                subprocess.TimeoutExpired(['gh'],120,stderr=b'connection timed out'),result([])]),patch('time.sleep'):
            p=provider();self.assertEqual(p.api('fixture'),[]);self.assertEqual(p.api_budget,18)

    def test_response_header_retry_after_and_body_bytes(self):
        raw=b'{ "number": 7 }\n'
        with patch.object(evidence.subprocess,'run',side_effect=[
                result(stderr=b'gh: secondary rate limit (HTTP 403)',rc=1,
                       raw=b'HTTP/2.0 403 Forbidden\r\nRetry-After: 4\r\n\r\n{}'),
                result(raw=b'HTTP/2.0 200 OK\r\nContent-Type: application/json\r\n\r\n'+raw)]) as run,patch('time.sleep') as sleep:
            p=provider();self.assertEqual(p.api('pulls/7'),{'number':7})
            sleep.assert_called_once_with(4);self.assertIn('--include',run.call_args.args[0])
            self.assertEqual(p.inputs['github:pulls/7'],raw)

    def test_attempt_cap_and_sanitized_failure(self):
        error=(b'\x1b[31mgh: HTTP 503\nAuthorization: Bearer abc-private\n'
               b'token=private-value https://user:password@example.test/?secret=oops '
               b'ghp_abcdefghijk github_pat_abcdefghijk\x1b[0m')
        with patch.object(evidence.subprocess,'run',return_value=result(stderr=error,rc=1)) as run,patch('time.sleep'):
            p=provider()
            with self.assertRaises(ValueError) as raised:p.api('fixture')
            message=str(raised.exception)
            self.assertIn('3 attempts',message);self.assertIn('HTTP 503',message)
            for secret in ('abc-private','private-value','password','oops','ghp_abcdefghijk','github_pat_abcdefghijk','\x1b'):
                self.assertNotIn(secret,message)
            self.assertLess(len(message),400);self.assertEqual(run.call_count,3)
            self.assertEqual(p.api_budget,17);self.assertEqual(p.inputs,{})

    def test_nontransient_and_malformed_json_fail_immediately(self):
        for rc,error,raw in [(1,b'gh: Not Found (HTTP 404)',b''),
                             (1,b'gh: Bad credentials (HTTP 401)',b''),
                             (1,b'gh: Resource not accessible (HTTP 403)',b''),
                             (4,b'gh: authentication required; connection timeout',b''),
                             (1,b'unknown failure',b''),(0,b'',b'{broken')]:
            with self.subTest(error=error,raw=raw),patch.object(evidence.subprocess,'run',
                    return_value=result(stderr=error,rc=rc,raw=raw)) as run,patch('time.sleep') as sleep:
                p=provider()
                with self.assertRaises(ValueError) as raised:p.api('fixture')
                self.assertIn('1 attempt',str(raised.exception))
                self.assertEqual(run.call_count,1);sleep.assert_not_called()
                self.assertEqual(p.api_budget,19);self.assertEqual(p.inputs,{})

    def test_retry_cannot_exceed_budget_or_replay_completed_pages(self):
        with patch.object(evidence.subprocess,'run',return_value=result(stderr=b'HTTP 500',rc=1)) as run,patch('time.sleep') as sleep:
            p=provider();p.api_budget=1
            with self.assertRaisesRegex(ValueError,'budget.*1 attempt.*HTTP 500'):p.api('fixture')
            self.assertEqual(run.call_count,1);self.assertEqual(p.api_budget,0);sleep.assert_not_called()
        with patch.object(evidence.subprocess,'run',side_effect=[result([{}]*100),
                result(stderr=b'HTTP 502',rc=1),result([])]) as run,patch('time.sleep'):
            p=provider();self.assertEqual(len(p.api('fixture?per_page=100',pages=True)),100)
            self.assertEqual([next(a for a in c.args[0] if a.startswith('repos/')).split('page=')[-1]
                              for c in run.call_args_list],['1','2','2'])
            self.assertEqual(p.api_budget,17)


class MergedMemo(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.home=patch.dict(os.environ,HOME=str(self.root));self.home.start();self.addCleanup(self.home.stop)

    def populate(self):
        p=provider();raw=json.dumps(PR,indent=2).encode()+b'\n'
        with patch.object(evidence.subprocess,'run',side_effect=[result(raw=raw),result([{'filename':'a.py'}])]) as run:
            self.assertTrue(p.pr(7)['pre_plan']);self.assertEqual(p.changed_files(7),['a.py'])
            self.assertEqual(run.call_count,2)
        return p

    def test_new_provider_reuses_exact_live_bytes_without_calls(self):
        live=self.populate();cached=provider()
        with patch.object(evidence.subprocess,'run',side_effect=AssertionError('durable cache missed')):
            self.assertEqual(cached.pr(7),live.pr(7));self.assertEqual(cached.changed_files(7),['a.py'])
        self.assertEqual(cached.api_budget,20);self.assertEqual(cached.inputs,live.inputs)
        self.assertEqual(len(list((self.root/'.cache/baloot-merged').glob('*.json.gz'))),2)

    def test_real_wrapper_accounts_retries_then_new_provider_uses_memo(self):
        binary=self.root/'bin';binary.mkdir();sup=self.root/'sup';sup.mkdir()
        log=self.root/'calls.log';native=self.root/'native.log'
        wrapper=(evidence.SUP/'ghwrap.sh').read_text().replace(
            '/home/khalid/work/baloot-autopilot3/baloot-state/gh-calls.log',str(log))
        wrapper=wrapper.replace('/tmp/ghcache-$(id -u)',str(self.root/'host-cache'))
        (sup/'ghwrap.sh').write_text(wrapper)
        gh=binary/'gh'
        gh.write_text(f'''#!/usr/bin/env python3
from pathlib import Path
import sys
p=Path({str(native)!r})
count=len(p.read_text().splitlines())+1 if p.exists() else 1
with p.open('a') as f:f.write('call\\n')
assert '--include' in sys.argv
if count==1:
 print('HTTP/2.0 503 Unavailable\\r\\nRetry-After: 0\\r\\n\\r\\n{{}}')
 print('gh: unavailable (HTTP 503)',file=sys.stderr)
 raise SystemExit(1)
print('HTTP/2.0 200 OK\\r\\nContent-Type: application/json\\r\\n\\r\\n',end='')
print({json.dumps([{'filename':'a.py'}])!r} if '/files?' in sys.argv[2] else {json.dumps(PR)!r})
''');gh.chmod(0o755)
        with patch.object(evidence,'SUP',sup),patch.dict(os.environ,PATH=str(binary)+':'+os.environ['PATH']):
            live=provider();live.pr(7);self.assertEqual(live.changed_files(7),['a.py'])
            self.assertEqual(live.api_budget,17)
            cached=provider();cached.pr(7);self.assertEqual(cached.changed_files(7),['a.py'])
            self.assertEqual(cached.api_budget,20);self.assertEqual(cached.inputs,live.inputs)
        self.assertEqual(len(log.read_text().splitlines()),3)
        self.assertEqual(len(native.read_text().splitlines()),3)

    def test_files_first_and_paginated_evidence_are_reused(self):
        with patch.object(evidence.subprocess,'run',side_effect=[result([{'filename':'a.py'}]*100),result([])]):
            live=provider();self.assertEqual(len(live.changed_files(7)),100)
        with patch.object(evidence.subprocess,'run',side_effect=AssertionError('durable cache missed')):
            cached=provider();self.assertEqual(cached.changed_files(7),live.changed_files(7))
        self.assertEqual(cached.inputs,live.inputs)

    def test_either_sha_change_or_missing_binding_invalidates_both_memos(self):
        self.populate()
        for changed in (dict(PR,merge_commit_sha='c'*40),dict(PR,head={'sha':'c'*40}),
                        dict(PR,merge_commit_sha=None),dict(PR,merged_at=None)):
            with self.subTest(changed=changed),patch.object(evidence.subprocess,'run',
                    side_effect=[result(changed),result([{'filename':'new.py'}])]) as run:
                p=provider([changed]);self.assertEqual(p.pr(7)['head'],changed['head'])
                self.assertEqual(p.changed_files(7),['new.py']);self.assertEqual(run.call_count,2)

    def test_open_or_unknown_prs_are_not_durably_cached(self):
        for merged in ([],[dict(PR,merged_at=None)]):
            with self.subTest(merged=merged),patch.object(evidence.subprocess,'run',
                    return_value=result(dict(PR,merged_at=None))) as run:
                provider(merged).pr(7);provider(merged).pr(7);self.assertEqual(run.call_count,2)
        self.assertFalse(list(self.root.rglob('*.json.gz')))

    def test_fresh_bypasses_both_memos_and_live_open_overrides_merged_list(self):
        p=self.populate();opened=dict(PR,merged_at=None)
        with patch.object(evidence.subprocess,'run',side_effect=[result(opened),result([{'filename':'new.py'}])]) as run:
            self.assertIsNone(p.api('pulls/7',fresh=True)['merged_at'])
            self.assertEqual(p.api(FILES,pages=True,fresh=True),[{'filename':'new.py'}])
            self.assertEqual(run.call_count,2)
        # Even an old merged list must not override the newer unmerged read.
        p.memo.pop('github:'+FILES+':pages')
        with patch.object(evidence.subprocess,'run',return_value=result([{'filename':'live.py'}])) as run:
            self.assertEqual(p.changed_files(7),['live.py']);self.assertEqual(run.call_count,1)

    def test_fresh_pr_invalidates_in_memory_files_when_binding_changes(self):
        p=self.populate()
        with patch.object(evidence.subprocess,'run',side_effect=[
                result(dict(PR,head={'sha':'c'*40})),result([{'filename':'new.py'}])]) as run:
            p.api('pulls/7',fresh=True)
            self.assertEqual(p.changed_files(7),['new.py']);self.assertEqual(run.call_count,2)

    def test_open_list_blocks_stale_merged_memo(self):
        self.populate();p=provider();p.open_prs=[dict(PR,merged_at=None)]
        with patch.object(evidence.subprocess,'run',return_value=result(dict(PR,merged_at=None))) as run:
            self.assertIsNone(p.pr(7)['merged_at']);self.assertEqual(run.call_count,1)

    def test_live_merged_read_can_seed_memo_without_list_entry(self):
        p=provider([])
        with patch.object(evidence.subprocess,'run',side_effect=[result(PR),result([{'filename':'a.py'}])]):
            p.pr(7);p.changed_files(7)
        cached=provider()
        with patch.object(evidence.subprocess,'run',side_effect=AssertionError('durable cache missed')):
            cached.pr(7);self.assertEqual(cached.changed_files(7),['a.py'])
        self.assertEqual(p.inputs,cached.inputs)

    def test_corrupt_or_structurally_invalid_memo_is_refetched(self):
        for bad in (b'not gzip',gzip.compress(b'{}'),gzip.compress(b'null'),gzip.compress(b'[]')):
            with self.subTest(bad=bad):
                for path in self.root.rglob('*.json.gz'):path.unlink()
                self.populate()
                for path in self.root.rglob('*.json.gz'):path.write_bytes(bad)
                with patch.object(evidence.subprocess,'run',side_effect=[result(PR),result([])]) as run:
                    p=provider();p.pr(7);self.assertEqual(p.changed_files(7),[])
                    self.assertEqual(run.call_count,2)

    def test_valid_gzip_with_tampered_binding_or_payload_is_refetched(self):
        self.populate();paths=list(self.root.rglob('*.json.gz'));self.assertEqual(len(paths),2)
        for path in paths:
            path.write_bytes(gzip.compress(gzip.decompress(path.read_bytes()).replace(('b'*40).encode(),('c'*40).encode())))
        with patch.object(evidence.subprocess,'run',side_effect=[result(PR),result([])]) as run:
            p=provider();p.pr(7);p.changed_files(7);self.assertEqual(run.call_count,2)

    def test_unwritable_cache_never_prevents_a_live_read(self):
        (self.root/'.cache').write_text('not a directory')
        with patch.object(evidence.subprocess,'run',side_effect=[result(PR),result([])]):
            p=provider();p.pr(7);self.assertEqual(p.changed_files(7),[])
        self.assertIn('github:pulls/7',p.inputs)

    def test_refreshed_mutable_inventory_invalidates_record_but_reuses_files(self):
        self.populate()
        current=dict(PR,updated_at='2026-11-12T01:00:00Z',body='Reverts #8')
        with patch.object(evidence.subprocess,'run',return_value=result(current)) as run:
            p=provider([current]);self.assertEqual(p.pr(7)['body'],'Reverts #8')
            self.assertEqual(p.changed_files(7),['a.py']);self.assertEqual(run.call_count,1)

    def test_mutable_prose_change_with_same_timestamp_invalidates_record(self):
        self.populate()
        current=dict(PR,body='Reverts #8')
        with patch.object(evidence.subprocess,'run',return_value=result(current)) as run:
            self.assertEqual(provider([current]).pr(7)['body'],'Reverts #8')
            self.assertEqual(run.call_count,1)

    def test_durable_pr_memos_share_the_completed_cache_bound(self):
        for n in range(1,8):
            pr=dict(PR,number=n)
            with patch.object(evidence.subprocess,'run',side_effect=[result(pr),result([{'filename':'a.py'}])]):
                p=provider([pr]);p.pr(n);p.changed_files(n)
        files=list((self.root/'.cache/baloot-merged').glob('*.json.gz'))
        self.assertLessEqual(len(files),3)
        self.assertLessEqual(sum(p.stat().st_size for p in files),32*1024*1024)
        with patch.object(evidence.subprocess,'run',side_effect=AssertionError('latest durable memo missed')):
            p=provider([pr]);self.assertEqual(p.pr(7)['number'],7);self.assertEqual(p.changed_files(7),['a.py'])

    def test_latest_pair_survives_equal_publication_mtimes_and_coarse_resolution(self):
        replace=os.replace;utime=os.utime;stamp=1_700_000_000_000_000_000
        def tied_replace(source,target):
            replace(source,target);utime(target,ns=(stamp,stamp))
        def coarse_utime(path,*,ns):
            utime(path,ns=tuple(value//1_000_000_000*1_000_000_000 for value in ns))
        with patch.object(evidence.os,'replace',side_effect=tied_replace), \
             patch.object(evidence.os,'utime',side_effect=coarse_utime):
            for n in range(1,8):
                pr=dict(PR,number=n)
                with patch.object(evidence.subprocess,'run',side_effect=[result(pr),result([{'filename':'a.py'}])]):
                    p=provider([pr]);p.pr(n);p.changed_files(n)
                files=list((self.root/'.cache/baloot-merged').glob('*.json.gz'))
                self.assertLessEqual(len(files),3)
                self.assertLessEqual(sum(path.stat().st_size for path in files),32*1024*1024)
                # Both newest observations survive, independently of glob order.
                latest=[path for path in files if path.name.startswith(f'pr-{n}-')]
                self.assertEqual(len(latest),2)
                record=next(path for path in latest if path.name.endswith('-record.json.gz'))
                changed=next(path for path in latest if path.name.endswith('-files.json.gz'))
                self.assertGreater(changed.stat().st_mtime_ns,record.stat().st_mtime_ns)
                with patch.object(evidence.subprocess,'run',side_effect=AssertionError('latest durable memo missed')):
                    cached=provider([pr]);self.assertEqual(cached.pr(n)['number'],n)
                    self.assertEqual(cached.changed_files(n),['a.py'])
                self.assertEqual(cached.inputs,p.inputs);self.assertEqual(cached.api_budget,20)

    def test_unpersistable_publication_order_discards_only_optional_new_cache(self):
        from merged_inventory import prune
        old=self.root/'old.json.gz';current=self.root/'new.json.gz'
        old.write_bytes(b'old')
        for effect in (None,OSError('mtime unsupported')):
            with self.subTest(effect=effect):
                current.write_bytes(b'new')
                for path in (old,current):os.utime(path,ns=(1_700_000_000_000_000_000,)*2)
                with patch.object(evidence.os,'utime',side_effect=effect,return_value=None):prune(self.root,current)
                self.assertEqual(old.read_bytes(),b'old');self.assertFalse(current.exists())

    def test_busy_inventory_writer_does_not_block_live_pr_evidence(self):
        import fcntl
        root=self.root/'.cache/baloot-merged';root.mkdir(parents=True)
        with (root/'.inventory.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            with patch.object(evidence.subprocess,'run',side_effect=[result(PR),result([{'filename':'a.py'}])]):
                p=provider();self.assertEqual(p.pr(7)['number'],7);self.assertEqual(p.changed_files(7),['a.py'])
        self.assertEqual(list(root.glob('*.json.gz')),[])
        self.assertIn('github:pulls/7',p.inputs)
