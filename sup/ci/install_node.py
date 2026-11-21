"""Install the exact official Node archive; npm comes only from that archive."""
import argparse
import errno
import hashlib
import hmac
import importlib.util
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

from install_codex import RejectRedirects, response

PINS = Path(__file__).with_name('node-pins.json')
MAX_PIN_BYTES = 16384
_policy_spec = importlib.util.spec_from_file_location(
    'ci_node_isolation_policy', Path(__file__).resolve().parents[1]/'isolation_policy.py')
isolation_policy = importlib.util.module_from_spec(_policy_spec)
_policy_spec.loader.exec_module(isolation_policy)


def system_trees():
    """Use the production policy's existing system directory binds, never a copy."""
    return tuple(Path(path) for path in isolation_policy.SYSTEM_TREES if Path(path).is_dir())


def check_system_executable(executable='/usr/bin/node'):
    """A host executable must also survive the production private /tmp and /run."""
    resolved = Path(executable).resolve(strict=True)
    if not resolved.is_file() or not any(resolved.is_relative_to(tree) for tree in system_trees()):
        raise ValueError(str(executable) + ' must resolve to a real file under isolation_policy.SYSTEM_TREES')
    return resolved


def system_destination(pin):
    for parent, name in (('/usr/local/lib', 'node-'), ('/opt', 'node-'),
                         ('/usr/lib', 'node-pinned-')):
        destination = Path(parent)/(name + pin['version'])
        if any(destination.resolve().is_relative_to(tree) for tree in system_trees()):
            return destination
    raise ValueError('no Node installation location in isolation_policy.SYSTEM_TREES')


def read_pin(path=PINS):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise ValueError('Node pin symlink refused (ELOOP)') from error
        raise
    with os.fdopen(fd, 'rb') as source:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise ValueError('Node pin is not a regular file')
        raw = source.read(MAX_PIN_BYTES + 1)
    if len(raw) > MAX_PIN_BYTES:
        raise ValueError('Node pin exceeds 16384 bytes')
    pin = json.loads(raw.decode('utf-8'))
    version = pin['version']
    if not isinstance(version, str) or not re.fullmatch(r'24\.[0-9]+\.[0-9]+', version):
        raise ValueError('expected exact Node 24.x version pin')
    base = 'https://nodejs.org/download/release/v' + version + '/'
    if (pin['target'] != 'linux-x64' or
            pin['tarball_url'] != base + 'node-v' + version + '-linux-x64.tar.gz' or
            pin['checksums_url'] != base + 'SHASUMS256.txt'):
        raise ValueError('unexpected official Node URL/target pin')
    if not isinstance(pin['sha256'], str) or not re.fullmatch(r'[0-9a-f]{64}', pin['sha256']):
        raise ValueError('invalid Node SHA-256 pin')
    return pin


def check_toolchain(pin, node='node', npm='npm', env=None):
    """Called before publishing env.sh, also for offline local provisioning."""
    for command, expected in (([str(node), '--version'], 'v' + pin['version']),
                              ([str(npm), '--version'], None),
                              ([str(node), '--test-isolation=none', '--version'], 'v' + pin['version'])):
        result = subprocess.run(command, env=env, capture_output=True, text=True,
                                check=True, timeout=30)
        if not result.stdout.strip() or (expected is not None and result.stdout.strip() != expected):
            raise ValueError('Node/npm toolchain check failed: ' + ' '.join(command) +
                             '; expected ' + str(expected))


def install(root, pins_path=PINS, opener=None):
    if (sys.platform, platform.machine()) != ('linux', 'x86_64'):
        raise ValueError('only Linux x86_64 has a reviewed Node pin')
    pin = read_pin(pins_path)
    root = Path(root)
    destination = root/'node'
    if destination.exists() or destination.is_symlink():
        raise ValueError('Node destination already exists')
    if opener is None:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), RejectRedirects())
    with tempfile.TemporaryDirectory(prefix='node-verified-', dir=root) as temp:
        staging = Path(temp)
        archive = staging/'node.tar.gz'
        with response(opener, pin['tarball_url']) as source, archive.open('wb') as output:
            shutil.copyfileobj(source, output)
        with archive.open('rb') as source:
            digest = hashlib.file_digest(source, 'sha256').hexdigest()
        if not hmac.compare_digest(digest, pin['sha256']):
            raise ValueError('Node tarball SHA-256 mismatch')
        # No archive is opened before verification. Preserve bundled npm links
        # through Python's safe data extraction filter.
        with tarfile.open(archive, 'r:gz') as package:
            package.extractall(staging/'unpacked', filter='data')
        unpacked = staging/'unpacked'/('node-v' + pin['version'] + '-linux-x64')
        env = dict(os.environ, PATH=str(unpacked/'bin') + os.pathsep + os.environ['PATH'])
        check_toolchain(pin, unpacked/'bin/node', unpacked/'bin/npm', env)
        shutil.move(unpacked, destination)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--root')
    mode.add_argument('--system-destination', action='store_true')
    args = parser.parse_args()
    try:
        if args.system_destination:
            print(system_destination(read_pin()))
        else:
            install(args.root)
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError, subprocess.SubprocessError) as error:
        print('Node installation failed closed: ' + str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
