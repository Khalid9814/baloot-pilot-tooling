"""Minimal private GET client; the existing broker owns all route decisions."""
from pathlib import Path
import sys

if __name__=='__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from health_parts.merge_probe_get import client
    rc,stdout,stderr=client(sys.argv[1],sys.argv[2:])
    sys.stdout.buffer.write(stdout);sys.stderr.buffer.write(stderr)
    raise SystemExit(rc)
