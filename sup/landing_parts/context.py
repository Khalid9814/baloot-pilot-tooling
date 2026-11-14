"""Explicit supervisor inputs for qualification of a frozen generation."""
from pathlib import Path
import re


def qualification_context(root, source_root, trusted_base):
    # Authority comes from the caller's reviewed task, never the candidate or
    # inherited environment. Main has already checked base ancestry and custody;
    # the size guard verifies the selected commit's policy in this source Git.
    if not isinstance(trusted_base,str) or not re.fullmatch('[0-9a-f]{40}',trusted_base):
        raise ValueError('qualification requires an explicit trusted base commit')
    source=Path(source_root).resolve(strict=True)
    candidate=Path(root).resolve(strict=True)
    if source==candidate or candidate in source.parents or not (source/'.git').exists():
        raise ValueError('qualification requires the supervisor source Git checkout')
    return dict(TRUSTED_PR_BASE=trusted_base,PILOT_SIZE_GIT_ROOT=str(source))
