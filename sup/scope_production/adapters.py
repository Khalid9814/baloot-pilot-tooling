"""Scope effects use only the qualified boundary; test injection is Python-only."""
import json
from pathlib import Path
import uuid
from isolate_parts import scope_runner
from .contract import encoded,sha
from .proofs import capture,consume


class NotStarted(ValueError):
    """Raised only by supervisor checks before invoking any launch effect."""


class AdmissionWait(ValueError):
    """Code-owned pre-invoke guard result; never constructed from model JSON."""
    def __init__(self,error):
        super().__init__(str(error));self.cause=error.cause;self.next_due=error.next_due


class Models:
    def __init__(self, *, state, provider, codex_model='gpt-6-luna', claude_model='sonnet', proof_catalog=None, reservation_fd=None, admission_root=None, allow_new=True):
        self.state=Path(state);self.provider=provider;self.reservation_fd=reservation_fd;self.allow_new=allow_new
        self.models=dict(Codex=codex_model,Claude=claude_model)
        self.admission_root=Path(admission_root) if admission_root is not None else Path(__file__).resolve().parents[2]
        from .generation import current
        self.generation=current()
        self.catalog=None
        if proof_catalog is not None:
            value=json.loads(provider.file(Path(proof_catalog)))
            if value.get('version')!=1 or value.get('kind')!='SCOPE_PROOF_CATALOG' or not isinstance(value.get('proofs'),list) or len(value['proofs'])!=4:
                raise ValueError('scope catalog requires four independently proven phase receipts')
            self.catalog=[consume(provider,ref) for ref in value['proofs']]

    def prepare(self,agent,stage,subject):
        from .authority import phase,current_base
        phase(self.provider,stage,subject)
        source=subject['proposal'] if stage.startswith('review-') else subject
        current_base(self.provider,source['base'])
        if self.catalog is not None:
            matches=[r for r in self.catalog if r['envelope']['request']==subject and r['envelope']['agent']==agent and
                     r['envelope']['model']==self.models[agent] and r['envelope']['stage']==stage]
            if len(matches)!=1:raise ValueError('scope catalog has no unique exact phase proof; no model fallback')
            return encoded(matches[0]['envelope'])
        from .admission import capacity,lease
        if self.reservation_fd is None:raise ValueError('live scope models require an owned remedy reservation')
        source=subject['proposal'] if stage.startswith('review-') else subject
        sid=source['slice_id']
        with lease(self.state,sid,self.reservation_fd):
            capacity(self.admission_root,self.state,sid)
        base=subject['proposal']['base'] if stage.startswith('review-') else subject['base']
        value=dict(version=1,kind='SCOPED_ANALYSIS',nonce=uuid.uuid4().hex,base=base,
                   agent=agent,model=self.models[agent],stage=stage,request=subject)
        raw=encoded(value)
        from isolate_parts.scope_contract import request
        request(raw,sha(raw),base=base,agent=agent,model=self.models[agent])
        return raw

    def prerequisites(self):
        if self.catalog is not None:return
        path=self.state/'isolation-mode'
        if path.is_symlink() or not path.is_file():raise NotStarted('isolation-mode unavailable; model not invoked')
        if path.read_text().strip() not in ('off','shadow','enforce'):
            raise NotStarted('isolation-mode invalid; model not invoked')

    def consume(self,ref,raw):
        from .authority import phase
        value=json.loads(raw);phase(self.provider,value['stage'],value['request'])
        result=consume(self.provider,ref,raw=raw)
        phase(self.provider,value['stage'],value['request'])
        return result

    def execute(self,raw,lock_fd):
        from .authority import phase,current_base
        value=json.loads(raw);phase(self.provider,value['stage'],value['request'])
        current_base(self.provider,value['base'])
        if self.catalog is not None:
            matches=[r for r in self.catalog if encoded(r['envelope'])==raw]
            if len(matches)!=1:raise ValueError('scope replay proof absent; no model fallback')
            return self.consume(matches[0]['proof'],raw)
        # Authority/proof reads above can outlive the governor observation from
        # prepare. Re-admit immediately before the sole external launch seam.
        from .admission import capacity,lease
        if self.reservation_fd is None:raise NotStarted('owned remedy reservation unavailable before launch')
        source=value['request']['proposal'] if value['stage'].startswith('review-') else value['request']
        from .phases import Deferred
        try:
            with lease(self.state,source['slice_id'],self.reservation_fd):
                capacity(self.admission_root,self.state,source['slice_id'])
                current_base(self.provider,value['base'])
        except Deferred as error:
            # This branch is lexically before invoke. An exception from invoke
            # or proof capture/consumption cannot manufacture a free wait.
            raise AdmissionWait(error) from error
        # lease leaves an inherited parent's open description locked on exit.
        reply=scope_runner.invoke(raw,state=self.state,base=value['base'],agent=value['agent'],
                                  model=value['model'],lock_fds=(lock_fd,self.reservation_fd))
        evidence=self.state/'isolation'/reply['isolation']['run_id']
        ref=capture(self.state,evidence,raw)
        return dict(self.consume(ref,raw),diagnostic_archive=reply.get('attempt'))

    def recover(self,raw):
        """No filesystem proof substitutes for full verification of the exact nonce."""
        from .authority import phase,current_base
        value=json.loads(raw);phase(self.provider,value['stage'],value['request'])
        current_base(self.provider,value['base'])
        matches=[]; directory=self.state/'isolation'
        if directory.is_symlink():raise ValueError('symlinked isolation evidence root')
        for evidence in sorted(directory.glob('*')):
            source=evidence/'analysis-request.json'
            if evidence.is_symlink() or source.is_symlink():continue
            if not source.is_file() or source.stat().st_size!=len(raw) or source.read_bytes()!=raw:continue
            try:ref=capture(self.state,evidence,raw)
            except (OSError,ValueError,KeyError,TypeError):continue  # incomplete evidence is unknown, never accepted
            matches.append(self.consume(ref,raw))
        if len(matches)>1:raise ValueError('same scoped invocation has multiple complete proofs')
        return matches[0] if matches else None
