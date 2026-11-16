"""Actual overlay/Provider/cache consumers preserve explicit fresh GET reads."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from plan_evidence import Provider
from merge_probe import overlay
from merge_record import DryRun


class FreshProbeReads(unittest.TestCase):
    def test_actual_merged_inventory_bypasses_stale_memo_through_overlay(self):
        p=Provider.__new__(Provider);p.inputs={};p.memo={}
        p.memo['github:branches/main']=dict(name='main',commit=dict(sha='a'*40))
        calls=[]
        def page(target):
            calls.append(target)
            value=dict(name='main',commit=dict(sha='b'*40)) if target=='branches/main' else []
            return subprocess.CompletedProcess([],0,json.dumps(value).encode(),b''),value
        def forbidden(*args):
            raise AssertionError('merged inventory must use the actual Provider GET path')
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ,HOME=directory),patch.object(p,'api_page',page),overlay(DryRun(forbidden)):
                result=p.all_merged()
            self.assertEqual(result,[])
            self.assertEqual(p.memo['github:branches/main']['commit']['sha'],'b'*40)
            self.assertEqual(calls,['branches/main','pulls?state=closed&base=main&sort=updated&direction=desc&per_page=100&page=1'])
            self.assertEqual(json.loads(p.inputs['merged-inventory']),[])
            self.assertTrue((Path(directory)/'.cache/baloot-merged').is_dir())

    def test_fresh_overlay_selected_pr_remains_private_and_nonselected_read_is_fresh(self):
        p=Provider.__new__(Provider);p.inputs={};p.memo={}
        p.memo['github:branches/main']={'stale':True}
        calls=[]
        def page(target):
            calls.append(target)
            value=dict(name='main',commit=dict(sha='c'*40))
            return subprocess.CompletedProcess([],0,json.dumps(value).encode(),b''),value
        dry=DryRun(lambda path:None);dry.prs['pulls/7']={'private':True}
        with patch.object(p,'api_page',page),overlay(dry):
            self.assertEqual(p.api('pulls/7',fresh=True),{'private':True})
            self.assertEqual(p.api('branches/main',fresh=True)['commit']['sha'],'c'*40)
        self.assertEqual(calls,['branches/main'])
