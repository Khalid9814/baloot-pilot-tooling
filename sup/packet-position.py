#!/usr/bin/env python3
"""Acquire a bounded isolated position and publish immutable answer/evidence.

Round 1 admits no candidate or previous position. Revisions admit only the
explicit hash-bound revision.json context; no candidate ever enters. Positions always
prove/enforce while live rollout remains shadow. Failed publication is retained
as incomplete evidence and can be retried; a published answer stays immutable.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import argparse
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from packet_agreement import document, sha, retain_rejected, failure_reason
from isolation_audit import verify
from pilot_git import environment as git_environment
from isolate import guarded_popen, close_control

ROOT = Path(__file__).resolve().parent.parent


def run_owned(command, deadline, phase, phase_timeout=None, **kwargs):
    """Use the launcher's subreaper/control-pipe ownership, even for Git setup."""
    remaining=deadline-time.monotonic()
    limit=min(remaining,phase_timeout) if phase_timeout is not None else remaining
    if limit<=0:raise subprocess.TimeoutExpired(phase,0)
    # A file cannot fill a pipe and deadlock wait(). Keep it open through owned
    # cleanup so even a timeout retains the launcher's final refusal/escalation.
    with tempfile.TemporaryFile() as errors:
        process=guarded_popen(command,stderr=errors,**kwargs)
        try:
            try:
                rc=process.wait(timeout=limit)
                if rc:raise subprocess.CalledProcessError(rc,command)
            finally:
                # EOF asks the existing guardian to reap its whole owned tree,
                # including children that detached into new sessions.
                close_control(process)
                try:process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill();process.wait(timeout=5)
        except (OSError, subprocess.SubprocessError) as error:
            errors.seek(0)
            error.stderr=errors.read().decode('utf-8',errors='replace')
            raise
        errors.seek(0)
        return subprocess.CompletedProcess(command,rc,stderr=errors.read().decode('utf-8',errors='replace'))


def preserve_incomplete(path, agent):
    if path.is_symlink() or not path.is_dir():
        raise ValueError('incomplete evidence is not a regular directory')
    path.rename(path.parent/('.'+agent+'-isolation-incomplete-'+uuid.uuid4().hex))


def verify_position_answer(answer, evidence, directory, agent):
    """Bind the sealed answer to this run and the exact current round context."""
    receipt = verify(evidence)
    meta, _ = document(answer)
    cfg = json.loads((evidence/'config.json').read_text())
    inputs, _ = document(directory/'inputs.md')
    binding = dict(base=inputs['base'], inputs_sha256=sha(directory/'inputs.md'))
    revision = directory/'revision.json'
    if revision.exists() or revision.is_symlink():
        from agreement_sources import read_regular
        import hashlib
        raw = read_regular(directory, 'revision.json')
        context = json.loads(raw)
        if type(context.get('round')) is not int or not 2 <= context['round'] <= 5:
            raise ValueError('malformed revision context')
        binding.update(round=context['round'], revision_sha256=hashlib.sha256(raw).hexdigest())
    checks = dict(run_id=meta.get('run_id') == receipt['run_id'] == cfg.get('run_id'),
                  author=meta.get('author') == agent == cfg.get('position_agent'),
                  instance_id=bool(meta.get('instance_id')) and meta['instance_id'] == cfg.get('instance_id'),
                  inputs_sha256=meta.get('inputs_sha256') == binding['inputs_sha256'],
                  position=cfg.get('profile') == 'position' and cfg.get('purpose','packet-position') == 'packet-position' and cfg.get('position') == binding,
                  time=bool(meta.get('time')) and meta['time'] == cfg.get('position_time'),
                  answer_sha256=(evidence/'answer.sha256').read_text().strip() == sha(answer))
    for field, valid in checks.items():
        if not valid:
            raise ValueError('position answer/evidence binding differs: '+field)
    return receipt


def acquire(a, deadline):
    inputs, _ = document(a.directory/'inputs.md')
    base, ih = inputs['base'], sha(a.directory/'inputs.md')
    agent=a.agent.lower()
    output = a.directory/(agent+'-position.md')
    evidence_dest = a.directory/(agent+'-isolation')
    if os.path.lexists(output):
        raise ValueError('positions are immutable; choose a new agreement round directory')
    if os.path.lexists(evidence_dest):
        preserve_incomplete(evidence_dest,agent)
    with tempfile.TemporaryDirectory(prefix='pilot-position-') as tmp:
        work = Path(tmp)
        shutil.copyfile(a.directory/'inputs.md',work/'inputs.md')
        revision = a.directory/'revision.json'
        if revision.exists():
            from agreement_sources import read_regular
            (work/'revision.json').write_bytes(read_regular(a.directory, 'revision.json'))
        from agreement_sources import copy_position_evidence
        copy_position_evidence(a.directory, work, inputs)
        # Run the wrapper itself inside the owned deadline, including its config
        # inspection. No unbounded parent-side Git discovery precedes the call.
        git=[sys.executable,str(ROOT/'sup/pilot_git.py')]
        run_owned([*git,'clone','-q','--no-hardlinks','--dissociate',str(a.repo),str(work/'repo')],
                  deadline=deadline,phase='clone',phase_timeout=120,env=git_environment())
        run_owned([*git,'-C',str(work/'repo'),'checkout','-q','--detach',base],
                  deadline=deadline,phase='checkout',phase_timeout=120,env=git_environment())
        answer = work.parent/(work.name+'.answer')
        try:
            command = ['nice','-n','15','python3',str(ROOT/'sup/isolate.py'),'--profile','position',
                       '--position-agent',a.agent,'--rejected-output',str(a.directory/(agent+'-position.rejected.md')),'--flow','position','--docs','--base',base,
                       '--inputs-sha256',ih,'--','codex','exec','--skip-git-repo-check','-m',a.model,
                       '-s','read-only','-C',str(work),'-o',str(answer),'-']
            run_owned(command,deadline=deadline,phase='position',stdin=subprocess.DEVNULL)
            meta, _ = document(answer)
            evidence = Path(os.environ.get('PILOT_ISOLATION_STATE', str(ROOT/'baloot-state')))/'isolation'/meta['run_id']
            verify_position_answer(answer, evidence, a.directory, a.agent)
            # Stage on the destination filesystem. Answer creation commits the
            # pair; absence of an answer identifies recoverable partial copies.
            with tempfile.TemporaryDirectory(prefix='.'+agent+'-publication-',dir=a.directory) as stage:
                staged=Path(stage)/'evidence'
                shutil.copytree(evidence,staged)
                verify_position_answer(answer, staged, a.directory, a.agent)
                if evidence_dest.exists():raise ValueError('position evidence appeared during acquisition')
                staged.rename(evidence_dest)
                try:
                    run_owned(['python3',str(ROOT/'sup/safe-edit.py'),'--create',str(output),str(answer)],
                              deadline=deadline,phase='publication',phase_timeout=30)
                except BaseException:
                    if not os.path.lexists(output):preserve_incomplete(evidence_dest,agent)
                    raise
            print(json.dumps(dict(position=str(output),evidence=str(evidence_dest),run_id=meta['run_id'],sha256=sha(output))))
            return 0
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            retain_rejected(answer, a.directory/(agent+'-position.rejected.md'))
            raise
        finally:
            answer.unlink(missing_ok=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--agent', choices=['Codex','Claude'], required=True)
    p.add_argument('--directory', type=Path, required=True)
    p.add_argument('--repo', type=Path, required=True)
    p.add_argument('--model', required=True)
    p.add_argument('--timeout', type=float, default=1800, help='overall acquisition deadline in seconds')
    a = p.parse_args()
    if not 0<a.timeout<=3600:raise ValueError('timeout must be positive and at most 3600 seconds')
    deadline=time.monotonic()+a.timeout
    # Independent agents keep independent locks, so parallel positions stay parallel.
    fd=os.open(a.directory/('.'+a.agent.lower()+'-position.lock'),os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:return acquire(a,deadline)
        except (OSError,ValueError,KeyError,subprocess.SubprocessError) as error:
            (a.directory/('.'+a.agent.lower()+'-position-failure.json')).write_text(
                json.dumps(dict(status='POSITION_FAILED',agent=a.agent,reason=failure_reason(error)))+'\n')
            raise
    finally:os.close(fd)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError,ValueError,KeyError,subprocess.SubprocessError) as error:
        print('POSITION REFUSED: '+failure_reason(error),file=sys.stderr)
        sys.exit(125)
