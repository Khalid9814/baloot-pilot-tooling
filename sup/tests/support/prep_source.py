"""Expand only prep's explicit stage references at their actual call sites.

Source-text consumers retain existing assertions and slice markers. Missing,
changed or unreferenced modules fail; no parent-blob or dummy-body fallback.
"""
import hashlib
import json
from pathlib import Path
import re


def read_prep(path):
    path = Path(path)
    text = path.read_text()
    manifest = json.loads((path.parent / 'sup/prep/closure.json').read_bytes())
    def expand(match):
        name = match[1]
        raw = (path.parent / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != manifest['files'][name]:
            raise ValueError('changed prep module: ' + name)
        return raw.decode()
    return re.sub(r'^\. "\$PREP_SOURCE_ROOT/(sup/prep/[^"\n]+\.sh)"\n',
                  expand, text, flags=re.M)
