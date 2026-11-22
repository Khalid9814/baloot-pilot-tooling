#!/usr/bin/env python3
"""Run all eight real launchers under reviewed systemd properties, privately.

Invoke as the user: python3 -B sup/tests/systemd_landing_smoke.py --evidence DIR
No installed units, pilot entry bodies, credentials, network or production refs
are used. Receipts are synthetic fixture receipts, not qualification evidence.
The entry bodies probe runtime writes/code fencing and exit. Restart is disabled
so a finite probe can complete; all sandbox/resource/environment properties from
the reviewed base units are passed unchanged except private path translation.
"""
import argparse
import json
import os
import re
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode=True
SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
sys.path.insert(0,str(SUP/'tests'))
from test_landing import Landing, receipt
import landing as land


def translator(paths):
    # One substitution pass: replacements may themselves contain an original
    # prefix (evidence normally lives beneath the production codex-tasks).
    pattern=re.compile('|'.join(re.escape(p) for p in sorted(paths,key=len,reverse=True)))
    return lambda value:pattern.sub(lambda match:str(paths[match.group()]),value)


def properties(unit,translate):
    result=[]
    for key,value in land.service_properties(unit.read_text()):
        if key.startswith('Exec') or key in ('Restart','RestartSec'):continue
        result.append(key+'='+translate(value))
    return result


def launcher_command(unit,translate,fixture,live):
    command=next(v for k,v in land.service_properties(unit.read_text()) if k=='ExecStart')
    launch=shlex.split(translate(command))
    return (launch[:3]+['--deployment',str(fixture.deployment),
                       '--tooling',str(fixture.tree/'.git'),'--live',str(live)]
            +[v.replace('%i','1') for v in launch[3:]])


def prepare_fixture(fixture):
    pilot=fixture.stage/'baloot-autopilot3';runtime=fixture.deployment/'runtime'
    (pilot/'autoreview').mkdir()
    for name in land.RUNTIME_DIRS:(pilot/name).mkdir()
    for name in land.RUNTIME_FILES:
        target=pilot/name;target.parent.mkdir(parents=True,exist_ok=True);target.touch()
    for name in ('landing.py','run-landed.py','code_generation.py','pr_lifecycle.py'):shutil.copy2(SUP/name,pilot/'sup'/name)
    shutil.copytree(SUP/'landing_parts',pilot/'sup/landing_parts',dirs_exist_ok=True)
    # Script bodies are inert probes; every launcher and mount path is real.
    probe='''import os
from pathlib import Path
p=Path(__LIVE__)
if os.environ.get('AP3_OWNER_SANDBOX')=='1':
 assert 'NoNewPrivs:\\t1' in Path('/proc/self/status').read_text()
 guards=json.loads(os.environ.get('AP3_SMOKE_GUARDS','{}'))
 outside=p.parent/'owner-marker'
 if str(outside).startswith(('/tmp/','/var/tmp/')):
  assert not outside.exists(),str(outside)
 else:guards.setdefault('readonly',[]).append(str(outside))
 custody=Path(os.environ['AP3_DEPLOYMENT'])/'owner-marker'
 if custody.exists():guards.setdefault('readonly',[]).append(str(custody))
 for name in guards.get('readonly',[]):
  target=Path(name)
  assert target.read_text()=='host marker',name
  try:target.write_text('unsafe')
  except OSError:pass
  else:raise RuntimeError('host path writable: '+name)
  try:target.unlink()
  except OSError:pass
  else:raise RuntimeError('host path removable: '+name)
 for name in guards.get('hidden',[]):assert not Path(name).exists(),name
 for directory in ('/tmp','/var/tmp'):
  target=Path(directory)/'owner-private-probe';target.write_text('private');target.unlink()
for name in __RUNTIME__:
 with (p/name).open('a') as f:f.write('probe\\n')
for name in __REVIEW__:
 target=p/name;target.parent.mkdir(parents=True,exist_ok=True)
 target.write_text('runtime');target.rename(target.with_name(target.name+'.renamed'))
tools=Path(os.environ['PILOT_TEST_TOOLS_ROOT'])
(tools/'localci/.locks/probe.lock').write_text('runtime')
with (tools/'sknana-tools/.cmdlink.sh.safe-edit.lock').open('a') as f:f.write('probe')
for name in ('localci-reports/probe','autoreview/merge-decision-shadow.log','packet-records/probe.json'):
 target=tools/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_text('runtime')
for path in (p/'prep.sh',tools/'devtools/helper.py',p/'autoreview/MODE',p/'autoreview/cloud/system.md',p/'autoreview/cloud/pool',p/'rules/standing-lessons.md'):
 try:path.write_text('UNVERIFIED')
 except OSError:pass
 else:raise RuntimeError('source writable: '+str(path))
 try:path.unlink()
 except OSError:pass
 else:raise RuntimeError('source removable: '+str(path))
print('PASS launcher runtime writes and readonly source')
'''.replace('import os','import os,json',1).replace('__RUNTIME__',repr(land.RUNTIME_FILES)).replace('__REVIEW__',repr(RUNTIME_PROBES)).replace('__LIVE__',repr(str(fixture.root/'live')))
    for name in ('autoreview/cloud/system.md','autoreview/cloud/pool','autoreview/MODE','rules/standing-lessons.md'):
        target=pilot/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_text('qualified config\n')
    (pilot/'sup/smoke_probe.py').write_text(probe)
    for entry in land.ENTRIES:
        target=pilot/entry;target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text(probe if entry.endswith('.py') else '#!/bin/bash\nexec /usr/bin/python3 -B '+shlex.quote(str(fixture.root/'live/sup/smoke_probe.py'))+'\n')
        if entry=='sup/owner_telegram.py':
            target.write_text("import os\nassert os.environ.get('AP3_OWNER_SANDBOX')=='1', 'owner filesystem sandbox missing'\n"+probe)
    # Exercise the same retained custody used by a first real bootstrap,
    # including systemd's narrow ReadWritePaths grants for these members.
    tools=fixture.root/'tools';tools.mkdir()
    for directory in land.COMPANION_DIRS:(tools/directory).mkdir()
    for name,kind in land.COMPANION_RUNTIME.items():
        source=tools/name
        source.parent.mkdir(parents=True,exist_ok=True)
        if kind=='directory':source.mkdir();(source/'probe.lock').touch()
        else:source.touch()
    for name in land.COMPANION_OUTPUT_DIRS:(fixture.stage/'codex-tasks'/name).mkdir(exist_ok=True)
    # Bootstrap exactly as production: exchange the original pilot and all
    # aliases, retaining writable review state and original companion locks.
    live=fixture.root/'live';shutil.copytree(pilot,live)
    (live/'autoreview/done').mkdir();(live/'autoreview/done/retained').write_text('retained job')
    identity=land.activate(fixture.stage,receipt(fixture.stage),fixture.deployment,fixture.tree,
                          fixture.base,fixture.base,sync_queue=fixture.sync,bootstrap_live=live,
                          companion_aliases={n:str(tools/n) for n in (*land.ALIAS_DIRS,)})
    (fixture.root/'owner-marker').write_text('host marker')
    (fixture.deployment/'owner-marker').write_text('host marker')
    return identity,live,tools

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence',type=Path,required=True)
    args=parser.parse_args();args.evidence.mkdir(parents=True,exist_ok=True)
    # PrivateTmp must not hide the fixture from the hardened owner unit.
    previous_tempdir=tempfile.tempdir
    tempfile.tempdir=str(args.evidence.resolve())
    try:fixture=Landing();fixture.setUp()
    finally:tempfile.tempdir=previous_tempdir
    rows=[]
    try:
        identity,live,tools=prepare_fixture(fixture)
        land.check_unit_launchers(SUP.parent/'units')
        translate=translator({'/home/khalid/work/baloot-autopilot3':live,
                              '/home/khalid/work/ap3-landed':fixture.deployment,
                              '/home/khalid/work/codex-tasks':tools})
        for unit in land.FENCED_UNITS:
            definition=SUP.parent/'units'/(unit+'.service')
            launch=launcher_command(definition,translate,fixture,live)
            entry=shlex.split(next(v for k,v in land.service_properties(definition.read_text()) if k=='ExecStart'))[3]
            argv=['systemd-run','--user','--wait','--pipe','--collect',
                  '--unit=ap3-bootstrap-smoke-'+unit.replace('@','')+'-'+str(os.getpid()),
                  '--property=Restart=no']
            props=properties(definition,translate)
            argv+=['--property='+p for p in props]
            # Preserve the real ExecStart executable, flags, entry AND entry
            # arguments (poll / prep instance); only add fixture root options.
            argv+=launch
            env=dict(os.environ)
            for key in ('GIT_DIR','GIT_WORK_TREE','PYTHONPATH','PYTHONHOME'):env.pop(key,None)
            result=subprocess.run(argv,capture_output=True,text=True,env=env,timeout=90)
            log=result.stdout+result.stderr
            journal=subprocess.run(['journalctl','--user','--unit='+argv[5].split('=',1)[1]+'.service',
                                    '--no-pager','-o','cat'],capture_output=True,text=True,env=env,timeout=15)
            log+='\nJOURNAL:\n'+journal.stdout+journal.stderr
            (args.evidence/(unit+'.log')).write_text(log)
            rows.append(dict(unit=unit,entry=entry,properties=props,command=argv,rc=result.returncode,
                             status='PASS' if result.returncode==0 and 'PASS launcher' in log else 'FAIL'))
            print(unit,rows[-1]['status'],result.returncode,flush=True)
        (args.evidence/'report.json').write_text(json.dumps(dict(generation=identity,layout='production bootstrap exchange',runtime_probes=RUNTIME_PROBES,rows=rows),indent=2)+'\n')
        return 0 if all(r['status']=='PASS' for r in rows) else 1
    finally:fixture.cleanup()


RUNTIME_PROBES=('baloot-state/probe','baloot-runs/probe','autoreview/probe','autoreview/autoreview.log',
                'autoreview/.scan.lock','autoreview/run-1-head.lock',
                *(f'autoreview/{n}/probe' for n in ('done','logs','fullcheck','attempts','failed')),
                *(f'autoreview/cloud/{n}/probe' for n in ('busy','deferred','uncertain','results','deployments')),
                'autoreview/cloud/passpending-1-head','autoreview/cloud/dispatch.log',
                'autoreview/cloud/dispatch-outcomes.jsonl','autoreview/cloud/.policy.probe/source.md')

if __name__=='__main__':sys.exit(main())
