"""Same packet verifier on sealed directory bytes for live and snapshot replay."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json,re,tempfile
from pathlib import Path
from contextlib import contextmanager

@contextmanager
def sealed_directory(provider,directory):
    directory=Path(directory);key='agreement-inventory:'+str(directory)
    if hasattr(provider,'agreement_inventory'):names=provider.agreement_inventory(directory)
    else:
        if directory.is_symlink():raise ValueError('symlink agreement directory')
        paths=sorted(directory.rglob('*'))
        if any(p.is_symlink() for p in paths):raise ValueError('symlink agreement input')
        names=[str(p.relative_to(directory)) for p in paths if p.is_file()]
        provider.inputs[key]=json.dumps(names).encode()
    with tempfile.TemporaryDirectory(prefix='agreement-replay-') as tmp:
        root=Path(tmp)
        for name in names:
            path=Path(name)
            if path.is_absolute() or '..' in path.parts or str(path)!=name:raise ValueError('escaping agreement snapshot')
            raw=provider.file(directory/path)
            if hasattr(provider,'inputs'):provider.inputs[str(directory/path)]=raw
            target=root/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(raw)
        yield root

def check(provider,s,packet,base):
    from packet_agreement import check as verify
    from plan_surface import verified_surface
    from agreement_debate import AuthorityContext
    authority=AuthorityContext(s,base,provider.owner)
    directory=provider.agreement_directory()/s['slice_id']
    def comment(n):return provider.api('issues/comments/'+str(n))
    def owner(source):return provider.owner.block(source)
    def primary(source,sha256=None):
        from agreement_sources import ADMIN_SOURCE,ADMIN_DEFAULTS
        if source.startswith('tasks:'):return provider.task_document(source,sha256)
        if source==ADMIN_SOURCE:return ADMIN_DEFAULTS
        if source.startswith('repo:'):
            path=source[5:]
            from packet_scope import EXACT_PATH
            if not EXACT_PATH.fullmatch(path) or '..' in Path(path).parts:raise ValueError('invalid primary path')
            result=provider.git('show',base+':'+path)
            if result.returncode:raise ValueError('primary evidence missing')
            return result.stdout
        if source.startswith('https://github.com/'):
            from agreement_sources import artifact_source
            def blob(commit,path):
                result=provider.git('show',commit+':'+path)
                if result.returncode:raise ValueError('primary artifact missing at cited commit')
                return result.stdout
            return artifact_source(source,blob,comment)
        return owner(source)
    from agreement_producer_parts.task_context import VerifiedPrimary
    primary=VerifiedPrimary(primary,provider,s['slice_id'],base)
    candidate=None
    if s.get('packet_state')=='EXISTING':
        ref=re.fullmatch(r'#1527 c([0-9]+)',s.get('packet_ref') or '')
        if not ref:raise ValueError('exact candidate reference required')
        candidate=lambda:primary(f'https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-{ref[1]}')
    from packet_agreement import MissingAgreementArtifact
    try:
        with sealed_directory(provider,directory) as saved:
            authority.validate_scope(saved)
            raw=provider.file(packet);installed=saved/'installed-packet.md';installed.write_bytes(raw)
            return verify(saved,s['slice_id'],installed,base,comment,owner,require_candidate=s.get('packet_state')!='TO_WRITE' or bool(s.get('packet_source')),primary_source=primary,slice_intent=None if s.get("legacy_agreement") else s,candidate_source=candidate,surface_check=lambda cfg:verified_surface(provider,cfg),owner=provider.owner)
    except MissingAgreementArtifact as error:
        error.source_artifact=s['slice_id']+'/'+error.artifact.relative_to(saved).as_posix()
        raise
