"""Physical shipped inventory and exact sealed-vendor/transport exemptions."""
import hashlib
import json
import os
from pathlib import Path
import stat
import sys

SUP=Path(__file__).resolve().parents[1]
if str(SUP) not in sys.path:sys.path.insert(0,str(SUP))
from code_generation import pilot_runtime_member,COMPANION_RUNTIME,COMPANION_OUTPUT_DIRS

WORKER_CERTIFICATE_ORIGIN='4610ffbe380e3b986b96721abce8f3f30c0216f9'
WORKER_CERTIFICATE_SHA256='0738b43db26ce5e9b88469cb2d4e1ecfd82f2cf0b0717959c6a42e5549fb00dd'
VENDOR_TRANSITION_ORIGIN='c58ef4f0e47e44b8aa11c710df8706de70923bfb'
# 4610ffbe first adds sup/cmdlink/extraction.json and is not an ancestor of
# 4256335; the SHA-256 above pins the certificate bytes.


def shipped_names(root,tracked=(),runtime=pilot_runtime_member):
    if not stat.S_ISDIR(root.lstat().st_mode):raise ValueError('inventory root must be a real directory')
    names={name for name in tracked if name!='.git' and not runtime(name)}
    def failed(error):raise error
    for directory,dirs,files in os.walk(root,onerror=failed,followlinks=False):
        for name in sorted(dirs+files):
            path=Path(directory)/name;relative=path.relative_to(root).as_posix()
            if relative=='.git' or runtime(relative):
                if name in dirs:dirs.remove(name)
                continue
            mode=path.lstat().st_mode
            if name in dirs and stat.S_ISDIR(mode):continue
            if name in dirs:dirs.remove(name)
            names.add(relative)
    return sorted(names)


def safe_name(name):
    if not isinstance(name,str):return False
    path=Path(name)
    return name==path.as_posix() and bool(path.parts) and not path.is_absolute() and '..' not in path.parts


def row(raw,path):
    return dict(sha256=hashlib.sha256(raw).hexdigest(),executable=bool(path.lstat().st_mode&0o111))


def vendor_seal(root,repository,base,git,read,*,transition_base=None):
    companion=root/'companion'
    if not companion.exists() and not companion.is_symlink():return None
    raw=read(root,'companion/manifest.json')
    if raw is None:raise ValueError('missing sealed vendor manifest')
    origin = VENDOR_TRANSITION_ORIGIN if base == transition_base else base
    trusted=git(repository,'show',origin+':companion/manifest.json')
    if raw!=trusted:raise ValueError('vendor manifest differs from trusted base; provenance migration requires separate approval')
    manifest=json.loads(raw)
    if not isinstance(manifest,dict) or manifest.get('schema')!=1 or not isinstance(manifest.get('files'),dict):
        raise ValueError('malformed sealed vendor manifest')
    for name,expected in manifest['files'].items():
        if not safe_name(name) or name=='manifest.json':raise ValueError('unsafe vendor member')
        content=read(root,'companion/'+name)
        if content is None or row(content,companion/name)!=expected:
            raise ValueError('sealed vendor member differs: '+name)
    return manifest['files']


def tools_runtime(name):
    return any(name==p or name.startswith(p+'/') for p in (*COMPANION_RUNTIME,*COMPANION_OUTPUT_DIRS))


def size_revision_head(raw,original):
    """Validate a reviewed output chain and return its only additional digest."""
    data=json.loads(raw)
    if not isinstance(data,dict) or set(data)!={'version','revisions'} or data['version']!=1 or not isinstance(data['revisions'],list):
        raise ValueError('malformed trusted size revisions')
    current=original;parent=None;seen=set()
    for item in data['revisions']:
        if not isinstance(item,dict) or set(item)!={'id','target','from_sha256','to_sha256','reason','parent_row'}:
            raise ValueError('malformed trusted size revision row')
        ident=item['id'];to=item['to_sha256']
        if (not isinstance(ident,str) or not ident or ident in seen or
                item['target']!='sknana-tools/cmdlink.sh' or item['from_sha256']!=current or
                not isinstance(to,str) or len(to)!=64 or any(c not in '0123456789abcdef' for c in to) or
                not isinstance(item['reason'],str) or not item['reason'].strip() or
                item['parent_row']!=parent):
            raise ValueError('invalid trusted size revision chain')
        seen.add(ident);parent=ident;current=to
    return current if parent is not None else None


def check_tools(root,tools,repository,base,git,read,sealed,count,byte_limit,*,transition_base=None,
                trusted_base=None):
    """Only sealed vendor bytes and two current first-party overrides may ship."""
    if sealed is None:raise ValueError('tools inventory requires the sealed vendor manifest')
    overrides={'sknana-tools/cmdlink.sh':'sup/cmdlink-worker.sh',
               'devtools/gate_speed.py':'sup/tests/companion_gate_speed.py'}
    expected=dict(sealed);generated=None
    for target,source in overrides.items():
        path=root/source
        if not path.is_file():continue
        raw=read(root,source)
        if target=='sknana-tools/cmdlink.sh':
            from cmdlink.source import read_cmdlink
            raw=read_cmdlink(path).encode()
        expected[target]=row(raw,path)
        if target=='sknana-tools/cmdlink.sh':
            # The oversized standalone distribution is exact historical output,
            # reconstructed from current bounded source, never a wildcard waiver.
            certificate_origin=(WORKER_CERTIFICATE_ORIGIN
                               if base==transition_base else base)
            certificate_raw=git(repository,'show',certificate_origin+':sup/cmdlink/extraction.json')
            if (base==transition_base and
                    hashlib.sha256(certificate_raw).hexdigest()!=WORKER_CERTIFICATE_SHA256):
                raise ValueError('worker certificate provenance bytes changed')
            certificate=json.loads(certificate_raw)
            original=git(repository,'cat-file','blob',certificate['parent_blob'])
            original_sha=hashlib.sha256(original).hexdigest()
            if original_sha!=certificate['parent_sha256']:
                raise ValueError('trusted standalone certificate differs')
            output_sha=hashlib.sha256(raw).hexdigest()
            head=None
            # Historical output is fully authorized by the original certificate.
            # Older trusted bases need not contain the later revisions record.
            if output_sha!=original_sha:
                revision_path='sup/checks/size-revisions.json'
                revision_base = trusted_base or base
                entries=git(repository,'ls-tree','-z',revision_base,'--',revision_path)
                if entries:
                    entry=entries.rstrip(b'\0').split(b'\t',1)
                    if len(entry)!=2 or entry[1].decode()!=revision_path:
                        raise ValueError('generated cmdlink differs from trusted standalone exception')
                    mode,kind,blob=entry[0].decode().split()
                    if kind!='blob' or mode not in {'100644','100755'}:
                        raise ValueError('trusted size revisions path is not a regular file')
                    revisions=git(repository,'show',revision_base+':'+revision_path)
                    head=size_revision_head(revisions,original_sha)
            if output_sha not in {original_sha,head}:
                raise ValueError('generated cmdlink differs from trusted standalone exception')
            accepted=original if output_sha==original_sha else raw
            generated=dict(path=target,count=count(accepted),bytes=len(accepted),sha256=hashlib.sha256(accepted).hexdigest())
        elif count(raw)>600 or len(raw)>byte_limit:
            raise ValueError('first-party override exceeds source bounds: '+target)
    names=shipped_names(tools,runtime=tools_runtime)
    if set(names)!=set(expected):
        raise ValueError('shipped tools inventory differs: '+repr(sorted(set(names)^set(expected))[:20]))
    for name in names:
        content=read(tools,name)
        if content is None or row(content,tools/name)!=expected[name]:
            raise ValueError('shipped tools bytes differ: '+name)
    return generated
