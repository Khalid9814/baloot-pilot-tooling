"""Hosted worker launch regressions; no live tools, model or host operations."""
from contextlib import chdir
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
import code_generation as code


class WorkerToolsRoot(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name)
        self.live=self.root/'codex-tasks/devtools';self.live.mkdir(parents=True)
        self.external=self.root/'external/devtools';self.external.mkdir(parents=True)
        (self.live/'selected.py').write_text('print("LIVE")\n')
        (self.external/'selected.py').write_text('print("EXTERNAL")\n')
        script='''#!/bin/bash
set -eu
tools=${CODEX_TASKS_DEVTOOLS:-${PILOT_TEST_TOOLS_ROOT:-/home/khalid/work/codex-tasks}/devtools}
python3 "$tools/selected.py"
python3 -c 'import json,os;print(json.dumps({k:os.environ.get(k) for k in ("PILOT_TEST_TOOLS_ROOT","CODEX_TASKS_DEVTOOLS","BALOOT_STATE","BALOOT_LOCK_ROOT")}))'
'''
        self.contents={'baloot-autopilot3/capture.sh':script.encode(),
                       'codex-tasks/devtools/selected.py':b'print("PINNED")\n'}

    def launch(self,generation,*,devtools=None,tasks=None,extra_env=None,root_arg=None,cwd=None):
        env=dict(os.environ,BALOOT_STATE=str(self.root/'runtime/state'),BALOOT_LOCK_ROOT=str(self.root/'runtime'))
        env.pop('CODEX_TASKS_DEVTOOLS',None);env.pop('PILOT_TEST_TOOLS_ROOT',None)
        if devtools is not None:env['CODEX_TASKS_DEVTOOLS']=str(devtools)
        if tasks is not None:env['PILOT_TEST_TOOLS_ROOT']=str(tasks)
        env.update(extra_env or {})
        return subprocess.run([sys.executable,'-B',str(SUP/'code_generation.py'),str(self.root if root_arg is None else root_arg),'capture.sh'],
                              env=env,cwd=cwd,capture_output=True,text=True,timeout=30)

    def check_launch(self,result,generation):
        generation=generation.resolve(strict=True)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        lines=result.stdout.splitlines();self.assertEqual(lines[0],'PINNED')
        env=json.loads(lines[1])
        self.assertEqual(env['CODEX_TASKS_DEVTOOLS'],str(generation/'codex-tasks/devtools'))
        self.assertEqual(env['PILOT_TEST_TOOLS_ROOT'],str(generation/'codex-tasks'))
        self.assertEqual(env['BALOOT_STATE'],str(self.root/'runtime/state'))
        self.assertEqual(env['BALOOT_LOCK_ROOT'],str(self.root/'runtime'))

    def test_constructed_fallback_uses_selected_generation_without_inherited_overrides(self):
        generation=code.materialize(self.root,self.contents,'a'*40)
        self.check_launch(self.launch(generation),generation)

    def test_live_tool_changes_and_inherited_external_roots_cannot_change_selected_code(self):
        generation=code.materialize(self.root,self.contents,'a'*40)
        (self.live/'selected.py').write_text('print("LIVE CHANGED AFTER SELECTION")\n')
        for devtools,tasks in ((None,self.root/'codex-tasks'),(self.external,self.external.parent),
                              (self.live,self.external.parent)):
            with self.subTest(devtools=devtools,tasks=tasks):
                self.check_launch(self.launch(generation,devtools=devtools,tasks=tasks),generation)

    def test_selected_tools_are_inherited_by_a_real_child(self):
        contents=dict(self.contents)
        contents['baloot-autopilot3/child.sh']=contents['baloot-autopilot3/capture.sh']
        contents['baloot-autopilot3/capture.sh']=b'#!/bin/bash\nexec bash "$(dirname -- "${BASH_SOURCE[0]}")/child.sh"\n'
        generation=code.materialize(self.root,contents,'b'*40)
        self.check_launch(self.launch(generation,devtools=self.external,tasks=self.external.parent),generation)

    def test_pointer_switch_after_entry_selection_does_not_rebind_its_tools(self):
        other=dict(self.contents);other['codex-tasks/devtools/selected.py']=b'print("OTHER GENERATION")\n'
        next_generation=code.materialize(self.root,other,'1'*40)
        pointer=self.root/'codex-tasks/.ap3-current.json';next_pointer=self.root/'next-pointer.json'
        next_pointer.write_bytes(pointer.read_bytes())
        contents=dict(self.contents)
        contents['baloot-autopilot3/capture.sh']=(b'''#!/bin/bash
set -eu
python3 -c 'from pathlib import Path;import os;Path(os.environ["FIXTURE_POINTER"]).write_bytes(Path(os.environ["FIXTURE_NEXT_POINTER"]).read_bytes())'
'''+self.contents['baloot-autopilot3/capture.sh'])
        generation=code.materialize(self.root,contents,'2'*40)
        result=self.launch(generation,devtools=self.external,
                           extra_env=dict(FIXTURE_POINTER=str(pointer),FIXTURE_NEXT_POINTER=str(next_pointer)))
        self.check_launch(result,generation)
        self.assertEqual(code.pinned(self.root),next_generation)

    def test_relative_generation_root_stays_absolute_after_entry_changes_working_directory(self):
        contents=dict(self.contents)
        contents['baloot-autopilot3/capture.sh']=b'#!/bin/bash\nset -eu\ncd "$FIXTURE_CWD"\n'+self.contents['baloot-autopilot3/capture.sh']
        with chdir(self.root.parent):
            relative_generation=code.materialize(Path(self.root.name),contents,'3'*40)
            self.assertFalse(relative_generation.is_absolute())
            generation=relative_generation.resolve(strict=True)
        app=self.root/'application';app.mkdir()
        spoof=app/relative_generation/'codex-tasks/devtools';spoof.mkdir(parents=True)
        (spoof/'selected.py').write_text('print("WORKDIR SPOOF")\n')
        result=self.launch(generation,root_arg=self.root.name,cwd=self.root.parent,
                           devtools=self.external,tasks=self.external.parent,extra_env=dict(FIXTURE_CWD=str(app)))
        self.check_launch(result,generation)
        self.assertNotIn('WORKDIR SPOOF',result.stdout)

    def test_managed_internal_tools_directory_symlink_remains_in_selected_generation(self):
        contents=dict(self.contents)
        contents.pop('codex-tasks/devtools/selected.py')
        contents['codex-tasks/conductor/selected.py']=b'print("PINNED")\n'
        contents['codex-tasks/devtools']=b'conductor'
        generation=code.materialize(self.root,contents,'b'*40,types={'codex-tasks/devtools':'symlink'})
        self.check_launch(self.launch(generation,devtools=self.external),generation)

    def test_managed_relative_and_absolute_internal_helper_symlinks_remain_valid(self):
        for target in ('target.py','/home/khalid/work/codex-tasks/devtools/target.py'):
            with self.subTest(target=target):
                contents=dict(self.contents)
                contents['codex-tasks/devtools/selected.py']=target.encode()
                contents['codex-tasks/devtools/target.py']=b'print("PINNED")\n'
                generation=code.materialize(self.root,contents,'c'*40,types={'codex-tasks/devtools/selected.py':'symlink'})
                self.check_launch(self.launch(generation,devtools=self.external),generation)

    def test_missing_or_non_directory_selected_tools_never_fall_back_to_live(self):
        for kind in ('missing','file'):
            with self.subTest(kind=kind):
                contents={'baloot-autopilot3/capture.sh':self.contents['baloot-autopilot3/capture.sh']}
                if kind=='file':contents['codex-tasks/devtools']=b'not a tools directory'
                generation=code.materialize(self.root,contents,'d'*40)
                result=self.launch(generation,devtools=self.live,tasks=self.root/'codex-tasks')
                self.assertNotEqual(result.returncode,0)
                self.assertIn('lacks tools directory',result.stderr)
                self.assertNotIn('LIVE',result.stdout)

    def test_corrupt_selected_generation_refuses_before_any_entry_exec(self):
        generation=code.materialize(self.root,self.contents,'e'*40)
        path=generation/'codex-tasks/devtools/selected.py';path.chmod(0o644);path.write_text('print("CORRUPT")\n');path.chmod(0o444)
        result=self.launch(generation,devtools=self.live)
        self.assertNotEqual(result.returncode,0);self.assertNotIn('CORRUPT',result.stdout)
        self.assertNotIn('LIVE',result.stdout)

    def test_outside_or_unmanaged_helper_symlink_is_not_an_environment_override(self):
        for target in (str(self.external/'selected.py'),'missing.py'):
            with self.subTest(target=target),self.assertRaises(ValueError):
                code.materialize(self.root,dict(self.contents,**{'codex-tasks/devtools/selected.py':target.encode()}),
                                 'f'*40,types={'codex-tasks/devtools/selected.py':'symlink'})

if __name__=='__main__':unittest.main()
