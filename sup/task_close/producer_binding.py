"""Local observation of the ACTUAL Task controller's held source directory.

The environment names a descriptor, never a root or proof. This module neither
selects an authorized actor nor grants GO. Callers must pass the canonical Task
or exact claim controller. Remote JSON is not server-side source authority.
"""
import errno
import fcntl
import math
import os
from pathlib import Path
import re
import stat

import psutil
from . import source_profile


class Held(ValueError):
    """The actual local controller/source binding cannot be established."""


def _binding(value):
    fields={'schema','scope','actor','source_fd','source_directory','source_profile_schema','source_profile_digest'}
    if (not isinstance(value,dict) or set(value)!=fields or
            value['schema']!='task-local-producer-binding/v1' or value['scope']!='local-only' or
            value['source_profile_schema']!=source_profile.SCHEMA or
            not isinstance(value['source_profile_digest'],str) or
            re.fullmatch('[0-9a-f]{64}',value['source_profile_digest']) is None):
        raise Held('complete exact local producer binding required')


def _actor(saved, *, ancestor=True):
    if (not isinstance(saved, dict) or type(saved.get('pid')) is not int or saved['pid'] <= 0 or
            not isinstance(saved.get('boot'), str) or
            type(saved.get('created')) not in (int, float) or not math.isfinite(saved['created'])):
        raise Held('exact local controller identity required')
    boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    process = psutil.Process(saved['pid'])
    if saved['boot'] != boot or process.create_time() != saved['created']:
        raise Held('local controller PID/boot/start changed')
    if process.status() in (psutil.STATUS_ZOMBIE, psutil.STATUS_DEAD):
        raise Held('local controller is not alive')
    uid = os.getuid()
    if any(value != uid for value in process.uids()) or os.geteuid() != uid:
        raise Held('local controller UID differs')
    ancestors = {os.getpid(), *(p.pid for p in psutil.Process().parents())}
    if ancestor and saved['pid'] not in ancestors:
        raise Held('local controller is not the actual invoking ancestor')
    return dict(pid=saved['pid'], boot=boot, created=process.create_time(), uid=uid)


def _own_root():
    root = source_profile._root()
    expected = root / 'sup/task_close/producer_binding.py'
    if Path(__file__).resolve(strict=True) != expected:
        raise Held('controller observer and source verifier roots differ')
    if Path(source_profile.__file__).resolve(strict=True) != root / 'sup/task_close/source_profile.py':
        raise Held('foreign source profile module')
    st = root.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise Held('controller code root is not an owned physical directory')
    return root, (st.st_dev, st.st_ino)


def _locator():
    value = os.environ.get('TASK_PRODUCER_SOURCE_FD', '')
    if not re.fullmatch(r'[0-9]{1,9}', value) or int(value) < 3:
        raise Held('original controller source descriptor is unsupported or missing')
    return int(value)


def _descriptor(actor, number, directory):
    """Inspect kernel state; never flock, duplicate, close, or unlock actor FD."""
    base = Path('/proc') / str(actor['pid'])
    st = (base / 'fd' / str(number)).stat()
    if not stat.S_ISDIR(st.st_mode) or (st.st_dev, st.st_ino) != directory:
        raise Held('controller source descriptor points to another code directory')
    with (base / 'fdinfo' / str(number)).open('rb') as stream:
        raw = stream.read(16385)
    if len(raw) > 16384:
        raise Held('controller descriptor metadata exceeds bound')
    fields = raw.decode('ascii').splitlines()
    flags = [line.split(':', 1)[1].strip() for line in fields if line.startswith('flags:')]
    if len(flags) != 1 or not re.fullmatch('[0-7]+', flags[0]):
        raise Held('controller source descriptor flags unavailable')
    flags = int(flags[0], 8)
    if flags & os.O_ACCMODE != os.O_RDONLY or flags & getattr(os, 'O_PATH', 0):
        raise Held('controller source descriptor is not an ordinary read descriptor')
    locks = [line for line in fields if line.startswith('lock:')]
    if len(locks) != 1:
        raise Held('controller source descriptor lacks one actual shared flock')
    match = re.fullmatch(
        r'lock:\s+\d+:\s+FLOCK\s+ADVISORY\s+READ\s+-?\d+\s+'
        r'([0-9a-fA-F]+):([0-9a-fA-F]+):(\d+)\s+0\s+EOF', locks[0])
    if (match is None or (int(match[1], 16), int(match[2], 16), int(match[3])) !=
            (os.major(directory[0]), os.minor(directory[0]), directory[1])):
        raise Held('controller source READ flock does not bind the exact directory inode')
    again = (base / 'fd' / str(number)).stat()
    if (again.st_dev, again.st_ino, again.st_mode) != (st.st_dev, st.st_ino, st.st_mode):
        raise Held('controller source descriptor changed during inspection')
    # Lock owner's displayed PID may be the short-lived flock utility. The
    # kernel associates this fdinfo record with the actor's open description.
    return dict(device=st.st_dev, inode=st.st_ino, mode=st.st_mode)


def _probe(root, directory):
    """A NEW open description cannot upgrade/unlock the actor's shared lease."""
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        st = os.fstat(fd)
        if (st.st_dev, st.st_ino) != directory:
            raise Held('actual producer source directory changed')
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            if error.errno not in (errno.EAGAIN, errno.EWOULDBLOCK):
                raise Held('cannot independently establish controller source exclusion') from error
        else:
            raise Held('controller source shared lease no longer excludes replacement')
    finally:
        # Closing this independent probe releases only its own lock, if any.
        os.close(fd)


def capture(actor):
    """Observe only a canonical actor on THIS kernel; never inspect a remote PID.

    Parent routing must establish locality/authentication independently. An SK
    client can observe its own actor; central cannot validate this JSON by
    looking up the same numeric PID locally or trusting its digest/host fields.
    """
    try:
        actual = _actor(actor)
        root, directory = _own_root()
        number = _locator()
        before = _descriptor(actual, number, directory)
        _probe(root, directory)
        profile = source_profile.capture()
        if profile.get('schema') != 'task-source-profile/v2':
            raise Held('complete source profile v2 required')
        if (_actor(actor) != actual or _locator() != number or
                _own_root() != (root, directory) or
                _descriptor(actual, number, directory) != before):
            raise Held('local controller/source binding changed during capture')
        _probe(root, directory)
        return dict(schema='task-local-producer-binding/v1', scope='local-only',
                    actor=actual, source_fd=number,
                    source_directory=dict(device=directory[0], inode=directory[1]),
                    source_profile_schema=profile['schema'], source_profile_digest=profile['digest'])
    except Held:
        raise
    except (OSError, ValueError, KeyError, TypeError, AttributeError, psutil.Error) as error:
        raise Held('local controller source binding unavailable: ' + str(error)) from error


def recheck(binding):
    """Recheck the actual local holder before the final canonical reservation.

    This is not a serialized permission check: the supplied fields must still
    name the invoking ancestor's live kernel identity and locked source FD.
    """
    try:
        _binding(binding)
        actor=_actor(binding['actor']);root,directory=_own_root();number=_locator()
        if (actor!=binding['actor'] or number!=binding['source_fd'] or
                binding['source_directory']!=dict(device=directory[0],inode=directory[1])):
            raise Held('local producer observation changed')
        _descriptor(actor,number,directory);_probe(root,directory)
        return actor
    except Held:raise
    except (OSError,ValueError,KeyError,TypeError,AttributeError,psutil.Error) as error:
        raise Held('local producer recheck unavailable: '+str(error)) from error


def observe_idle(binding):
    """Read a retained GO controller's current kernel/source custody only.

    Callers must first verify the code-owned publication and its full binding.
    This observation cannot reserve a Task, claim it, or grant another GO. A
    terminal sweeper may be unrelated to the original living idle controller.
    """
    try:
        _binding(binding)
        actor=_actor(binding['actor'],ancestor=False);root,directory=_own_root()
        number=binding['source_fd']
        if (type(number) is not int or number<3 or actor!=binding['actor'] or
                binding['source_directory']!=dict(device=directory[0],inode=directory[1])):
            raise Held('retained GO controller source differs')
        _descriptor(actor,number,directory);_probe(root,directory)
        if source_profile.capture()['digest']!=binding['source_profile_digest']:
            raise Held('idle controller complete source profile changed')
        if _actor(binding['actor'],ancestor=False)!=actor:
            raise Held('idle controller changed during source observation')
        _descriptor(actor,number,directory);_probe(root,directory)
        return {key:actor[key] for key in ('pid','boot','created')}
    except Held:
        raise
    except (OSError,ValueError,KeyError,TypeError,AttributeError,psutil.Error) as error:
        raise Held('idle GO controller custody unavailable: '+str(error)) from error
