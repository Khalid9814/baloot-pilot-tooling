"""Code-content retry identity, never a qualification or caller authority token."""
from pathlib import Path
import stat
from .contract import encoded,sha


def current():
    # Resolve from installed supervisor code, never provider/state/candidate paths.
    root=Path(__file__).resolve().parents[2]
    files={}
    def visit(directory,packages=False):
        for path in sorted(directory.iterdir()):
            if path.name in ('tests','__pycache__'):continue
            mode=path.lstat().st_mode
            if stat.S_ISLNK(mode):
                # Only source members and Python package roots participate.
                if path.suffix in ('.py','.sh') or (packages and not path.suffix):
                    raise ValueError('symlinked scope tooling source: '+str(path))
                continue
            if stat.S_ISDIR(mode):
                if packages and (path/'__init__.py').exists():visit(path,True)
                continue
            if path.suffix not in ('.py','.sh'):continue
            if not stat.S_ISREG(mode):raise ValueError('nonregular scope tooling source: '+str(path))
            files[path.relative_to(root).as_posix()]=dict(sha256=sha(path.read_bytes()),executable=bool(mode&0o111))
    visit(root)
    supervisor=root/'sup'
    if supervisor.is_symlink() or not supervisor.is_dir():raise ValueError('invalid scope tooling source root')
    visit(supervisor,True)
    if 'sup/plan_scope.py' not in files or 'sup/plan_records.py' not in files:
        raise ValueError('scope tooling source closure incomplete')
    return sha(encoded(files))
