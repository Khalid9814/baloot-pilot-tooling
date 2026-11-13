"""Pinned investigation inputs, extracted only into this test's private TMPDIR."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import tarfile
import tempfile

ROOT=Path(__file__).resolve().parent/'fixtures/retained-isolation'


@contextmanager
def retained(name):
    manifest=json.loads((ROOT/'manifest.json').read_text())[name]
    archive=ROOT/(name+'.tar.gz')
    if hashlib.sha256(archive.read_bytes()).hexdigest()!=manifest['archive_sha256']:
        raise ValueError('retained isolation archive differs: '+name)
    with tempfile.TemporaryDirectory(prefix='retained-isolation-') as tmp:
        directory=Path(tmp)
        with tarfile.open(archive,'r:gz') as stream:
            stream.extractall(directory,filter='data')
        actual={path.name:hashlib.sha256(path.read_bytes()).hexdigest() for path in directory.iterdir() if path.is_file()}
        if actual!=manifest['members']:raise ValueError('retained isolation inventory differs: '+name)
        yield directory
