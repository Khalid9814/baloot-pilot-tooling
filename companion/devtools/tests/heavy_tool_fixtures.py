"""Exact-byte approvals for isolated test fixtures only."""
import hashlib
import json
from pathlib import Path


TOOL_PATHS = ('heavy.sh', 'devtools/heavy_run.py', 'devtools/heavy_slots.py',
              'devtools/heavy_receipts.py')


def versions(root):
    return {Path(name).name: hashlib.sha256((root / name).read_bytes()).hexdigest()
            for name in TOOL_PATHS}


def verify_fixture(root):
    """Approve only a disposable fixture's exact bytes; never the installed tools."""
    path = root / 'devtools/verified-tool-versions.json'
    path.write_text(json.dumps({'schema_version': 1, 'versions': [
        {'label': 'isolated test fixture', 'tool_versions': versions(root)}]}) + '\n')
    return path


