"""Synthetic approved source, real installed-plan verifier and landed Task.

This is not the historical v53 roadmap or a real Owner decision. A fixed tiny
test plan and roadmap are approved through the real fixture Owner chain. Only
the fixture's copied plan_receipt source pin changes, BEFORE its generation is
sealed. Production source/constants/CLI/env and every verifier remain intact.
The probe worker, source_context.executable, real_env and Completion are never
replaced. Git objects and the external service are disposable test inputs.
"""
import hashlib
import importlib.util
import json
import shutil
import sys
from sup.tests import test_merge_bound_probe as original
from sup.tests.plan_receipt_fixture import Qualification

ROADMAP=b'{"fixture":"installed-merge-probe","items":[],"schema":1}\n'
APPROVAL_STAMP='2026-11-11T08:05:41Z'


class Fixture:
    def __init__(self):
        self.base=original.BoundProbe()
        self.base.prepare_stage=self.stage
        self.base.prepare_runtime=self.runtime
        try:self.base.setUp()
        except BaseException:
            self.base.doCleanups();raise

    def stage(self,stage,pilot):
        base=self.base
        for source in original.SUP.parent.iterdir():
            if source.is_file() and source.suffix in ('.py','.sh','.json'):
                shutil.copy2(source,pilot/source.name)
        self.plan=dict(version=53,base=base.git('rev-parse','origin/main').strip(),
            authority=dict(status='APPROVED hosted synthetic source'),enforcement_status='VERIFIED',
            ext_sources={base.task_code:'hosted synthetic retained queue packet'},
            execution_policy=dict(completion_records='v53',roadmap_adoption=True),
            roadmap_sha256=hashlib.sha256(ROADMAP).hexdigest(),
            slices=[dict(slice_id='INSTALLED-PROBE-SENTINEL',order=1,kind='CHECK',depends_on=[])])
        self.raw=json.dumps(self.plan,sort_keys=True,separators=(',',':')).encode()
        self.digest=hashlib.sha256(self.raw).hexdigest()
        pin=pilot/'sup/plan_receipt.py'
        source=pin.read_text()
        old="APPROVED='973df172a1b1af02967770aa996ea1fb47c73a23dd3ca1cbcf79501371e31c46'"
        if source.count(old)!=1:raise ValueError('synthetic fixture expects the unchanged production pin')
        pin.write_text(source.replace(old,"APPROVED='"+self.digest+"'"))

    def runtime(self):
        base=self.base;pilot=base.generation/'baloot-autopilot3'
        from plan_receipt import inventory
        # Author exactly the real chooser's complete qualification inventory,
        # including its legacy explicit test files. inventory(pilot,[]) omits
        # those required members and cannot authorize the installed reader.
        spec=importlib.util.spec_from_file_location('installed_probe_receipt_files',pilot/'sup/plan-next.py')
        chooser=importlib.util.module_from_spec(spec);before_path=sys.path[:]
        try:spec.loader.exec_module(chooser)
        finally:sys.path[:]=before_path
        self.required_files=[pilot/path.relative_to(chooser.PILOT) for path in chooser.RECEIPT_FILES]
        q=Qualification(base.root/'installed-synthetic-receipt',self.raw,
                        files=inventory(pilot,self.required_files),pilot=pilot)
        # The actual verifier asks whether these exact reviewed commits exist.
        # Make their local objects available; no network or source checkout.
        base.git('fetch','-q',str(q.repo))
        from plan_owner import CHAIN
        from owner_record import record
        seed=base.tasks/'installed-fixture-seed.json'
        seed.write_text(json.dumps(CHAIN.seed_plan((base.tasks/'owner-answers.chain.tsv').read_text())))
        approval=record(base.tasks/'claude-ledger.md',base.tasks/'owner-answers.chain.tsv',seed,
            'PLAN-APPROVAL v53','Approve the hosted SYNTHETIC plan sha256 '+self.digest+'?',
            'اعتمد الخطة',timestamp=APPROVAL_STAMP)
        rows=CHAIN.inventory((base.tasks/'claude-ledger.md').read_text(),CHAIN.seed_plan(
            (base.tasks/'owner-answers.chain.tsv').read_text()))
        head=CHAIN.verify((base.tasks/'owner-answers.chain.tsv').read_text(),rows)
        CHAIN.record_checkpoint(base.tasks/'owner-answers.chain.tsv.checkpoint.json',head,
                                'fixture:synthetic-installed-plan-supervisor-echo')
        q.document['plan_approval']=approval['reference']
        q.write(base.tasks/'plan-enforcement-receipt.md')
        (base.tasks/'master-plan.json').write_bytes(self.raw)
        (base.tasks/'roadmap-current.json').write_bytes(ROADMAP)
        base.pr['changed_files']=len(base.data['files'])
        for value in q.comments.values():base.data['comments'][value['html_url']]=value
        base.data['pr']=base.pr
        (base.root/'data.json').write_text(json.dumps(base.data))

    def invoke(self,mode='good'):return self.base.invoke(mode)

    def close(self):self.base.doCleanups()
