"""One owned scoped-analysis invocation; no direct model CLI or outside fallback."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
from isolate_parts.scope_contract import request, digest, verify_reply, ANSWER_LIMIT, bounded_bytes, state_root, directory_path

ROOT = Path(__file__).resolve().parents[1]


def run_owned(command, env, timeout, *, diagnostic, lock_fds=()):
    from isolate import guarded_popen, close_control
    overflow = threading.Event(); failures = []
    limit = 8 * 1024 * 1024
    with Path(diagnostic).open('xb') as output:
        process = guarded_popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, env=env, pass_fds=tuple(lock_fds))
        def drain():
            count = 0
            try:
                while True:
                    data = process.stdout.read1(65536)
                    if not data:break
                    keep = data[:max(0,limit-count)]
                    if keep:output.write(keep);output.flush();count += len(keep)
                    if len(keep) != len(data) and not overflow.is_set():
                        output.write(b'\nSCOPED ANALYSIS REFUSED: diagnostic byte budget exceeded\n');output.flush()
                        overflow.set()
            except (OSError, ValueError) as error:failures.append(str(error));overflow.set()
        reader = threading.Thread(target=drain,daemon=True);reader.start()
        deadline = time.monotonic()+timeout
        try:
            while process.poll() is None:
                if overflow.is_set():raise ValueError('scoped-analysis diagnostic budget/fanout refused')
                remaining = deadline-time.monotonic()
                if remaining <= 0:raise ValueError('scoped-analysis launcher deadline exceeded')
                try:process.wait(timeout=min(remaining,0.2))
                except subprocess.TimeoutExpired:pass
            if process.returncode:raise ValueError('scoped-analysis isolation launcher refused; no model fallback')
        finally:
            close_control(process)
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
            reader.join(timeout=10)
            if reader.is_alive():raise ValueError('scoped-analysis diagnostic stream incomplete')
            process.stdout.close()
        if overflow.is_set() or failures:raise ValueError('scoped-analysis diagnostic proof incomplete')


def invoke(raw, *, state, base, agent, model, timeout=900, lock_fds=()):
    expected = digest(raw)
    request(raw, expected, base=base, agent=agent, model=model)
    if type(timeout) not in (int, float) or not 0 < timeout <= 1800:
        raise ValueError('scoped-analysis timeout must be positive and at most 1800 seconds')
    state = state_root(state)
    attempts = state/'scope-isolation-attempts'
    attempts.mkdir(parents=True,exist_ok=True,mode=0o700)
    attempt = Path(tempfile.mkdtemp(prefix='attempt-',dir=attempts))
    (attempt/'request.json').write_bytes(raw)
    with tempfile.TemporaryDirectory(prefix='scope-isolated-') as temporary:
        root = Path(temporary)
        work = root/'input'; work.mkdir(mode=0o700)
        (work/'request.json').write_bytes(raw)
        answer = root/'answer.json'
        command = [sys.executable, str(ROOT/'isolate.py'), '--profile', 'position', '--flow', 'position',
                   '--purpose', 'scoped-analysis', '--prove', '--position-agent', agent, '--base', base,
                   '--analysis-request-sha256', expected, '--', 'codex', 'exec', '--skip-git-repo-check',
                   '-m', model, '-s', 'read-only', '-C', str(work), '-o', str(answer), '-']
        try:
            run_owned(command, dict(os.environ, PILOT_ISOLATION_STATE=str(state)), timeout,
                      diagnostic=attempt/'launcher.log', **({'lock_fds': tuple(lock_fds)} if lock_fds else {}))
            # Old launchers reject the unknown purpose before launching a model.
            # Even a successful process must supply the full exact-invocation proof.
            if answer.is_symlink() or not answer.is_file():raise ValueError('scoped-analysis launcher returned no regular answer')
            raw_answer=bounded_bytes(answer,ANSWER_LIMIT)
            # Preserve exact bounded answer before identity/proof acceptance.
            (attempt/'answer.json').write_bytes(raw_answer)
            value = json.loads(raw_answer)
            run = value.get('run_id') if isinstance(value, dict) else None
            if not isinstance(run, str) or not re.fullmatch(r'[0-9]{8}T[0-9]{6}Z-[0-9a-f]{12}', run):
                raise ValueError('scoped-analysis answer has no canonical launcher run identity')
            evidence = directory_path(state/'isolation'/run)
            reply = verify_reply(answer, evidence, expected, base=base, agent=agent, model=model)
            (attempt/'reply.json').write_text(json.dumps(reply,sort_keys=True)+'\n')
            return dict(reply, attempt=str(attempt))
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError, subprocess.SubprocessError) as error:
            from isolate_parts.scope_contract import retain_failure
            retain_failure(answer,attempt)
            (attempt/'failure.txt').write_text(str(error)+'\n')
            raise ValueError('scoped-analysis failed: '+str(error)+'; retained attempt '+str(attempt)) from error
