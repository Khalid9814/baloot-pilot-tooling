"""Detect lane specs that enforce a fixed PostgreSQL listener port."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

SPEC_PATH = re.compile(r"(?<![\w.-])([\w./-]+\.spec\.[cm]?[jt]sx?)\b")
PORT_5432_GUARD = re.compile(r"\b\w+\.port\s*(?:===?|!==?)\s*['\"]5432['\"]|\b\w+\.port\s*(?:===?|!==?)\s*5432\b")


def _port_5432_evidence(worktree: Path, steps: list[Any], job_env: dict[str, str] | None = None) -> list[str]:
    evidence: list[str] = []
    seen: set[Path] = set()
    for step in steps:
        cwd = (worktree / step.working_directory).resolve() if step.working_directory else worktree
        candidates: list[tuple[Path, bool]] = []
        for match in SPEC_PATH.finditer(step.run):
            candidate = Path(match.group(1))
            path = candidate if candidate.is_absolute() else (worktree / candidate if candidate.parts[0] == "apps" else cwd / candidate)
            candidates.append((path.resolve(), True))
        if re.search(r"\bnpm\s+test(?:\s|$)|\bnpm\s+run\s+test(?:\s|$)", step.run):
            candidates.extend((path.resolve(), False) for path in cwd.rglob("*.real-postgres.spec.*"))
        for path, explicitly_selected in candidates:
            if path in seen or worktree.resolve() not in path.parents or not path.is_file():
                continue
            seen.add(path)
            try:
                source_lines = path.read_text(encoding="utf-8").splitlines()
            except OSError:
                continue
            if not explicitly_selected:
                active_env = set(job_env or {}) | set(step.env)
                env_names = set(re.findall(r"process\.env\.([A-Z][A-Z0-9_]*)", "\n".join(source_lines)))
                if not active_env.intersection(env_names):
                    continue
            for number, line in enumerate(source_lines, 1):
                if PORT_5432_GUARD.search(line):
                    qualifier = "" if explicitly_selected else " (workflow runs the full API suite)"
                    evidence.append(f"{path.relative_to(worktree)}:{number}: {line.strip()}{qualifier}")
    return evidence
