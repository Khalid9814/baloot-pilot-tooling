#!/usr/bin/env python3
"""Local-only real cmdlink code/STATE exchange/result smoke in production bootstrap layout.

No SSH, worker mutation, installed unit changes, secrets or pilot bodies. The
fixture uses real bootstrap exchange, aliases, launcher binds, tar packer,
installer/materializer and result writer. Run before activation.
"""
import argparse
import hashlib
import io
import tarfile
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile

SUP=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(SUP),str(SUP/'tests')]
import landing as land
from test_landing import receipt


def smoke(source,tools,evidence):
    evidence=Path(evidence);evidence.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='sync-bootstrap-') as temporary:
        base=Path(temporary);host=base/'host';host.mkdir();stage=base/'stage'
        pilot=host/'baloot-autopilot3';tasks=host/'codex-tasks';tasks.mkdir()
        # Source may be a worktree or the already assembled qualification tree.
        if (Path(source).parent/'generation.json').is_file():
            shutil.copytree(Path(source).parent,stage)
        else:land.copy_candidate(Path(source),Path(tools),stage)
        git=host/'repo';git.mkdir()
        def command(argv,**kw):
            r=subprocess.run(list(map(str,argv)),capture_output=True,**kw)
            if r.returncode:raise ValueError('sync smoke command failed: '+repr([str(v)[:180] for v in argv[:4]])+': '+r.stderr.decode(errors='replace')[-3000:])
            return r.stdout
        command(['git','init','-q',git]);(git/'fixture').write_text('local-only')
        command(['git','-C',git,'add','.']);command(['git','-C',git,'-c','user.name=Smoke','-c','user.email=smoke@invalid','commit','-qm','fixture'])
        head=command(['git','-C',git,'rev-parse','HEAD']).decode().strip()
        command(['git','clone','-q','--bare',git,host/'ap3-tooling.git'])
        command(['git','--git-dir='+str(host/'ap3-tooling.git'),'update-ref','refs/heads/tooling',head])
        # activate updates the fixture tree's tooling ref too.
        command(['git','-C',git,'update-ref','refs/heads/tooling',head])
        land.seal_candidate_identity(stage,head)
        shutil.copytree(stage/'baloot-autopilot3',pilot)
        for name in (*land.ALIAS_DIRS,):shutil.copytree(stage/'codex-tasks'/name,tasks/name)
        shutil.copy2(stage/'codex-tasks/heavy.sh',tasks/'heavy.sh')
        # A held PR has divergent complete evidence pairs and no active claim.
        # Quarantine must preserve both and permit unrelated state in BOTH ways.
        central=pilot/'baloot-state';central.mkdir(exist_ok=True)
        (central/'evidence-1726.md').write_text('central held evidence')
        def sealed_held_pair(state,host):
            run='prep6.held'+host
            evidence=state/'evidence-1726.md'
            (state/'evidence-1726.md.identity.json').write_text(json.dumps(dict(
                version=1,pr=1726,head='a'*40,run=run,sha256=hashlib.sha256(evidence.read_bytes()).hexdigest())))
            producer=state.parent/'baloot-runs'/run;producer.mkdir(parents=True)
            (producer/'gate-run.json').write_text(json.dumps(dict(complete=True,head='a'*40)))
        sealed_held_pair(central,'central')
        (central/'ESCALATE-1726.owner-hold').write_text('owner hold; do not resume')
        (central/'guidance-1727.md').write_text('unrelated central authority')
        deployment=host/'ap3-landed'
        identity=land.activate(stage,receipt(stage),deployment,git,head,head,sync_queue=host/'commands',bootstrap_live=pilot,
                    companion_aliases={n:str(tasks/n) for n in (*land.ALIAS_DIRS,'heavy.sh')})
        # Receipt aliases are host-visible fixture paths; alias checks after the
        # namespace translation are intentionally disabled by source_payload.
        canonical=Path('/home/khalid/work');inside=canonical/'baloot-autopilot3'
        vendor=(stage/'codex-tasks/sknana-tools/cmdlink.sh').read_text()
        packer=vendor.split("AP3_SYNC_PY=$(cat <<'PY'\n",1)[1].split('\nPY\n)',1)[0]
        # Absolute bootstrap aliases are recreated inside the disposable root.
        pilot.unlink();pilot.symlink_to(canonical/'ap3-landed/current/baloot-autopilot3')
        for n in (*land.ALIAS_DIRS,'heavy.sh'):
            (tasks/n).unlink();(tasks/n).symlink_to(canonical/'ap3-landed/current/codex-tasks'/n)
        row=json.loads((deployment/'receipts'/(identity+'.json')).read_text())
        row['companion_aliases']={n:str(canonical/'codex-tasks'/n) for n in (*land.ALIAS_DIRS,'heavy.sh')}
        land.save(deployment/'receipts'/(identity+'.json'),row)
        ns=['bwrap','--die-with-parent','--bind','/','/','--dev','/dev','--proc','/proc','--tmpfs',str(canonical),'--bind',str(host),str(canonical),'--chdir','/','--']
        env=dict(os.environ)
        for k in ('GIT_DIR','GIT_WORK_TREE','AP3_DEPLOYMENT','AP3_LANDED_GENERATION','BALOOT_STATE','PYTHONPATH','PYTHONHOME'):env.pop(k,None)
        # Run the REAL shell producers. Only SSH transport is replaced: each
        # request starts outside the central namespace, just like production.
        archive_path=base/'code.tar'
        ssh=base/'ssh-fixture.sh'
        ssh.write_text('#!/bin/bash\nset -o pipefail\ncmd=${!#}\n'
            +'cmd=${cmd//"$SMOKE_WORKER"/"/home/khalid/work"}\n'
            +'if [[ "$cmd" == *" pack /home/khalid/work"* ]]; then\n  '
            +shlex.join([*ns,'bash','-c'])+' "$cmd" | tee "$SMOKE_ARCHIVE"\n'
            +'else\n  exec '+shlex.join([*ns,'bash','-c'])+' "$cmd"\nfi\n')
        worker=base/'worker';(worker/'codex-tasks').mkdir(parents=True)
        (worker/'baloot-autopilot3/baloot-state').mkdir(parents=True)
        worker_state=worker/'baloot-autopilot3/baloot-state'
        (worker_state/'evidence-1726.md').write_text('worker held evidence')
        sealed_held_pair(worker_state,'worker')
        (worker_state/'last-block-1727').write_text('unrelated worker output')
        # Runtime run siblings exist on both hosts, as after bootstrap/materialize.
        (worker/'baloot-autopilot3/baloot-runs').mkdir(exist_ok=True)
        env.update(SMOKE_WORKER=str(worker),SMOKE_ARCHIVE=str(archive_path))
        script=vendor.split('while :; do\n  self_update')[0].replace('/home/khalid/work',str(worker))
        script+='\nSSH='+shlex.quote('bash '+shlex.quote(str(ssh)))+'\n'
        script+='ap3_sync_code || exit $?\nap3_state_sync || exit $?\nap3_sync_result ok || exit $?\n'
        output=command(['bash','-c',script],env=env,timeout=180)
        archive=archive_path.read_bytes()
        from code_generation import source_payload,generation_identity
        expected,source_commit,modes,types=source_payload(stage,commit=head,qualified=True)
        with tarfile.open(fileobj=io.BytesIO(archive)) as packed:
            manifest=json.load(packed.extractfile('manifest.json'))
            if set(manifest)!=set(expected):raise ValueError('wire inventory differs from qualified generation')
            for name,raw in expected.items():
                if manifest[name]['type']!='file' or packed.extractfile(name).read()!=raw or manifest[name]['source_commit']!=head:
                    raise ValueError('wire member differs from qualified generation: '+name)
        pointer=json.loads((worker/'codex-tasks/.ap3-current.json').read_text())
        generation=Path(pointer['path'])
        if pointer['generation']!=generation_identity(expected,head,modes,types):raise ValueError('worker generation identity differs from qualified wire')
        # Owner/unhold identify source from __file__ or pilot/.., which is the
        # current generation after bootstrap, not the external Git directory.
        release_source=command(ns+[sys.executable,'-B',inside/'sup/run-landed.py','sup/code_generation.py','--source',canonical/'ap3-landed/current'],env=env,timeout=120)
        if json.loads(release_source)['generation']!=pointer['generation']:raise ValueError('owner release source identity differs from packed worker')
        from code_generation import RUNTIME_FILES,RUNTIME_DIRS
        for name in (*RUNTIME_DIRS,*RUNTIME_FILES):
            link=generation/'baloot-autopilot3'/name
            if not link.is_symlink() or link.readlink()!=worker/'baloot-autopilot3'/name:raise ValueError('wrong worker runtime link: '+name)
        lines=[line[len('SYNC-RESULT: '):] for line in output.decode().splitlines() if line.startswith('SYNC-RESULT: ')]
        if len(lines)!=1:raise ValueError('real cmdlink result writer did not publish one receipt')
        result=json.loads(lines[0])
        if (result['status']!='expected-quarantine' or result.get('transport')!='complete' or result.get('converged') is not False or
                result.get('unresolved_prs')!=['1726'] or result['code_generation']!=pointer['generation']):
            raise ValueError('real result writer lost held PR divergence or worker generation')
        from sync_result import success
        if not success(result,pointer['generation']) or 'SYNC-VERIFY OK' in output.decode():raise ValueError('held quarantine lost landing exception or certified convergence')
        saved=json.loads((deployment/'runtime/baloot-state/sync-result.json').read_text())
        if saved!=result:raise ValueError('runtime sync receipt differs')
        if (deployment/'current/baloot-autopilot3/baloot-state/sync-result.json').exists():raise ValueError('generation state placeholder was written')
        central=deployment/'runtime/baloot-state'
        state_assertions={}
        for label,state,own in (('central',central,'central'),('worker',worker_state,'worker')):
            if (state/'evidence-1726.md').read_text()!=own+' held evidence':raise ValueError('quarantine replaced held evidence')
            if json.loads((state/'evidence-1726.md.identity.json').read_text())['run']!='prep6.held'+own:raise ValueError('quarantine split held evidence pair')
            if json.loads((state/'ALERTS-state-evidence-1726.json').read_text())['status']!='quarantined':raise ValueError('held evidence not quarantined')
            backups=list((state/'.state-conflicts/evidence-1726').rglob('evidence-1726.md'))
            if {p.read_text() for p in backups}!={'central held evidence','worker held evidence'}:raise ValueError('quarantine lost a version')
            if (state/'guidance-1727.md').read_text()!='unrelated central authority' or (state/'last-block-1727').read_text()!='unrelated worker output':raise ValueError('quarantine stopped unrelated STATE exchange')
            transfer=json.loads((state/'state-generation.json').read_text())
            if not set(('evidence-1726.md','evidence-1726.md.identity.json'))<=set(transfer['deferred']):raise ValueError('quarantine missing deferred receipt')
            state_assertions[label]=dict(quarantined=True,both_versions_preserved=True,unrelated_pull_and_push=True,receipt=transfer)
        if not (central/'ESCALATE-1726.owner-hold').is_file() or (worker_state/'ESCALATE-1726.owner-hold').exists():raise ValueError('owner hold custody changed')
        # Consume the real delivered result through the production landing wait.
        # A repeated exchange must keep its immutable exception across restarts.
        queue=host/'commands';out=queue/('ap3-land-'+identity+'.out')
        for attempt in range(2):
            if attempt:
                repeated=command(['bash','-c',script],env=env,timeout=180)
                result=json.loads(next(line[len('SYNC-RESULT: '):] for line in repeated.decode().splitlines() if line.startswith('SYNC-RESULT: ')))
                if result.get('expected_quarantines')!=saved.get('expected_quarantines'):raise ValueError('held pin was not durable')
                output=repeated
            land.save(deployment/'sync-required.json',dict(generation=identity))
            out.write_bytes(output)
            verified=land.wait_sync(deployment,identity,queue,1)
            if verified['status']!='expected-quarantine' or verified['converged'] is not False:raise ValueError('landing lost quarantine distinction')
        # A NEW undecidable conflict is never covered by the old owner hold.
        (worker_state/'fixcount-1728').write_text('99')
        (central/'fixcount-1728').write_text('1')
        unexpected=command(['bash','-c',script],env=env,timeout=180)
        bad=json.loads(next(line[len('SYNC-RESULT: '):] for line in unexpected.decode().splitlines() if line.startswith('SYNC-RESULT: ')))
        if bad['status']!='deferred' or success(bad,pointer['generation']) or 'SYNC-VERIFY OK' in unexpected.decode():raise ValueError('unexpected divergence certified')
        land.save(deployment/'sync-required.json',dict(generation=identity));out.write_bytes(unexpected)
        try:land.wait_sync(deployment,identity,queue,1)
        except ValueError as error:
            if not str(error).startswith('CRIT'):raise
            refusal=str(error)
        else:raise ValueError('unexpected divergence did not fence landing')
        if not (deployment/'sync-required.json').exists():raise ValueError('unexpected divergence lost fence')
        summary=dict(status='PASS',held_landing_verified=True,repeated_held_landing_verified=True,unexpected_divergence=dict(result=bad,refusal=refusal,fence_retained=True),state_exchange=state_assertions,layout='production bootstrap: live/current/generation, four companion aliases, runtime binds',
                     generation=identity,worker=pointer,archive_sha256=hashlib.sha256(archive).hexdigest(),result=saved,
                     output=output.decode(),wire_members=len(manifest),wire_types=sorted({m['type'] for m in manifest.values()}),qualified_bytes_verified=True,owner_release_identity_verified=True,real_shell_functions=['ap3_sync_code','ap3_state_sync','ap3_sync_result'],network=False)
        land.save(evidence/'sync-smoke.json',summary)
        return summary


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--tree',type=Path,default=SUP.parent)
    p.add_argument('--tools-root',type=Path,default=Path(os.environ.get('PILOT_TEST_TOOLS_ROOT','/home/khalid/work/codex-tasks')))
    p.add_argument('--evidence',type=Path,required=True);a=p.parse_args()
    try:smoke(a.tree,a.tools_root,a.evidence);print('PASS ap3-sync production bootstrap materialize + bidirectional STATE quarantine + runtime result');return 0
    except Exception as error:print('CRIT sync smoke: '+str(error),file=sys.stderr);return 1

if __name__=='__main__':sys.exit(main())
