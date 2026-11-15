"""Normalize qualified code/runtime aliases; never resolve alert descendants."""
from pathlib import Path


def absolute(value):
    path=Path(value)
    if '..' in path.parts:raise ValueError('notification path contains parent traversal')
    return path if path.is_absolute() else Path.cwd()/path


def pilot_root(value):
    path=absolute(value);resolved=path.resolve()
    qualified=Path(__file__).resolve().parents[2]
    if path!=resolved and resolved!=qualified:
        raise ValueError('notification code alias differs from qualified root')
    return resolved


def state_root(pilot):
    pilot=pilot_root(pilot);state=pilot/'baloot-state'
    if not state.is_symlink():return state
    # Worker generations declare exactly one canonical runtime alias. Reuse
    # the existing independently bound pointer/inventory verifier, not an env
    # value or an arbitrary resolved path as authorization.
    generation=pilot.parent;store=generation.parent
    if store.name!='.ap3-generations' or store.parent.name!='codex-tasks':
        raise ValueError('unapproved notification state alias')
    root=store.parent.parent;expected=root/'baloot-autopilot3/baloot-state'
    from code_generation import pinned
    if state.readlink()!=expected or pinned(root)!=generation:
        raise ValueError('notification runtime alias differs from custody')
    target=(root/'baloot-autopilot3').resolve(strict=True)/'baloot-state'
    if any(p.is_symlink() for p in (target,*target.parents)):
        raise ValueError('notification runtime target contains an unapproved alias')
    return target


def watchdog_directory(value):
    path=absolute(value)
    if path.name!='watchdog' or path.parent.name!='baloot-state':
        raise ValueError('notification watchdog directory identity differs')
    directory=state_root(path.parent.parent)/'watchdog'
    if any(p.is_symlink() for p in (directory,*directory.parents)):
        raise ValueError('symlink below notification runtime root')
    return directory


def source_path(value,alias,pilot):
    path=absolute(value)
    for prefix in (absolute(alias)/'baloot-state',pilot/'baloot-state'):
        if path.is_relative_to(prefix):
            # Preserve the leaf and every descendant component for the regular
            # no-follow read; only the independently approved prefix changes.
            return state_root(pilot)/path.relative_to(prefix)
    return path
