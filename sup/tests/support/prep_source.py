"""Expand only prep's explicit stage references at their actual call sites.

Source-text consumers retain existing assertions and slice markers. Missing,
changed or unreferenced modules fail; no parent-blob or dummy-body fallback.
"""
try:
    from sup.checks.prep_source import read_prep
except ModuleNotFoundError as error:
    if error.name != 'sup':
        raise
    # Standalone smoke scripts put sup/ (rather than the repo) on sys.path.
    from checks.prep_source import read_prep
