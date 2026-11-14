"""Tests for the machine-local task tooling."""

from pathlib import Path
import unittest


def load_tests(loader, tests, pattern):
    return loader.discover(
        start_dir=str(Path(__file__).resolve().parent),
        pattern=pattern or "test*.py",
        top_level_dir=str(Path(__file__).resolve().parent.parent),
    )
