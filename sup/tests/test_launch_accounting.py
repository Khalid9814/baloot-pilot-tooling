from sup.tests.support.prep_source import read_prep
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
from launch_accounting import launch_failed

class LaunchAccountingTests(unittest.TestCase):
 def test_enforce_and_prove_use_receipts_without_session_banner(self):
  with tempfile.TemporaryDirectory() as t:
   d=Path(t);log=d/'run.log'
   for mode in ('enforce','prove'):
    log.write_text('old session id: stale\n');offset=log.stat().st_size
    with log.open('a') as f:f.write('ISOLATION mode='+mode+' run=run1 evidence='+str(d)+'\n')
    for complete,code,expected in [(True,7,False),(False,125,True),(True,125,False)]:
     (d/'receipt.json').write_text(json.dumps(dict(mode=mode,run_id='run1',launcher_complete=complete,exit_code=code)))
     self.assertEqual(launch_failed(log,offset,code),expected)
    self.assertTrue(launch_failed(log,offset,8)) # mismatched receipt
    (d/'receipt.json').unlink();self.assertTrue(launch_failed(log,offset,7))
 def test_shadow_and_off_preserve_session_banner_accounting(self):
  with tempfile.TemporaryDirectory() as t:
   d=Path(t);log=d/'log'
   for mode in ('shadow','off'):
    for banner,expected in [('',True),('session id: fresh\n',False)]:
     log.write_text('session id: stale\n');offset=log.stat().st_size
     with log.open('a') as f:
      if mode=='shadow':f.write('ISOLATION mode=shadow run=r evidence='+str(d)+'\nISOLATION SHADOW INCOMPLETE: missing strace\n')
      f.write(banner+'task failed\n')
     self.assertEqual(launch_failed(log,offset,7),expected)
 def test_missing_log_or_invalid_receipt_fail_closed(self):
  self.assertTrue(launch_failed('/missing-log',0,125))
  self.assertFalse(launch_failed('/missing-log',0,0))
 def test_prep_uses_shared_classifier_on_current_log_segment(self):
  text=read_prep((SUP.parent/'prep.sh'))
  self.assertIn('"$D/sup/launch_accounting.py" "$3.log" "$_cl0" "$_crc"',text)
  self.assertNotIn('_cnew=',text)
