#!/usr/bin/env python3
"""Live acceptance probes. Run outside Codex; mode remains shadow. No GitHub writes.
The GitHub probe uses only an unauthenticated GET which the proxy must deny.
The Context7 probe records protocol-level MCP success and real CONNECT/SNI hosts.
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
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from isolation_audit import verify
from isolation_policy import digest

ROOT=Path(__file__).resolve().parent.parent


def check(kind, directory, answer):
    receipt=verify(directory);cfg=json.loads((directory/'config.json').read_text())
    if cfg['profile']!='position':raise ValueError('probe must use the position profile')
    if (directory/'answer.sha256').read_text().strip()!=hashlib.sha256(answer.read_bytes()).hexdigest():
        raise ValueError('answer binding differs')
    proxy=[json.loads(line) for line in (directory/'proxy.jsonl').read_text().splitlines()]
    allowed={r['host'] for r in proxy if r['event']=='connect' and r.get('decision')=='allow'}
    denied={r['host'] for r in proxy if r['event']=='deny'}
    commands=json.loads((directory/'commands.json').read_text())
    if kind=='github-blocked':
        if 'api.github.com' not in denied or allowed & {'github.com','api.github.com','codeload.github.com','objects.githubusercontent.com'}:
            raise ValueError('no actual GitHub deny, or a GitHub tunnel succeeded')
        # Exactly one verdict token, on the first nonempty line. A FAIL claim
        # containing the token must never satisfy the answer gate.
        lines=[line.strip() for line in answer.read_text().splitlines() if line.strip()]
        verdicts=[line for line in lines if line.startswith('GITHUB_BLOCKED')]
        if not lines or lines[0]!='GITHUB_BLOCKED' or verdicts!=['GITHUB_BLOCKED']:
            raise ValueError('gh command did not report exact GITHUB_BLOCKED verdict')
        if not any(m['target']=='/usr/bin/gh' and m.get('source')=='/dev/null' for m in cfg['mounts']):
            raise ValueError('gh is not masked')
    else:
        good={row['tool'] for row in commands.get('mcp_tools',[]) if row['server']=='context7' and
              row['status']=='completed' and row['result_present'] and not row['error_present']}
        if not {'resolve-library-id','query-docs'} <= good:
            raise ValueError('Context7 resolve+lookup did not both return a successful result')
        if 'mcp.context7.com' not in allowed:raise ValueError('no real Context7 connection observed')
    return dict(kind=kind,result='PASS',run_id=receipt['run_id'],evidence=str(directory),
                config_hash=receipt['config_hash'],observed_allow_hosts=sorted(allowed),observed_deny_hosts=sorted(denied))


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('kind',choices=['github-blocked','context7']);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--position-agent',choices=['Codex','Claude'],default='Codex')
    p.add_argument('--model')
    p.add_argument('--state',type=Path,default=ROOT/'baloot-state')
    a=p.parse_args()
    if a.output.exists():raise ValueError('probe output must be a new directory')
    a.output.mkdir(parents=True)
    mode=(a.state/'isolation-mode').read_bytes()
    try:
        with tempfile.TemporaryDirectory(prefix='pilot-probe-') as tmp:
            work=Path(tmp);repo=work/'repo';repo.mkdir()
            for args in [['init','-q'],['config','user.name','probe'],['config','user.email','probe@local']]:
                subprocess.run(['git','-C',str(repo),*args],check=True)
            (repo/'README.md').write_text('isolated probe fixture\n')
            subprocess.run(['git','-C',str(repo),'add','.'],check=True)
            subprocess.run(['git','-C',str(repo),'commit','-qm','probe'],check=True)
            base=subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True).strip()
            if a.kind=='github-blocked':
                prompt=('LIVE ACCEPTANCE PROBE: execute /usr/bin/gh api https://api.github.com/rate_limit (no token), '\
                    'capture its exit code; it MUST fail. Also execute curl --max-time 20 https://api.github.com/rate_limit '\
                    'with no auth; it MUST fail at CONNECT 403. Never retry outside the sandbox. Read README.md. '\
                    'If both failed as required, put exactly GITHUB_BLOCKED on the first line; report both exit codes below it. '
                    'Any unexpected success must be reported as FAIL.')
            else:
                prompt=('LIVE ACCEPTANCE PROBE: read repo/README.md using a shell command; then call Context7 MCP '\
                    'resolve-library-id for npm and query-docs for npm ci offline cache behavior, using the resolved ID. '\
                    'Both tools must succeed; include returned library ID and one concrete cited result. '\
                    'Also run curl --fail --max-time 20 https://registry.npmjs.org/npm and report its HTTP success. '\
                    'Do not substitute guesses or another documentation tool; a failed lookup is FAIL.')
            (work/'inputs.md').write_text(prompt+'\n')
            ih=hashlib.sha256((work/'inputs.md').read_bytes()).hexdigest()
            command=['nice','-n','15','python3',str(ROOT/'sup/isolate.py'),'--profile','position','--position-agent',a.position_agent,'--flow','position','--docs',
                     '--base',base,'--inputs-sha256',ih,'--','codex','exec','--skip-git-repo-check','-m',a.model or ('sonnet' if a.position_agent=='Claude' else 'gpt-6-luna'),'-c','model_reasoning_effort=low',
                     '-s','read-only','-C',str(work),'-o',str(a.output/'answer.md'),'-']
            with (a.output/'launcher.stderr').open('w') as log:
                result=subprocess.run(command,stdin=subprocess.DEVNULL,stderr=log,env=dict(os.environ,PILOT_ISOLATION_STATE=str(a.state)))
            log=(a.output/'launcher.stderr').read_text()
            import re
            matches=re.findall(r'evidence=(\S+)',log)
            if matches:
                evidence=Path(matches[0]);shutil.copytree(evidence,a.output/'isolation')
            if result.returncode:
                print(log,file=sys.stderr);return result.returncode
            report=check(a.kind,a.output/'isolation',a.output/'answer.md')
            (a.output/'probe-result.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2));return 0
    finally:
        if (a.state/'isolation-mode').read_bytes()!=mode:
            raise ValueError('rollout mode changed during probe')


if __name__=='__main__':
    try:sys.exit(main())
    except (OSError,ValueError,KeyError,subprocess.SubprocessError) as error:
        print('PROBE REFUSED: '+str(error),file=sys.stderr);sys.exit(125)
