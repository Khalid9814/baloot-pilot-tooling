"""Disposable real Owner chain; never a rollout/probe or live-state fixture."""
import copy
import hashlib
import json
from pathlib import Path
import shutil
import sys
from datetime import datetime, timezone

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
from plan_owner import Owner, CHAIN
from owner_record import record
from health_parts import merge_rollout_contract as contract


class Fixture:
    def __init__(self, root):
        self.root=Path(root);self.state=self.root/'state';self.state.mkdir()
        self.ledger=self.root/'ledger';self.chain=self.root/'chain.tsv';self.plan=self.root/'plan.json'
        capture=SUP/'tests/fixtures/enforce5'
        shutil.copyfile(capture/'claude-ledger.md',self.ledger)
        shutil.copyfile(capture/'owner-answers.chain.tsv',self.chain)
        self.plan.write_text(json.dumps(CHAIN.seed_plan(self.chain.read_text())))
        self.checkpoint=self.root/'checkpoint.json'
        self.echo();self.anchor=CHAIN.checkpoint_head(self.checkpoint)
        self.owner=Owner(json.loads(self.plan.read_text()),self.ledger.read_text,self.chain.read_text,
            expected_head=lambda:CHAIN.checkpoint_head(self.checkpoint),state=self.state)
        self.binding=dict(repo=contract.REPO,pr=7,head='a'*40,product_base='b'*40,
            trusted_base='c'*40,tooling_commit='d'*40,generation='e'*64,host='fixture-host',
            boot_id='12345678-1234-1234-1234-123456789abc',state_identity='f'*64)
        self.value=dict(schema=1,purpose='staged',binding=self.binding,owner_anchor=self.anchor,
            issued_at='2026-11-15T00:00:00Z',expires_at='2026-11-15T01:00:00Z',nonce='1'*64,probe_sha256=None)
        self.now=datetime(2026,11,15,0,2,tzinfo=timezone.utc).timestamp()

    def echo(self):
        plan=json.loads(self.plan.read_text())
        head=CHAIN.verify(self.chain.read_text(),CHAIN.inventory(self.ledger.read_text(),plan))
        CHAIN.record_checkpoint(self.checkpoint,head,'fixture:independent-supervisor-echo')

    def append(self, question, answer='اعتمد', stamp='2026-11-15T00:01:00Z', echo=True):
        item=record(self.ledger,self.chain,self.plan,contract.SUBJECT,question,answer,timestamp=stamp)
        if echo:self.echo()
        return dict(evidence_url=item['reference'],evidence_sha256=hashlib.sha256(item['block'].encode()).hexdigest())

    def approve(self, value=None, **kwargs):
        raw=contract.encoded(contract.proposal(copy.deepcopy(self.value if value is None else value)))
        return raw,self.append(contract.question(raw),**kwargs)

    def approve_telegram(self):
        raw=contract.encoded(self.value);question=contract.question(raw)
        archive=self.state/'owner-telegram';archive.mkdir()
        payload=dict(update_id=100,callback_query=dict(data='ot:'+('2'*32)+':a',
            **{'from':{'id':9}},message=dict(message_id=10,chat=dict(id=9),text=question)))
        retained=contract.encoded(payload);path=archive/'100.json';path.write_bytes(retained);path.chmod(0o600)
        marker=('TELEGRAM update_id=100 message_id=10 from=9 raw_sha256='+contract.digest(retained)+
                ' question_sha256='+contract.digest(question.encode()))
        item=record(self.ledger,self.chain,self.plan,contract.SUBJECT,question,'اعتمد',marker,
                    timestamp='2026-11-15T00:01:00Z')
        self.echo()
        rows=CHAIN.decode(self.chain.read_text())
        (self.state/'owner-approval-mode').write_text('telegram-only\n')
        (self.state/'owner-approval-cutover.json').write_text(json.dumps(dict(rows=14,head=rows[13][3])))
        return raw,dict(evidence_url=item['reference'],evidence_sha256=contract.digest(item['block'].encode()))

    def verify(self, raw, receipt, **kwargs):
        return contract.verify_owner_assent(raw,receipt,self.owner,
            purpose=kwargs.pop('purpose','staged'),current_binding=kwargs.pop('current_binding',self.binding),now=kwargs.pop('now',self.now),**kwargs)
