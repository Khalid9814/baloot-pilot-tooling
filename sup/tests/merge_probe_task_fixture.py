"""Private host custody fixture; synthetic qualification, real source/Owner checks."""
import json
import os
from pathlib import Path
import shutil
import sys
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
from health_parts import merge_probe_context as observer,merge_probe_task as tasks
from sup.tests import test_enforce_fix5 as captured,test_landing as landed
import landing


class HostFixture:
    fixture_path=captured.CapturedCompletion.fixture_path
    task_code=captured.CapturedCompletion.task_code
    git=captured.CapturedCompletion.git
    publish=captured.CapturedCompletion.publish
    publish_comment=captured.CapturedCompletion.publish_comment
    reference=captured.CapturedCompletion.reference
    refresh_authored_sources=captured.CapturedCompletion.refresh_authored_sources

    def setUp(self):
        captured.CapturedCompletion.setUp(self)
        self.deployment=self.root/'deployment';stage=self.deployment/'generations/stage'
        package=Path('baloot-autopilot3/sup/health_parts');(stage/package).mkdir(parents=True)
        for module in (observer,tasks):shutil.copy2(module.__file__,stage/package/Path(module.__file__).name)
        receipt=landed.receipt(stage)
        identity=landing.digest(landing.encoded(dict(commit=self.head,manifest=receipt['manifest_sha256'])))
        self.generation=stage.with_name(identity);stage.rename(self.generation)
        receipt.update(commit=self.head,generation=identity)
        receipts=self.deployment/'receipts';receipts.mkdir()
        (receipts/(identity+'.json')).write_text(json.dumps(receipt))
        (self.deployment/'current').symlink_to(self.generation)
        runtime=self.deployment/'runtime';runtime.mkdir()
        shutil.copytree(self.state,runtime/'baloot-state');self.state=runtime/'baloot-state'
        self.tasks_root=runtime/'codex-tasks'
        shutil.copytree(self.env['PILOT_EVIDENCE_TASKS'],self.tasks_root)
        self.base=self.git('rev-parse','origin/main').strip()
        # The production entry is physically landed; these two __file__ seams
        # stand for that fixture location, not an approved boolean/context.
        self.enterContext(patch.object(observer,'__file__',str(self.generation/package/'merge_probe_context.py')))
        self.enterContext(patch.object(tasks,'__file__',str(self.generation/package/'merge_probe_task.py')))
        self.enterContext(patch.dict(os.environ,AP3_DEPLOYMENT=str(self.deployment),
            TRUSTED_PR_BASE=self.base,CANDIDATE_SHA=self.head,PILOT_SIZE_GIT_ROOT=str(self.repo),
            MERGE_PROBE_PR='7',MERGE_PROBE_REPO=str(self.repo)))
        self.api=self.enterContext(patch('merge_record.api',side_effect=self.read_api))

    def read_api(self,path):
        if path=='pulls/7':return self.pr
        if path=='branches/main':return {'commit':{'sha':self.base}}
        raise AssertionError('unexpected external endpoint '+path)
