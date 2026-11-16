#!/usr/bin/env python3
"""One connected synthetic task, real pilot validators, stubbed external effects.

Fixture builders are shared with the offline suite. Their signed syscall evidence
is rederived by the real isolation verifier; no isolation verdict is patched.
"""
import argparse
from contextlib import ExitStack, redirect_stdout
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time
import traceback
from types import SimpleNamespace
from unittest.mock import Mock, patch
TREE=Path(sys.argv[1]).resolve()
sys.path[:0]=[str(TREE),str(TREE/'sup')]
from sup.tests.support.prep_source import read_prep; from sup.checks.baloot_source import read_baloot
from sup.tests.test_agreement_producer import ProducerTests
from sup.tests.test_agreement_inputs import AgreementInputs
from sup.tests.test_plan_enforcement import PN
from sup.tests.test_polish3_b1_prep import function
import agreement_producer as ap
import agreement_inputs as ai
import agreement_sources as sources
import packet_agreement as pa
import plan_remedy
import plan_agreement
import queue_readiness
import task_custody
from plan_evidence import Provider


class ExpectedDefect(Exception):pass


def sha(raw):return hashlib.sha256(raw).hexdigest()


def require(condition,reason):
    if not condition:raise AssertionError(reason)


from sup.tests.e2e.parts.foundation import FoundationMethods
from sup.tests.e2e.parts.planning import PlanningMethods
from sup.tests.e2e.parts.agreement import AgreementMethods
from sup.tests.e2e.parts.admission import AdmissionMethods
from sup.tests.e2e.parts.execution import ExecutionMethods
from sup.tests.e2e.parts.review import ReviewMethods
from sup.tests.e2e.parts.completion import CompletionMethods


class Scenario(FoundationMethods, PlanningMethods, AgreementMethods, AdmissionMethods, ExecutionMethods, ReviewMethods, CompletionMethods):
    _scenario_api = sys.modules[__name__]
    def __init__(self):
        self.started=time.monotonic()
        self.root=Path(os.environ['PILOT_TEST_ROOT'])/'e2e'
        require(not self.root.is_relative_to(TREE),'fixture runtime must stay outside immutable source root')
        self.root.mkdir()
        self.state=self.root/'baloot-state';self.state.mkdir()
        self.worker=self.root/'host-b';self.worker.mkdir()
        self.work=self.root/'work';self.work.mkdir()
        self.repo=self.root/'repo';self.repo.mkdir()
        self.tasks=self.root/'tasks';self.tasks.mkdir()
        self.stack=ExitStack()
        from sup.tests.task_close_fixture import producer_source,install_model_guard
        self.source_fd=self.stack.enter_context(producer_source(TREE))
        self.rows=[]
        self.policy=json.loads((TREE/'sup/tests/e2e/expected-failures.json').read_text())
        self.env=dict(os.environ,BALOOT_STATE=str(self.state),PILOT_ROOT=str(TREE),PILOT_REPO=str(self.repo),
                      E2E_GITHUB_DB=str(self.root/'github.json'),E2E_GH_TRANSCRIPT=str(self.root/'gh.jsonl'),
                      BALOOT2_SHADOW='0',PILOT_PLAN=str(self.root/'missing-plan'),E2E_MODEL_TRANSCRIPT=str(self.root/'models.jsonl'),BALOOT_LOG=str(self.state/'pilot.log'))
        for k in ('GIT_DIR','GIT_WORK_TREE'):self.env.pop(k,None)
        self.bin=self.root/'bin';self.bin.mkdir()
        for name,source in (('gh','github.py'),('codex','model.py'),('claude','model.py')):
            shutil.copy2(TREE/'sup/tests/e2e'/source,self.bin/name)
        install_model_guard(self)
        # All service/SSH/Telegram effects must be scheduled through fixtures.
        for name in ('ssh','curl','systemctl','systemd-run','wget'):
            (self.bin/name).write_text('#!/bin/sh\necho "unexpected external fixture effect: $0 $*" >&2\nexit 97\n');(self.bin/name).chmod(0o755)
        self.env['PATH']=str(self.bin)+':'+os.environ['PATH']
        self.stack.enter_context(patch.dict(os.environ,self.env))
        self.artifacts=[]

    def command(self,args,*,cwd=None,env=None,check=True):
        from resource_lifetime import inherited_fds
        environment=dict(env or self.env)
        if not hasattr(self,'lease') or Path(str(args[0])).name in ('codex','claude'):
            environment.pop('TASK_PRODUCER_SOURCE_FD',None)
        result=subprocess.run(list(map(str,args)),cwd=cwd or self.repo,env=environment,
            pass_fds=inherited_fds(),capture_output=True,text=True,timeout=100)
        if check:require(result.returncode==0,f'rc={result.returncode} {str(args)[:180]}\n{result.stdout[-2000:]}\n{result.stderr[-2000:]}')
        return result

    def git(self,*args):return self.command(['git',*args]).stdout.strip()

    def db(self):return json.loads((self.root/'github.json').read_text())

    def save_db(self,data):(self.root/'github.json').write_text(json.dumps(data))

    def artifact(self,*paths):
        for path in paths:
            path=Path(path)
            require(path.is_file(),'missing handoff artifact '+str(path))
            require(path.is_relative_to(Path(os.environ['PILOT_TEST_ROOT'])),'artifact outside private run')
            retained=self.root/'handoffs'/self.current_name/(str(len(self.artifacts))+'-'+path.name)
            retained.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,retained)
            self.artifacts.append(dict(path=str(retained.relative_to(Path(os.environ['PILOT_TEST_ROOT']))),sha256=sha(retained.read_bytes())))

    def seam(self,name,action):
        self.artifacts=[];self.current_name=name;row=dict(name=name)
        try:
            action();row['status']='PASS'
        except ExpectedDefect as error:
            require(name in self.policy,'unlisted expected defect '+name)
            row.update(status='EXPECTED_FAIL',finding=self.policy[name],reason=str(error))
        except Exception as error:
            row.update(status='FAIL',reason=f'{type(error).__name__}: {error}')
            traceback.print_exc()
        row['artifacts']=self.artifacts
        self.rows.append(row)
        print(row['status']+' '+name+(' '+row.get('finding',''))+(' — '+row['reason'] if 'reason' in row else ''),flush=True)

    def shell(self,script,*,env=None,check=True):
        pre='''set -euo pipefail
D="$PILOT_ROOT"; S="$BALOOT_STATE"; W="$E2E_WORK"; R=Khalid9814/baloot-platform
LA_TC=S1; LA_ARCH="$E2E_ARCHIVE"; LA_NEW=""; fixpr=""; adopt=""; ISOLATION_FLOW=prep-implementation
log(){ echo "$*" >> "$S/events"; }
'''
        return self.command(['bash','-c',pre+script],env=dict(self.env,E2E_WORK=str(self.work),E2E_ARCHIVE=str(self.root/'archive'),**(env or {})),check=check)

    def engine(self,merged=False):
        from plan_completion import Completion
        pr=self.db()['pr']
        p=Provider(self.plan,self.state,self.repo,merged=[pr] if merged else [],open_prs=[] if merged else [pr])
        p.owner=self.inputs.owner
        p.agreements=self.producer.agreements
        return Completion(self.plan,[],p)

    def finish(self):
        result=dict(version=1,candidate=str(TREE),seconds=time.monotonic()-self.started,seams=self.rows)
        output=Path(os.environ['PILOT_TEST_ROOT'])/'e2e-report.json';output.write_text(json.dumps(result,indent=2)+'\n')
        self.stack.close()
        return 0 if all(row['status'] in ('PASS','EXPECTED_FAIL') for row in self.rows) else 1


def main():
    from landing import check_unit_launchers,check_runtime_entries
    check_unit_launchers(TREE/'units')
    check_runtime_entries(TREE)
    s=Scenario()
    seams=(('fixture-and-egress',s.foundation),('plan-slice-plan-next',s.plan_next),('plan-remedy',s.remedy),
       ('agreement-inputs',s.agreement_inputs),('debate-two-round-adopt',s.debate),('assent-finalization',s.assent),
       ('replay-verification',s.replay),('dry-run-receipt',s.receipt),('legacy-queue-scope',s.legacy_scope),
       ('queue-receipt',s.queue_receipt),('plan-admission-handoff',s.admit),('two-host-sync',s.sync),
       ('phase-a-admission',s.phase_a),('writer-round-verdict',s.writer),('writer-frozen-admission',s.frozen_body),
       ('local-gate',s.local_gate),('guarded-push-publication',s.push),('pr-creation-prep-evidence',s.pr_create),
       ('independent-review',s.review),('ci-judge-large-object-checks',s.ci),('transport-consumer-negatives',s.transport_consumers),('slot-required-objects',s.slot_objects),
       ('merge-record',s.merge_record),('merge-slot-publication',s.merge_slot),('postmerge-close-next-slice',s.postmerge),
       ('owner-question-tap-apply-release',s.owner))
    for name,action in seams:s.seam(name,action)
    return s.finish()


if __name__=='__main__':sys.exit(main())
