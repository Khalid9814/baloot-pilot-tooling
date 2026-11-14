"""Exact setup-produced Flutter bytes; paths alone never authorize inputs."""
import hashlib,json,os,stat,subprocess,sys
from pathlib import Path
# Flutter pub get's native plugin metadata and generated native integration files.
OUTPUTS=tuple('apps/mobile/'+p for p in (
 '.flutter-plugins-dependencies','ios/Flutter/Generated.xcconfig','ios/Flutter/flutter_export_environment.sh',
 'ios/Flutter/ephemeral/Flutter-Generated.xcconfig','ios/Flutter/ephemeral/flutter_export_environment.sh',
 'ios/Runner/GeneratedPluginRegistrant.h','ios/Runner/GeneratedPluginRegistrant.m',
 'macos/Flutter/GeneratedPluginRegistrant.swift','macos/Flutter/ephemeral/Flutter-Generated.xcconfig',
 'macos/Flutter/ephemeral/flutter_export_environment.sh','linux/flutter/generated_plugin_registrant.cc',
 'linux/flutter/generated_plugin_registrant.h','linux/flutter/generated_plugins.cmake',
 'windows/flutter/generated_plugin_registrant.cc','windows/flutter/generated_plugin_registrant.h',
 'windows/flutter/generated_plugins.cmake'))
def digest(path,repo):
    if any(p.is_symlink() for p in [path,*path.parents] if p==repo or repo in p.parents):raise ValueError('symlinked Flutter generated output')
    st=path.lstat()
    if not stat.S_ISREG(st.st_mode):raise ValueError('nonregular Flutter output')
    return dict(sha256=hashlib.sha256(path.read_bytes()).hexdigest(),mode=stat.S_IMODE(st.st_mode))
def identity(repo):return subprocess.check_output(['git','rev-parse','HEAD'],cwd=repo,text=True).strip()
def inputs(repo):
    return {name:digest(repo/name,repo) for name in ('apps/mobile/pubspec.yaml','apps/mobile/pubspec.lock') if (repo/name).exists()}
def publish(repo,path):
    repo=Path(repo).resolve();path=Path(path)
    if path.resolve().is_relative_to(repo):raise ValueError('Flutter receipt must be outside checkout')
    rows={name:digest(repo/name,repo) for name in OUTPUTS if (repo/name).exists() or (repo/name).is_symlink()}
    path.write_text(json.dumps(dict(schema=1,repo=str(repo),head=identity(repo),inputs=inputs(repo),outputs=rows),sort_keys=True)+'\n')
def validate(repo):
    path=os.environ.get('BALOOT_FLUTTER_OUTPUTS')
    if not path:return set()
    repo=Path(repo).resolve();p=Path(path)
    if p.is_symlink() or p.resolve().is_relative_to(repo):raise ValueError('untrusted Flutter receipt location')
    value=json.loads(p.read_text())
    if value.get('schema')!=1 or value.get('repo')!=str(repo) or value.get('inputs')!=inputs(repo):raise ValueError('Flutter setup identity changed')
    rows=value.get('outputs')
    if not isinstance(rows,dict) or set(rows)-set(OUTPUTS):raise ValueError('unknown generated Flutter output')
    for name,row in rows.items():
        if digest(repo/name,repo)!=row:raise ValueError('generated Flutter bytes changed: '+name)
    return set(rows)
if __name__=='__main__':publish(Path(sys.argv[1]),Path(sys.argv[2]))
