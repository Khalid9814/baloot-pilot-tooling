"""Synthetic central PR state; actual lifecycle transactions, never live custody."""
import json
from pathlib import Path
import sys
import tempfile
import uuid

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from pr_lifecycle import load, save, transact
from repair_lifecycle import rounds
from repair_lifecycle.records import legacy_inventory, lease_identity, REPAIR_PROTOCOL


class RoundFixture:
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(); self.addCleanup(temporary.cleanup)
        self.state = Path(temporary.name); self.pr = 7
        (self.state / 'fix-round-limit').write_text('5\n')
        self.lease = self.claim()

    def claim(self, host='khalidWorks', pid=120, *, generation=None):
        path = self.state / 'claimlock-7'; path.mkdir(exist_ok=True)
        generation = generation or uuid.uuid4().hex
        (path / 'holder').write_text(f'{host} {pid}\n')
        (path / 'generation').write_text(generation + '\n')
        (path / 'purpose').write_text('repair\n')
        (path / 'identity.json').write_text(json.dumps(dict(pid=pid, boot='synthetic-boot', created=100.0)))
        self.lease = dict(host=host, pid=pid, generation=generation)
        (path / 'repair-protocol.json').write_text(json.dumps(dict(protocol=REPAIR_PROTOCOL,lease=lease_identity(self.state,7,self.lease))))
        return self.lease

    def adopt(self, count=0):
        (self.state / 'fixcount-7').write_text(str(count)+'\n')
        row = load(self.state, 7)
        request = dict(inventory=legacy_inventory(self.state, 7), baseline=count,
                       reason='captured synthetic fixture baseline, no historical replay claim', token='b'*32)
        row = rounds.adopt(self.state, 7, row, request, self.lease)
        save(self.state / 'pr-lifecycle-7.json', row, durable=True)
        return row

    def rpc(self, operation, **payload):
        return transact(self.state, 7, operation, lease=self.lease,
                        signature=json.dumps(payload, sort_keys=True).encode().hex())

    def reserve(self):
        return self.rpc('round-reserve', head='a'*40, inputs_sha256='b'*64, guidance_sha256='-')['round_receipt']['attempt']

    def step(self, attempt, ordinal=1):
        return self.rpc('round-step', attempt=attempt, ordinal=ordinal, head='a'*40,
                        prompt_sha256='b'*64, flow='prep-fix', guidance_sha256='-')['round_receipt']['launch']

    def complete(self, attempt, status='completed'):
        return self.rpc('round-complete', attempt=attempt, status=status, head='a'*40)

    def charged(self):
        return rounds.current(self.state, 7)

    def credit(self, attempts):
        row = load(self.state, 7)
        request = dict(attempts=sorted(attempts), reason='synthetic confirmed tooling root fix',
                       proof_sha256='c'*64, checkpoint=row.get('incident_sha256', ''))
        row = rounds.credit(self.state, 7, row, request, self.lease)
        save(self.state / 'pr-lifecycle-7.json', row, durable=True)
        return row, request


def initialize(state, pr, pid, *, baseline=None, stopped=False):
    """Explicit synthetic baseline adoption, shared by hosted shell fixtures."""
    state=Path(state);state.mkdir(parents=True,exist_ok=True)
    path=state/f'claimlock-{pr}';path.mkdir(exist_ok=True)
    generation=uuid.uuid4().hex
    (path/'holder').write_text(f'khalidWorks {pid}\n')
    (path/'generation').write_text(generation+'\n')
    (path/'purpose').write_text('repair\n')
    (path/'identity.json').write_text(json.dumps(dict(pid=int(pid),boot='synthetic-shell-fixture',created=100.0)))
    lease=dict(host='khalidWorks',pid=int(pid),generation=generation)
    (path/'repair-protocol.json').write_text(json.dumps(dict(protocol=REPAIR_PROTOCOL,lease=lease_identity(state,int(pr),lease))))
    row=load(state,int(pr))
    if 'rounds' not in row:
        from repair_lifecycle.records import legacy_count
        count=legacy_count(state,pr) if baseline is None else baseline
        request=dict(inventory=legacy_inventory(state,pr),baseline=count,reason='explicit isolated fixture baseline',token='f'*32)
        row=rounds.adopt(state,int(pr),row,request,dict(host='khalidWorks',pid=int(pid),generation=generation))
        save(state/f'pr-lifecycle-{pr}.json',row,durable=True)
    import decision_inventory
    decision_inventory.publish_current(state)
    import claim_snapshot
    identity=lease_identity(
        state,
        int(pr),
        dict(host='khalidWorks',pid=int(pid),generation=generation),
    )['identity']
    holder=dict(
        host='khalidWorks',
        pid=int(pid),
        boot_id=identity['boot'],
        start_time=identity['created'],
        claim_generation=generation,
    )
    token=claim_snapshot.acquire_locked(state,int(pr),holder)['token']
    return generation,token


def shell_initialize(pr):
    return '''
CLAIM_VALUES=$(python3 - "$D" "$S" "'''+str(pr)+'''" $$ <<'PYROUNDSETUP'
import sys
sys.path.insert(0,sys.argv[1])
from sup.tests.repair_round_fixture import initialize
generation,token=initialize(sys.argv[2],int(sys.argv[3]),int(sys.argv[4]))
print(generation)
print(token)
PYROUNDSETUP
) || exit 1
mapfile -t _claim_values <<< "$CLAIM_VALUES"
CLAIM_GENERATION=${_claim_values[0]}
CLAIM_TOKEN=${_claim_values[1]}
unset CLAIM_VALUES _claim_values
BALOOT_HOST=khalidWorks
'''
