#!/usr/bin/env python3
"""Compatibility entry point for the local PostgreSQL 16 cluster."""

from __future__ import annotations

import sys

from pgcluster import main


if __name__ == "__main__":
    raise SystemExit(main(["--major", "16", *sys.argv[1:]]))
