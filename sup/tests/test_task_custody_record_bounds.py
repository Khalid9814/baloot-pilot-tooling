"""Persisted Task custody records are bounded before they affect transitions."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'sup'))
import task_custody as custody


class CustodyBounds(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state=Path(self.temp.name)
        (self.state/'task-leases').mkdir()
        (self.state/'initial-publications').mkdir()
        (self.state/'priority-queue').mkdir()

    def write(self,path,value):
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(value))
        return path

    def padded(self,path,value,limit,oversize=False):
        raw=json.dumps(value).encode()
        path.write_bytes(raw+b' '*(limit-len(raw)+int(oversize)))

    def lease(self,sid='B15-550'):
        return custody.reserve(self.state,'TASK_CODE: '+sid+'\n','khalidWorks',123,
                               identity=dict(pid=123,boot='boot',created=1,observed=1))

    def test_oversized_lease_refuses_in_reserve_and_update(self):
        row=self.lease()
        path=self.state/'task-leases/B15-550.json'
        self.padded(path,row,custody.RECORD_LIMIT,True)
        with self.assertRaisesRegex(ValueError,'regular bounded repair record required: B15-550.json'):
            custody.reserve(self.state,'TASK_CODE: B15-550\n','khalidWorks',123,identity={})
        with self.assertRaisesRegex(ValueError,'regular bounded repair record required: B15-550.json'):
            custody.update(self.state,'B15-550',row['generation'])

    def test_oversized_lease_refuses_in_both_reconcile_snapshots(self):
        row=self.lease()
        path=self.state/'task-leases/B15-550.json'
        self.padded(path,row,custody.RECORD_LIMIT,True)
        with self.assertRaises(ValueError):
            custody.reconcile(self.state,'B15-550',lambda unused:False)

    def test_oversized_records_keep_protects_conservative(self):
        path=self.state/'task-leases/held.json'
        self.padded(path,dict(phase='reserved',run='42'),custody.RECORD_LIMIT,True)
        self.assertTrue(custody.protects(self.state,42))
        path.unlink()
        path=self.state/'initial-publications/held.json'
        self.padded(path,dict(status='pending',values={'W':'42'}),custody.RECORD_LIMIT,True)
        self.assertTrue(custody.protects(self.state,42))

    def test_deeply_nested_lease_keeps_reap_run(self):
        pilot=self.state/'pilot'
        state=pilot/'baloot-state'
        (state/'task-leases').mkdir(parents=True)
        (state/'task-leases/deep.json').write_text('['*100000)
        runs=pilot/'baloot-runs';run=runs/'old-run';(run/'repo').mkdir(parents=True)
        old=time.time()-3*86400
        os.utime(run,(old,old))
        import importlib.util
        reap_path=ROOT/'sup/reap.py'
        spec=importlib.util.spec_from_file_location('custody_bounds_reap',reap_path)
        reap=importlib.util.module_from_spec(spec);sys.modules[spec.name]=reap;spec.loader.exec_module(reap)
        with patch.object(reap,'used_paths',return_value=[]),patch.object(reap,'procs',return_value=[]):
            reap.A=str(pilot)
            self.assertEqual(reap.disk(True,runs=str(runs),repo=str(pilot/'missing'))[0],[])

    def job(self,sid):
        values={key:'' for key in custody.INITIAL_FIELDS}
        values.update(W='42',SLOT='1',PLAN_NEXT=sid)
        return dict(task_code=sid,status='pending',attempt=0,values=values)

    def test_oversized_lease_alert_does_not_stop_job_scan(self):
        oversized=self.state/'task-leases/BAD.json'
        self.padded(oversized,dict(task_code='BAD'),custody.RECORD_LIMIT,True)
        job_path=self.write(self.state/'initial-publications/BAD.json',self.job('BAD'))
        original=job_path.read_bytes()
        lease_path=self.state/'task-leases/GOOD.json'
        self.write(lease_path,dict(task_code='GOOD'))
        good=self.write(self.state/'initial-publications/GOOD.json',self.job('GOOD'))
        jobs=list(custody.initial_jobs(self.state,'1'))
        self.assertEqual([path.stem for path,_ in jobs],['GOOD'])
        alert=json.loads((self.state/'ESCALATE-initial-BAD.json').read_text())
        self.assertIn('invalid initial publication record: invalid task lease:',alert['reason'])
        self.assertEqual(job_path.read_bytes(),original)
        self.assertFalse((self.state/'terminal-held').exists())

    def test_oversized_initial_records_refuse_at_every_caller(self):
        path=self.state/'initial-publications/B15-550.json'
        self.padded(path,self.job('B15-550'),custody.RECORD_LIMIT,True)
        self.assertEqual(list(custody.initial_jobs(self.state,'1')),[])
        self.assertTrue(custody.protects(self.state,9))

    def test_utf16_custody_record_is_rejected_as_invalid_utf8(self):
        path=self.state/'task-leases/utf16.json'
        path.write_bytes(json.dumps(dict(phase='reserved')).encode('utf-16'))
        with self.assertRaises(UnicodeDecodeError) as caught:
            custody.record(path)
        self.assertEqual(str(caught.exception),"'utf-8' codec can't decode byte 0xff in position 0: invalid start byte")

    def test_sparse_legacy_custody_objects_remain_readable(self):
        path=self.write(self.state/'task-leases/sparse.json',dict(task_code='C',pr=None))
        self.assertEqual(custody.record(path)[1],dict(task_code='C',pr=None))
        path=self.write(self.state/'initial-publications/sparse.json',dict(generation='changed'))
        self.assertEqual(custody.record(path)[1],dict(generation='changed'))

    def test_oversized_recovery_packet_is_refused_without_replacement(self):
        row=self.lease()
        dest=self.state/'priority-queue/00-recovered-B15-550.md'
        dest.write_bytes(b'x'*(custody.RECORD_LIMIT+1))
        with patch.object(custody,'dead',return_value=True), patch.object(custody,'terminal_pr',return_value=None):
            with self.assertRaises(ValueError):
                custody.reconcile(self.state,'B15-550',lambda unused:False)
        self.assertEqual(dest.stat().st_size,custody.RECORD_LIMIT+1)

    def test_exact_cap_record_is_accepted_and_deep_nesting_is_invalid(self):
        path=self.state/'task-leases/exact.json'
        self.padded(path,dict(ok=True),custody.RECORD_LIMIT)
        self.assertEqual(custody.record(path)[1],dict(ok=True))
        path.write_bytes(b'['*100000)
        with self.assertRaisesRegex(ValueError,'invalid task custody record'):
            custody.record(path)

    def test_symlinked_lease_and_job_are_refused(self):
        target=self.write(self.state/'target.json',dict(phase='reserved'))
        lease=self.state/'task-leases/link.json'
        lease.symlink_to(target)
        with self.assertRaisesRegex(ValueError,'regular bounded repair record required: link.json'):
            custody.record(lease)
        job=self.state/'initial-publications/link.json'
        job.symlink_to(target)
        self.assertEqual(list(custody.initial_jobs(self.state,'1')),[])

    def test_required_missing_record_keeps_file_not_found(self):
        with self.assertRaises(FileNotFoundError):
            custody.record(self.state/'task-leases/missing.json')


if __name__=='__main__':
    unittest.main()
