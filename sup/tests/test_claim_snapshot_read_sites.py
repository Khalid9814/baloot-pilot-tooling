import json, os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup'))
import claim_snapshot as leases
from repair_lifecycle import records
from sup.tests.support.claim_snapshot_fixture import ClaimSnapshotFixture, GEN, HOLDER
CHILD = r'''import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1]+'/sup')
import claim_snapshot as c
s,p,site,path,token=Path(sys.argv[2]),'12',sys.argv[3],Path(sys.argv[4]),sys.argv[5]
h=dict(host='khalidWorks',pid=42,boot_id='boot-x',start_time=100.5,claim_generation='a'*32)
c._now_ns=lambda:1_000_000_000_000
try:
 if site in ('state-member','incident-marker','incident-payload'): c._capture(s,p)
 elif site in ('claim-holder-generation','claim-holder','claim-identity'): c._holder(s,p,h)
 elif site=='lease-record': c._load_lease(s,p)
 elif site=='identity-match-generation': c.validate(s,p,h,token)
 elif site=='locked-generation': c.acquire(s,p,h)
 elif site=='snapshot-or-journal': c.recover(s,p,path)
 else: c.capture(path)
 print('ACCEPTED')
except Exception as e: print(type(e).__name__+': '+str(e))'''
SITES = {
    'state-member': ('required-12.txt', 'LeaseRefused: lease input invalid'), 'incident-marker': ('ESCALATE-task-task-incident-x', 'LeaseRefused: lease input invalid'), 'incident-payload': ('task-incident-x/history', 'LeaseRefused: lease input invalid'),
    'claim-holder-generation': ('claimlock-12/generation', 'LeaseRefused: wrong holder'),
    'claim-holder': ('claimlock-12/holder', 'LeaseRefused: wrong holder'), 'claim-identity': ('claimlock-12/identity.json', 'LeaseRefused: claim process identity is unavailable'),
    'lease-record': ('.claim-lease-12.json', 'LeaseRefused: lease corrupt'), 'identity-match-generation': ('claimlock-12/generation', 'LeaseRefused: wrong holder'),
    'locked-generation': ('claimlock-12/generation', 'LeaseRefused: wrong holder'), 'snapshot-or-journal': ('.claim-install-12.json', 'ValueError: claim recovery journal exceeds MAX_SNAPSHOT_BYTES'),
    'capture-destination': ('capture', 'ValueError: regular bounded repair record required: capture'),
}
class ClaimSnapshotReadSites(ClaimSnapshotFixture, unittest.TestCase):
    def child(self, site, path):
        return subprocess.run([sys.executable, '-B', '-c', CHILD, str(ROOT),
            str(self.state), site, str(path), getattr(self,'token','')], capture_output=True, text=True, timeout=3).stdout.strip()
    def test_fifo_refusals_at_all_eleven_sites(self):
        self.assertNotRegex(Path(leases.__file__).read_text(), r'\.read_(?:bytes|text)\s*\(')
        for site, (name, expected) in SITES.items():
            with self.subTest(site=site):
                path = self.state / name
                (self.claim/'generation').write_text(GEN+'\n');(self.claim/'holder').write_text('khalidWorks 42\n');(self.claim/'identity.json').write_text(json.dumps(dict(pid=42,boot='boot-x',created=100.5,observed=100.5)))
                (self.state/'.claim-lease-12.json').unlink(missing_ok=True)
                if site in ('incident-marker','incident-payload'):
                    (self.state/'task-incident-x').mkdir(exist_ok=True);(self.state/'ESCALATE-task-task-incident-x').write_text('incident pr=12\n')
                if site in ('identity-match-generation', 'locked-generation'):
                    with mock.patch.object(leases,'_now_ns',return_value=1_000_000_000_000):
                        self.token=leases.acquire(self.state, '12', HOLDER)['token']
                path.unlink(missing_ok=True); os.mkfifo(path)
                try: self.assertEqual(self.child(site, path), expected)
                finally: path.unlink(missing_ok=True)
    def test_capture_value_errors_map_to_unreadable(self):
        for name in ('required-12.txt', 'ESCALATE-task-task-incident-x', 'payload'):
            with self.subTest(name=name):
                path = self.state / name
                if name in ('ESCALATE-task-task-incident-x','payload'):
                    root=self.state/'task-incident-x';root.mkdir(exist_ok=True);(self.state/'ESCALATE-task-task-incident-x').write_text('incident pr=12\n')
                    if name=='payload':path=root/'history'
                path.write_bytes(b'a\tb\n' if name=='required-12.txt' else b'x')
                read = records.read
                def bad(target, *a, **kw):
                    if Path(target) == path: raise ValueError('oversized')
                    return read(target, *a, **kw)
                with mock.patch.object(records, 'read', bad), self.assertRaisesRegex(ValueError, '^lease input unreadable$'):leases._capture(self.state, '12')
    def test_limit_boundaries_at_consuming_sites(self):
        req = self.state / 'required-12.txt'
        for size, error in ((8, None), (9, '^lease input unreadable$')):
            req.write_bytes(b'a\t' + b'b' * (size - 3) + b'\n')
            with mock.patch.object(leases, 'LEASE_FILE_MAX', 8):
                if error:
                    with self.assertRaisesRegex(ValueError, error): leases._capture(self.state, '12')
                else: leases._capture(self.state, '12')
        req.unlink()
        for name, raw, limit in (('holder', b'khalidWorks 42', 'CLAIM_HOLDER_MAX'),('generation', GEN.encode(), 'CLAIM_GENERATION_MAX')):
            path = self.claim / name
            with mock.patch.object(leases, limit, len(raw)):
                path.write_bytes(raw); leases.acquire(self.state, '12', HOLDER)
                path.write_bytes(raw + b' ')
                with self.assertRaisesRegex(ValueError, '^wrong holder$'): leases.acquire(self.state, '12', HOLDER)
            (self.state / '.claim-lease-12.json').unlink(missing_ok=True)
            path.write_bytes(raw + (b'\n' if name == 'holder' else b''))
        identity = self.claim / 'identity.json';valid=json.dumps(dict(pid=42,boot='boot-x',created=100.5)).encode()
        identity.write_bytes(valid + b' ' * (4096-len(valid))); leases._holder(self.state, '12', HOLDER)
        identity.write_bytes(valid + b' ' * (4097-len(valid)))
        with self.assertRaisesRegex(ValueError, '^claim process identity is unavailable$'): leases._holder(self.state, '12', HOLDER)
        identity.write_text(json.dumps(dict(pid=42, boot='boot-x', created=100.5)))
        root=self.state/'task-incident-x';root.mkdir();marker=self.state/'ESCALATE-task-task-incident-x';marker.write_bytes(b'incident '+b' '*(4096-14)+b'pr=12');leases._capture(self.state,'12')
        marker.write_bytes(marker.read_bytes()+b' ')
        with self.assertRaisesRegex(ValueError,'^lease input unreadable$'): leases._capture(self.state,'12')
        marker.write_text('incident pr=12\n');payload=root/'history';payload.write_bytes(b'x'*8)
        with mock.patch.object(leases,'LEASE_FILE_MAX',8): leases._capture(self.state,'12')
        payload.write_bytes(b'x'*9)
        with mock.patch.object(leases,'LEASE_FILE_MAX',8),self.assertRaisesRegex(ValueError,'^lease recovery file too large$'):leases._capture(self.state,'12')
        lstat=Path.lstat
        def stale(path):
            info=lstat(path); return type('S',(),{'st_mode':info.st_mode,'st_size':8})() if path==payload else info
        with mock.patch.object(Path,'lstat',stale), mock.patch.object(leases,'LEASE_FILE_MAX',8), self.assertRaisesRegex(ValueError,'^lease input unreadable$'):
            leases._capture(self.state,'12')
        marker.unlink();payload.unlink();root.rmdir()
        row=leases.acquire(self.state,'12',HOLDER);lease=self.state/'.claim-lease-12.json';raw=lease.read_bytes()
        with mock.patch.object(leases,'CLAIM_LEASE_MAX',len(raw)):
            self.assertIsNotNone(leases._load_lease(self.state,'12'));lease.write_bytes(raw+b' ')
            with self.assertRaisesRegex(ValueError,'^lease corrupt$'): leases._load_lease(self.state,'12')
        lease.write_bytes(raw)
        with mock.patch.object(leases,'CLAIM_GENERATION_MAX',len(GEN)):
            self.assertEqual(leases.validate(self.state,'12',HOLDER,row['token'])['revision'],1)
            gen=self.claim/'generation';gen.write_bytes(GEN.encode()+b' ')
            with self.assertRaisesRegex(ValueError,'^wrong holder$'): leases.validate(self.state,'12',HOLDER,row['token'])
            gen.write_bytes(GEN.encode())
            with self.assertRaisesRegex(ValueError,'^lease already held$'): leases.acquire(self.state,'12',HOLDER)
            gen.write_bytes(GEN.encode()+b' ')
            with self.assertRaisesRegex(ValueError,'^wrong holder$'): leases.acquire(self.state,'12',HOLDER)
        journal=self.state/'.claim-install-12.json';body=b'{"version":1,"pr":"12","before":{}}'
        with mock.patch.object(leases,'MAX_SNAPSHOT_BYTES',len(body)):
            journal.write_bytes(body);leases.recover(self.state,'12',journal);journal.write_bytes(body+b' ')
            with self.assertRaisesRegex(ValueError,'claim recovery journal exceeds'): leases.recover(self.state,'12',journal)
        self.assertTrue(records.read(self.claim/'generation',128))
    def test_generation_limit_is_consumed_at_each_site(self):
        from unittest.mock import call
        from repair_lifecycle import records
        row=self.acquire();path=self.claim/'generation';raw=GEN.encode();path.write_bytes(raw+b' ')
        reads=records.read
        def traced(target,limit,*a,**kw):return reads(target,limit,*a,**kw)
        def without_holder(func):
            with mock.patch.object(leases,'_holder'):return func()
        identity=self.claim/'identity.json';identity.write_bytes(identity.read_bytes()+b' '*(4097-identity.stat().st_size))
        sites=((path,len(raw),'CLAIM_GENERATION_MAX',lambda:leases._holder(self.state,'12',HOLDER)),
               (identity,4096,None,lambda:leases._holder(self.state,'12',HOLDER)),
               (path,len(raw),'CLAIM_GENERATION_MAX',lambda:without_holder(lambda:leases._identity_match(self.state,'12',leases._load_lease(self.state,'12'),HOLDER,row['token']))),
               (path,len(raw),'CLAIM_GENERATION_MAX',lambda:without_holder(lambda:leases._locked(self.state,'12','acquire',HOLDER))))
        for target,limit,constant,invoke in sites:
            with self.subTest(path=target.name),mock.patch.object(leases,constant,len(raw)) if constant else mock.patch.object(leases,'CLAIM_GENERATION_MAX',leases.CLAIM_GENERATION_MAX),mock.patch.object(records,'read',side_effect=traced) as spy,mock.patch.object(records,'lease_identity',return_value={'identity':{'boot':'boot-x','created':100.5}}):
                with self.assertRaises(ValueError):invoke()
                self.assertIn(call(target,limit),spy.call_args_list)
    def test_capture_regular_file_limit_boundary(self):
        path=self.state/'capture-boundary'
        with mock.patch.object(leases,'MAX_SNAPSHOT_BYTES',8):
            path.write_bytes(b'12345678');self.assertEqual(len(leases.capture(path)['data']),12)
            path.write_bytes(b'123456789')
            with self.assertRaisesRegex(ValueError,'regular bounded repair record required'): leases.capture(path)
if __name__ == '__main__': unittest.main()
