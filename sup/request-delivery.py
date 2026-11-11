#!/usr/bin/env python3
"""Watchdog retry for durable owner questions, even if collectors or askers fail."""
import argparse
from pathlib import Path
import sys
from owner_requests import deliver_questions

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--state',default=str(Path(__file__).resolve().parents[1]/'baloot-state'))
    a=ap.parse_args();sys.exit(deliver_questions(a.state))
