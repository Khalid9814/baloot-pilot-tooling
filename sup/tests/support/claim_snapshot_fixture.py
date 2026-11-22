import json
from pathlib import Path
import tempfile
from unittest import mock
import claim_snapshot as leases, decision_inventory
from pr_lifecycle import claim_mutex
GEN='a'*32;HOLDER=dict(host='khalidWorks',pid=42,boot_id='boot-x',start_time=100.5,claim_generation=GEN)
class ClaimSnapshotFixture:
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.state=Path(self.tmp.name);self.pr='12';self.claim=self.state/'claimlock-12';self.claim.mkdir()
        self.generation=GEN;self.holder=dict(HOLDER);self.now=10**12
        (self.claim/'holder').write_text('khalidWorks 42\n');(self.claim/'generation').write_text(GEN+'\n')
        (self.claim/'identity.json').write_text(json.dumps(dict(pid=42,boot='boot-x',created=100.5,observed=100.5)))
        decision_inventory.publish_current(self.state)
        clock=mock.patch.object(leases,'_now_ns',lambda:self.now);clock.start();self.addCleanup(clock.stop)
    def locked(self,fn,*args):
        with claim_mutex(self.state):return fn(self.state,self.pr,*args)
    def acquire(self):return self.locked(leases.acquire_locked,self.holder)
    def validate(self,holder,token):return self.locked(leases.validate_locked,holder,token)
    def publish_inventory(self):decision_inventory.publish_current(self.state)
