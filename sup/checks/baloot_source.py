"""Expand actual sealed baloot modules for source consumers, without execution."""
import hashlib
import json
from pathlib import Path
import re


def read_baloot(path):
    path = Path(path)
    text = path.read_text()
    raw = (path.parent/'sup/baloot/closure.json').read_bytes()
    pin = hashlib.sha256(raw).hexdigest()
    if "hexdigest() != '" + pin + "'" not in text:
        raise ValueError('baloot manifest pin mismatch')
    manifest = json.loads(raw)
    members = {}
    for name, expected in manifest['files'].items():
        content = (path.parent/name).read_bytes()
        if hashlib.sha256(content).hexdigest() != expected:
            raise ValueError('changed baloot closure member: ' + name)
        members[name] = content.decode()
    seen = set()
    def expand(match):
        name = match[1]
        if name in seen:
            raise ValueError('duplicate baloot stage: ' + name)
        seen.add(name)
        return members[name]
    text = re.sub(r'^\. "\$(?:BALOOT_SOURCE_ROOT|_baloot_root)/(sup/baloot/[^"\n]+\.sh)"\n',
                  expand, text, flags=re.M)
    expected = {name for name in members if name.startswith('sup/baloot/') and name.endswith('.sh')}
    if seen != expected:
        raise ValueError('unreferenced baloot modules: ' + str(sorted(expected-seen)))
    return text


def read_shell(path):
    """Mixed-entry fixture consumers select the real baloot closure explicitly."""
    path = Path(path)
    return read_baloot(path) if path.name == 'baloot.sh' else path.read_text()
