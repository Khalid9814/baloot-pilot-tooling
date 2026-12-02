"""Private hosted fixtures using the real maintenance and leased-round APIs."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

SUP = Path(__file__).resolve().parents[1]
if str(SUP) not in sys.path:
    sys.path.insert(0, str(SUP))
from pr_lifecycle import load, transact
from repair_lifecycle.records import legacy_inventory


def inventory(state):
    import decision_inventory
    (state / 'decision-inventory.json').write_text(
        json.dumps(decision_inventory.snapshot(state))
    )


def install(root):
    directory = Path(root) / 'sup'
    from sup.tests.c2_fixture_runtime import install as install_runtime
    install_runtime(directory)
    for name in ('claim_snapshot.py', 'decision_inventory.py'):
        shutil.copyfile(SUP / name, directory / name)
    for name in ('claim.sh', 'env-credit.sh', 'owner_record.py', 'plan_owner.py',
                 'plan_branches.py', 'owner-ledger-chain.py', 'owner_channel.py',
                 'resource-lifetime.sh', 'resource_lifetime.py', 'lease-publish.py',
                 'primary_evidence.py', 'publication_fence.py', 'nochange_preflight.py'):
        shutil.copyfile(SUP / name, directory / name)
    return directory / 'env-credit.sh'


def environment(state, **extra):
    inventory(state)
    return dict(os.environ, BALOOT_STATE=str(state), BALOOT_HOST='khalidWorks', **extra)


def proof(root, operation, **fields):
    root = Path(root)
    state = root / 'baloot-state'
    inventory(state)
    primary = root / 'baloot-state/evidence-7.md'
    raw = primary.read_bytes() if primary.exists() else b'private fixture evidence'
    sources={'primary-evidence': hashlib.sha256(raw).hexdigest()}
    for receipt in sorted(root.glob('writer-effect-*/receipt.json')):
        sources[str(receipt.relative_to(root))]=hashlib.sha256(receipt.read_bytes()).hexdigest()
    record = dict(schema='repair-maintenance/v1', operation=operation,
                  repo='Khalid9814/baloot-platform', pr=7,
                  reason='Reviewed private fixture environment repair',
                  sources=sources, **fields)
    path = root / (operation + '-proof.json')
    path.write_text(json.dumps(record, sort_keys=True) + '\n')
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def adopt(root, baseline):
    root = Path(root); state = root / 'baloot-state'
    import decision_inventory
    decision_inventory.publish_current(state)
    path, sha = proof(root, 'adopt', baseline=baseline,
                      inventory=legacy_inventory(state, 7), unknown=False)
    result = subprocess.run(['python3', str(root / 'sup/pr_lifecycle.py'), '--maintenance',
                             str(state), '7', 'adopt', str(path), sha],
                            env=environment(state), capture_output=True, text=True, timeout=40)
    if result.returncode:
        raise AssertionError('actual fixture adoption failed: ' + result.stderr)
    return json.loads(result.stdout)


def claim(root):
    root = Path(root); state = root / 'baloot-state'
    inventory(state)
    result = subprocess.run(['bash', str(root / 'sup/claim.sh'), 'claim-repair-leased-v1', '7',
                             'khalidWorks', str(os.getpid())], env=environment(state),
                            capture_output=True, text=True, timeout=40)
    if result.returncode:
        raise AssertionError('actual fixture worker claim failed: ' + result.stderr)
    value = json.loads(result.stdout)
    return dict(host='khalidWorks', pid=os.getpid(),
                generation=value['holder']['claim_generation'], token=value['token'])


def release(root, lease):
    root = Path(root); state = root / 'baloot-state'
    from claim_snapshot import release as release_snapshot
    from repair_lifecycle.records import lease_identity
    identity = lease_identity(state, 7, lease)['identity']
    holder = dict(host=lease['host'], pid=lease['pid'], boot_id=identity['boot'],
                  start_time=identity['created'], claim_generation=lease['generation'])
    release_snapshot(state, 7, holder, lease['token'])
    subprocess.run(['bash', str(root / 'sup/claim.sh'), 'release', '7', lease['host'],
                    str(lease['pid']), lease['generation']], env=environment(state),
                   capture_output=True, text=True, timeout=40, check=True)


def rpc(state, lease, operation, **payload):
    return transact(state, 7, operation, lease=lease,
                    signature=json.dumps(payload, sort_keys=True).encode().hex())


def seed(root, *, baseline=3, attempts=2, checkpoint=False, counter=None, writer_code=0):
    """Adopt the stated history, then charge actual distinct completed leases."""
    root = Path(root); state = root / 'baloot-state'
    install(root)
    (state / 'fixcount-7').write_text(str(baseline) + '\n' if counter is None else counter)
    (state / 'fix-round-limit').write_text(str(max(5, baseline + attempts)) + '\n')
    adopt(root, baseline)
    identities = []
    for _ in range(attempts):
        lease = claim(root)
        try:
            attempt = rpc(state, lease, 'round-reserve', head='a' * 40,
                          inputs_sha256='b' * 64, guidance_sha256='-')['round_receipt']['attempt']
            result = rpc(state, lease, 'round-step', attempt=attempt, head='a' * 40,
                         prompt_sha256='b' * 64, flow='prep-fix', ordinal=1, guidance_sha256='-')
            if result['round_receipt']['launch'] is not True:
                raise AssertionError('fixture writer substep was not admitted')
            # This controlled external fixture effect has a real complete,
            # hash-bound receipt; a reason string or rc alone cannot refund it.
            log=finished_receipt(root,len(identities)+1,writer_code)
            from repair_lifecycle.results import finished
            if not finished(log,0,writer_code):
                raise AssertionError('private writer completion receipt was refused')
            rpc(state, lease, 'round-complete', attempt=attempt, head='a' * 40, status='completed')
            identities.append(attempt)
            if checkpoint and len(identities) == attempts:
                rpc(state, lease, 'checkpoint', kind='nochange', inputs_sha256='c' * 64)
        finally:
            release(root, lease)
    return identities


def credit_proof(root, attempts):
    state = Path(root) / 'baloot-state'
    return proof(root, 'credit', attempts=sorted(attempts), checkpoint=load(state, 7).get('incident_sha256', ''))


def credit(root, path, sha, env=None):
    root = Path(root); state = root / 'baloot-state'
    return subprocess.run(['bash', str(root / 'sup/env-credit.sh'), '7', str(path), sha],
                          env=environment(state) if env is None else env,
                          capture_output=True, text=True, timeout=40)


def finished_receipt(root, ordinal, code):
    directory=Path(root)/f'writer-effect-{ordinal}'
    directory.mkdir()
    output=directory/'output.txt';output.write_text('controlled private writer effect\n')
    run=f'private-writer-{ordinal}'
    record=dict(mode='enforce',run_id=run,launcher_complete=True,exit_code=code,
                files={output.name:hashlib.sha256(output.read_bytes()).hexdigest()})
    (directory/'receipt.json').write_text(json.dumps(record))
    log=directory/'launcher.log'
    log.write_text(f'ISOLATION mode=enforce run={run} evidence={directory}\n')
    return log
