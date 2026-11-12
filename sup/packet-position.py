#!/usr/bin/env python3
"""Produce a fresh isolated position from inputs.md and a standalone base checkout.

No candidate/previous position is copied into the launch directory. Position runs
always prove/enforce even while the live rollout remains shadow. Credentials are
only bound by the launcher; this caller never reads them. Existing positions are
immutable: use a new agreement round directory for a new run.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from packet_agreement import document, sha
from isolation_audit import verify
from pilot_git import command as git_command, environment as git_environment

ROOT = Path(__file__).resolve().parent.parent


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--agent', choices=['Codex','Claude'], required=True)
    p.add_argument('--directory', type=Path, required=True)
    p.add_argument('--repo', type=Path, required=True)
    p.add_argument('--model', required=True)
    a = p.parse_args()
    inputs, _ = document(a.directory/'inputs.md')
    base, ih = inputs['base'], sha(a.directory/'inputs.md')
    output = a.directory/(a.agent.lower()+'-position.md')
    evidence_dest = a.directory/(a.agent.lower()+'-isolation')
    if output.exists() or evidence_dest.exists():
        raise ValueError('positions are immutable; choose a new agreement round directory')
    with tempfile.TemporaryDirectory(prefix='pilot-position-') as tmp:
        work = Path(tmp)
        shutil.copyfile(a.directory/'inputs.md',work/'inputs.md')
        subprocess.run(git_command(['clone','-q','--no-hardlinks','--dissociate',str(a.repo),str(work/'repo')]),env=git_environment(),check=True)
        subprocess.run(git_command(['-C',str(work/'repo'),'checkout','-q','--detach',base]),env=git_environment(),check=True)
        # Answer is outside work: the position cannot access any output/evidence.
        answer = work.parent/(work.name+'.answer')
        try:
            command = ['nice','-n','15','python3',str(ROOT/'sup/isolate.py'),'--profile','position',
                       '--position-agent',a.agent,'--flow','position','--docs','--base',base,
                       '--inputs-sha256',ih,'--','codex','exec','--skip-git-repo-check','-m',a.model,
                       '-s','read-only','-C',str(work),'-o',str(answer),'-']
            result = subprocess.run(command,stdin=subprocess.DEVNULL)
            if result.returncode:
                return result.returncode
            meta, _ = document(answer)
            evidence = Path(os.environ.get('PILOT_ISOLATION_STATE', str(ROOT/'baloot-state')))/'isolation'/meta['run_id']
            receipt = verify(evidence)
            if (receipt['run_id'] != meta['run_id'] or meta.get('author') != a.agent or
                    meta.get('inputs_sha256') != ih or (evidence/'answer.sha256').read_text().strip() != sha(answer)):
                raise ValueError('position answer/evidence binding differs')
            shutil.copytree(evidence,evidence_dest)
            # Creation is exclusive and validated by the same safe editor used for live tooling.
            subprocess.run(['python3',str(ROOT/'sup/safe-edit.py'),'--create',str(output),str(answer)],check=True)
            print(json.dumps(dict(position=str(output),evidence=str(evidence_dest),run_id=meta['run_id'],sha256=sha(output))))
            return 0
        finally:
            answer.unlink(missing_ok=True)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError,ValueError,KeyError,subprocess.SubprocessError) as error:
        print('POSITION REFUSED: '+str(error),file=sys.stderr)
        sys.exit(125)
