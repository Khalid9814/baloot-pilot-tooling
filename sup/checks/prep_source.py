"""Read prep's sealed closure and expand its explicit shell stage references."""
import hashlib
import json
from pathlib import Path
import re


def read_prep(path):
    path = Path(path)
    text = path.read_text()
    manifest = json.loads((path.parent / 'sup/prep/closure.json').read_bytes())
    members = {}
    for name, expected in manifest['files'].items():
        raw = (path.parent / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError('changed prep closure member: ' + name)
        members[name] = raw
    seen = set()
    def expand(match):
        name = match[1]
        if name in seen:
            raise ValueError('duplicate prep stage: ' + name)
        seen.add(name)
        return members[name].decode()
    text = re.sub(r'^\. "\$(?:PREP_SOURCE_ROOT|_prep_root)/(sup/prep/[^"\n]+\.sh)"\n',
                  expand, text, flags=re.M)
    expected = {name for name in members if name.startswith('sup/prep/') and name.endswith('.sh')}
    if seen != expected:
        raise ValueError('unreferenced prep modules: ' + str(sorted(expected - seen)))
    return text


if __name__ == '__main__':
    import sys
    sys.stdout.write(read_prep(sys.argv[1]))
