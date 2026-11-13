#!/usr/bin/env python3
"""Watchdog retry for durable owner questions, even if collectors or askers fail."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import argparse
from pathlib import Path
import sys
from owner_requests import deliver_questions

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--state',default=str(Path(__file__).resolve().parents[1]/'baloot-state'))
    a=ap.parse_args();sys.exit(deliver_questions(a.state))
