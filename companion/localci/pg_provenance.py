"""Verify signed package provenance; manifest creation is a separate command."""
from __future__ import annotations
import argparse
from email.parser import Parser
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import urllib.request
from lane_workflow import LaneError

PG_KEY = 'B97B0AFCAA1A47F044F244A07FCC7D46ACCC4CF8'
UBUNTU_KEY = 'F6ECB3762474EDA9D21B7022871920D1991BC93C'
SOURCES = {
 'pgdg': ('https://apt.postgresql.org/pub/repos/apt', 'noble-pgdg', PG_KEY),
 'ubuntu': ('https://archive.ubuntu.com/ubuntu', 'noble', UBUNTU_KEY),
}

def digest(data):
    return hashlib.sha256(data).hexdigest()

def fetch(url):
    return urllib.request.urlopen(url, timeout=60).read()

def signed_index(base, suite, keyring, fingerprint, directory):
    prefix = base + '/dists/' + suite + '/'
    incoming = directory / 'InRelease'
    incoming.write_bytes(fetch(prefix + 'InRelease'))
    release = directory / 'Release'
    result = subprocess.run(['gpgv', '--status-fd', '1', '--keyring', str(keyring),
                             '--output', str(release), str(incoming)], capture_output=True, text=True)
    if result.returncode or not any(line.split()[1:3] == ['VALIDSIG', fingerprint]
                                   for line in result.stdout.splitlines()):
        raise LaneError('signed index verification failed: ' + result.stderr)
    control = Parser().parsestr(release.read_text())
    if control.get('Codename') != suite:
        raise LaneError('signed index has the wrong distribution')
    index = 'main/binary-amd64/Packages.gz'
    matches = [row.split() for row in control.get('SHA256', '').splitlines()
               if row.split() and row.split()[-1] == index]
    if len(matches) != 1:
        raise LaneError('signed index has no unique Packages digest')
    sha, size, _ = matches[0]
    packed = fetch(prefix + index)
    if digest(packed) != sha or len(packed) != int(size):
        raise LaneError('Packages digest/size mismatch')
    (directory / 'Packages.gz').write_bytes(packed)
    return [Parser().parsestr(block) for block in gzip.decompress(packed).decode().split('\n\n') if block.strip()]

def validate_manifest(manifest, expected):
    if not isinstance(manifest, dict):
        raise LaneError('invalid provenance manifest')
    if manifest.get('schema') != 'localci-pg-provenance/v1' or manifest.get('version') != expected:
        raise LaneError('missing or mismatched PostgreSQL provenance manifest')
    entries = manifest.get('packages', [])
    if not isinstance(entries, list) or any(not isinstance(e, dict) for e in entries):
        raise LaneError('invalid provenance packages')
    wanted = {'postgresql-18', 'postgresql-client-18', 'libpq5', 'liburing2'}
    if {e.get('package') for e in entries} != wanted or len(entries) != 4:
        raise LaneError('incomplete provenance packages')
    for entry in entries:
        source = 'ubuntu' if entry['package'] == 'liburing2' else 'pgdg'
        version = '2.5-1build1' if source == 'ubuntu' else expected
        if (entry.get('source') != source or entry.get('key_fingerprint') != SOURCES[source][2]
                or entry.get('version') != version):
            raise LaneError('package provenance source/version/key mismatch')
        path = Path(entry['deb'])
        data = path.read_bytes()
        if len(data) != entry['size'] or digest(data) != entry['sha256']:
            raise LaneError('deb bytes differ from manifest')
    return manifest

def verify_evidence(manifest):
    """Reverify retained signatures/index/debs offline; no trust in boolean flags."""
    with tempfile.TemporaryDirectory(prefix='localci-provenance-check-') as temp:
        for source, (base, suite, fingerprint) in SOURCES.items():
            evidence = Path(manifest['evidence']) / source
            out = Path(temp) / source
            result = subprocess.run(['gpgv','--status-fd','1','--keyring', str(evidence/'keyring.gpg'),
                                     '--output',str(out),str(evidence/'InRelease')],capture_output=True,text=True)
            if result.returncode or not any(x.split()[1:3] == ['VALIDSIG',fingerprint] for x in result.stdout.splitlines()):
                raise LaneError('retained signature verification failed')
            release = Parser().parsestr(out.read_text())
            if release.get('Codename') != suite:
                raise LaneError('retained signed index has wrong distribution')
            rows = [x.split() for x in release.get('SHA256','').splitlines() if x.split() and x.split()[-1]=='main/binary-amd64/Packages.gz']
            data = (evidence/'Packages.gz').read_bytes()
            if len(rows)!=1 or digest(data)!=rows[0][0] or len(data)!=int(rows[0][1]):
                raise LaneError('retained Packages signature chain mismatch')
            packages = [Parser().parsestr(b) for b in gzip.decompress(data).decode().split('\n\n') if b.strip()]
            for entry in manifest['packages']:
                if entry['source'] != source:
                    continue
                matching = [p for p in packages if p['Package']==entry['package'] and p['Version']==entry['version'] and p['Architecture']=='amd64']
                if len(matching)!=1 or matching[0]['SHA256']!=entry['sha256'] or int(matching[0]['Size'])!=entry['size']:
                    raise LaneError('deb is absent from signed Packages')

def activate(expected, path=None):
    keys=('LOCALCI_PG_EXTRACT_ROOT','LD_LIBRARY_PATH','PATH')
    before={key:os.environ.get(key) for key in keys}
    try:
        return _activate(expected,path)
    except (LaneError, KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        for key,value in before.items():
            if value is None:
                os.environ.pop(key,None)
            else:
                os.environ[key]=value
        raise LaneError('PostgreSQL provenance unavailable: '+str(exc)) from exc


def _activate(expected, path=None):
    import pgcluster
    path = path or Path(os.environ.get('LOCALCI_PG_MANIFEST', str(Path.home()/'sdk/pg18-root-r3/provenance.json')))
    manifest = validate_manifest(json.loads(Path(path).read_text()), expected)
    verify_evidence(manifest)
    root = Path(manifest['extraction_root']).resolve(strict=True)
    # Match the extraction byte-for-byte to the verified deb payloads.
    with tempfile.TemporaryDirectory(prefix='localci-pg-payload-') as temp:
        for entry in manifest['packages']:
            subprocess.run(['dpkg-deb','-x',entry['deb'],temp],check=True,capture_output=True)
        for source in Path(temp).rglob('*'):
            if source.is_file():
                target = root/source.relative_to(temp)
                if not target.is_file() or digest(target.read_bytes())!=digest(source.read_bytes()):
                    raise LaneError('extraction differs from verified deb: '+str(target))
    os.environ['LOCALCI_PG_EXTRACT_ROOT'] = str(root)
    os.environ['PATH'] = str(root/'usr/lib/postgresql/18/bin') + os.pathsep + os.environ['PATH']
    os.environ['LD_LIBRARY_PATH'] = str(root/'usr/lib/x86_64-linux-gnu')
    try:
        return validate_tools(root, expected)
    except Exception:
        os.environ.pop('LOCALCI_PG_EXTRACT_ROOT', None)
        os.environ.pop('LD_LIBRARY_PATH', None)
        raise


def validate_tools(root, expected):
    import pgcluster
    for name in ('initdb','pg_ctl','postgres','psql'):
        resolved = Path(pgcluster.find_pg_tool(name,18)).resolve(strict=True)
        if not resolved.is_relative_to(root):
            raise LaneError('resolved PostgreSQL tool escapes extraction root')
        version = subprocess.run([str(resolved),'--version'],capture_output=True,text=True,check=True).stdout
        if expected not in version:
            raise LaneError('resolved PostgreSQL tool does not report workflow pin')
    return expected

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--debs',type=Path,required=True)
    parser.add_argument('--pg-keyring',type=Path,required=True)
    parser.add_argument('--ubuntu-keyring',type=Path,default=Path('/usr/share/keyrings/ubuntu-archive-keyring.gpg'))
    parser.add_argument('--version',default='18.6-1.pgdg24.04+2')
    args=parser.parse_args()
    root=args.root.resolve(strict=True)
    evidence=Path(tempfile.mkdtemp(prefix='provenance-evidence-',dir=root))
    packages=[]
    for source,(base,suite,fingerprint) in SOURCES.items():
        directory=evidence/source
        directory.mkdir()
        keyring=args.pg_keyring if source=='pgdg' else args.ubuntu_keyring
        (directory/'keyring.gpg').write_bytes(keyring.read_bytes())
        names=['liburing2'] if source=='ubuntu' else ['libpq5','postgresql-client-18','postgresql-18']
        index=signed_index(base,suite,keyring,fingerprint,directory)
        if source=='pgdg' and any(not any(p['Package']==name and p['Version']==args.version and p['Architecture']=='amd64' for p in index) for name in names):
            directory.rename(evidence/'pgdg-live-unmatched')
            directory.mkdir()
            (directory/'keyring.gpg').write_bytes(keyring.read_bytes())
            base='https://apt-archive.postgresql.org/pub/repos/apt'
            index=signed_index(base,suite,keyring,fingerprint,directory)
        for name in names:
            version='2.5-1build1' if source=='ubuntu' else args.version
            candidates=[p for p in index if p['Package']==name and p['Version']==version and p['Architecture']=='amd64']
            if len(candidates)!=1:
                raise LaneError('pinned package absent from signed index: '+name)
            package=candidates[0]
            deb=args.debs/Path(package['Filename']).name
            data=deb.read_bytes()
            actual=subprocess.run(['dpkg-deb','-f',str(deb),'Package','Version'],capture_output=True,text=True,check=True).stdout
            fields=Parser().parsestr(actual)
            if fields['Package']!=name or fields['Version']!=version or len(data)!=int(package['Size']) or digest(data)!=package['SHA256']:
                raise LaneError('deb metadata/digest mismatch')
            packages.append(dict(package=name,version=version,size=len(data),sha256=digest(data),source=source,
                                 key_fingerprint=fingerprint,index_url=base+'/dists/'+suite+'/',deb=str(deb.resolve())))
    manifest=dict(schema='localci-pg-provenance/v1',version=args.version,extraction_root=str(root),evidence=str(evidence),packages=packages)
    validate_manifest(manifest,args.version)
    verify_evidence(manifest)
    destination=root/'provenance.json'
    temporary=root/'provenance.json.tmp'
    temporary.write_text(json.dumps(manifest,indent=2)+'\n')
    temporary.replace(destination)
    print(destination)

if __name__=='__main__':
    main()
