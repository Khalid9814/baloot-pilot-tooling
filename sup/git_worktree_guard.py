"""Filesystem-first host boundary; Git plumbing below never recurses into submodules."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import os
from pathlib import Path
import subprocess


def worktree(cwd=None, explicit=None):
    if explicit:
        return Path(explicit).resolve(strict=True)
    here = Path(cwd or os.getcwd()).resolve(strict=True)
    for root in (here, *here.parents):
        dotgit = root / '.git'
        # Managed sandboxes create empty read-only .git placeholders. Git itself
        # does not recognize those as repositories; do not scan their parents.
        if dotgit.is_file() or dotgit.is_symlink() or (dotgit.is_dir() and
                (os.path.lexists(dotgit / 'HEAD') or os.path.lexists(dotgit / 'config'))):
            return root
    return None


def refuse_nested(root):
    if root is None:
        return
    def failed(error):
        raise ValueError('cannot inspect worktree: ' + str(error))
    for parent, dirs, files in os.walk(root, followlinks=False, onerror=failed):
        if Path(parent) == root:
            if '.git' in dirs:
                dirs.remove('.git')
        elif '.git' in dirs or '.git' in files:
            raise ValueError('nested .git refused: ' + str(Path(parent) / '.git'))


def refuse_gitlinks(prefix, safe, env, root):
    if root is None:
        return
    # ls-files --stage reads the index without visiting worktree contents or
    # invoking filters; ls-tree reads objects and never enters a submodule.
    for args in (['ls-files', '--stage', '-z', '--', ':/'], ['ls-tree', '--full-tree', '-r', '-z', 'HEAD']):
        p = subprocess.run(['/usr/bin/git', *prefix, *safe, *args], env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if p.returncode:
            if args[0] == 'ls-tree':
                unborn = subprocess.run(['/usr/bin/git', *prefix, *safe, 'symbolic-ref', '-q', 'HEAD'],
                                        env=env, capture_output=True)
                missing = subprocess.run(['/usr/bin/git', *prefix, *safe, 'show-ref', '--verify', '--quiet', unborn.stdout.decode().strip()],
                                         env=env, capture_output=True) if unborn.returncode == 0 else None
                if missing is not None and missing.returncode == 1:
                    continue
            raise ValueError('cannot inspect repository index/HEAD')
        if any(row.startswith(b'160000 ') for row in p.stdout.split(b'\0')):
            raise ValueError('mode 160000 gitlink refused')
