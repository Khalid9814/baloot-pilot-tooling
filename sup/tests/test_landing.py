"""Generation landing invariants; all repositories and deployment paths private."""
import copy
import json
import os
import re
import shlex
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
sys.path.insert(0,str(SUP/'tests'))
from support.prep_source import read_prep
import landing as land


def report(root=None):
    return dict(version=1,candidate=str(root/'baloot-autopilot3') if root else 'fixture',seconds=1,seams=[dict(name=name,status='PASS',artifacts=[dict(path='fixture',sha256='a'*64)]) for name in sorted(land.E2E_SEAMS)])


def receipt(root):
    policy=root/'baloot-autopilot3/sup/tests/e2e/expected-failures.json'
    if not policy.exists():
        policy.parent.mkdir(parents=True,exist_ok=True);policy.write_text('{}\n')
    manifest=land.inventory(root)
    return dict(schema=1,manifest=manifest,manifest_sha256=land.digest(land.encoded(manifest)),
                checks=[dict(name=name,rc=0,log_sha256='b'*64,**({'report_sha256':land.digest(land.encoded(report()))} if name=='e2e' else {})) for name in ('selftest','e2e')],e2e=report())


from sup.tests.support.landing.services import ServicesMethods
from sup.tests.support.landing.archives import ArchivesMethods
from sup.tests.support.landing.reports import ReportsMethods
from sup.tests.support.landing.runtime import RuntimeMethods
from sup.tests.support.landing.activation import ActivationMethods


class Landing(ServicesMethods, ArchivesMethods, ReportsMethods, RuntimeMethods, ActivationMethods, unittest.TestCase):
    _test_api = sys.modules[__name__]
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.addCleanup(self.cleanup)
        self.tree=self.root/'tree';self.tree.mkdir()
        self.deployment=self.root/'deployed'
        self.git('init','-q');self.git('config','user.name','fixture');self.git('config','user.email','fixture@local')
        (self.tree/'source.py').write_text('original\n');self.commit()
        self.base=self.git('rev-parse','HEAD');self.git('update-ref','refs/heads/tooling',self.base)
        self.stage=self.root/'stage';(self.stage/'baloot-autopilot3/sup/landing_parts').mkdir(parents=True)
        shutil.copy2(SUP/'landing_parts/assembly.py',self.stage/'baloot-autopilot3/sup/landing_parts/assembly.py')
        shutil.copytree(SUP.parent/'units',self.stage/'baloot-autopilot3/units')
        (self.stage/'baloot-autopilot3/prep.sh').write_text('old complete generation\n')
        (self.stage/'codex-tasks/devtools').mkdir(parents=True)
        (self.stage/'codex-tasks/devtools/helper.py').write_text('old helper\n')
        for name,kind in land.COMPANION_RUNTIME.items():
            path=self.stage/'codex-tasks'/name;path.parent.mkdir(parents=True,exist_ok=True)
            if kind=='directory':path.mkdir()
            else:path.touch()
        for name in land.COMPANION_OUTPUT_DIRS:(self.stage/'codex-tasks'/name).mkdir(exist_ok=True)
        for name in ('code_generation.py','pr_lifecycle.py'):
            shutil.copy2(SUP/name,self.stage/'baloot-autopilot3/sup'/name)
        self.sync=self.root/'commands'

    def cleanup(self):
        for p in self.root.rglob('*'):
            if not p.is_symlink() and p.is_dir():p.chmod(0o755)
        self.tmp.cleanup()

    def git(self,*args):
        env=dict(os.environ)
        for key in ('GIT_DIR','GIT_WORK_TREE'):env.pop(key,None)
        return subprocess.check_output(['git','-C',str(self.tree),*args],env=env,text=True).strip()

    def commit(self):
        self.git('add','.');self.git('-c','commit.gpgsign=false','commit','-qm','fixture')

    def install(self):
        identity=land.activate(self.stage,receipt(self.stage),self.deployment,self.tree,self.base,self.base,sync_queue=self.sync)
        live=self.root/'live';live.symlink_to(self.deployment/'current/baloot-autopilot3')
        return identity,live

    def bootstrap_fixture(self):
        live=self.root/'legacy';shutil.copytree(self.tree,live,ignore=shutil.ignore_patterns('.git'))
        tools=self.root/'tools'
        for name in land.COMPANION_DIRS:(tools/name).mkdir(parents=True)
        services=self.root/'services';shutil.copytree(SUP.parent/'units',services)
        cron=self.root/'cron';cron.mkdir();user=cron/'user';user.write_text('')
        return live,tools,services,cron,user

    def bootstrap_check(self,fixture):
        live,tools,services,cron,user=fixture
        return land.verify_bootstrap(self.tree,live,self.base,self.deployment,services,tools,cron,user)


if __name__=='__main__':unittest.main()
