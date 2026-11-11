"""Lesson 333: review-thread prose (policy references) must not trigger a scope escalation."""
import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location('ncp', Path(__file__).resolve().parent.parent / 'nochange_preflight.py')
ncp = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ncp)

EVIDENCE = """# Why PR #1728 left the merge slot (review)
## THREAD PRRT_x (scripts/ci/security-scans-workflow.test.mjs:52)
**P1** Use an existing file-copy operation
AGENTS.md reference: [AGENTS.md:L57-L63](https://github.com/o/r/blob/abc/AGENTS.md#L57-L63)
See also docs/agents/TASK_WORKFLOW.md:12 for context.
"""


def test_thread_cites_only_its_anchor(tmp_path):
    (tmp_path / 'AGENTS.md').write_text('x')
    paths = ncp.cited_paths(EVIDENCE, tmp_path)
    assert paths == {'scripts/ci/security-scans-workflow.test.mjs'}
    assert ncp.outside(paths, ['scripts/ci/security-scans-workflow.test.mjs'], '') == []


def test_anchor_outside_scope_still_escalates(tmp_path):
    paths = ncp.cited_paths(EVIDENCE, tmp_path)
    assert ncp.outside(paths, ['scripts/other.mjs'], '') == ['scripts/ci/security-scans-workflow.test.mjs']


def test_failure_lines_after_thread_section_still_cited(tmp_path):
    text = EVIDENCE + '## Failing tests\nnot ok 2 - x at scripts/ci-parity.sh:40\n'
    assert 'scripts/ci-parity.sh' in ncp.cited_paths(text, tmp_path)


def test_prior_scope_escalation_header_is_not_a_citation(tmp_path):
    (tmp_path / 'AGENTS.md').write_text('x')
    text = '# SCOPE_UPDATE_REQUIRED PR #1728\nAGENTS.md\n# SCOPE_UPDATE_REQUIRED PR #1728\nAGENTS.md\n' + EVIDENCE
    assert ncp.cited_paths(text, tmp_path) == {'scripts/ci/security-scans-workflow.test.mjs'}
