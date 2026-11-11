# PRIORITY TASK (owner 2026-11-08 «ليش مايبدا» = go for CI-READY-2 P1; design owner-approved, #1527)
ISSUE_NUMBER: 1527 (record the PR on it)
TASK_CODE: CI-READY-2-P1
TASK_TITLE: One central Ready workflow calling the heavy lanes as reusable workflows
BASE_BRANCH: main (fresh; #1558 A1 77f9c6b3 and #1684 A2 656e7fd2 are merged, so the old overlap hold is gone)
WORK_BRANCH: codex/impl-ci-ready-2-p1-r4
OPEN A NEW DRAFT PR.

## Source of truth
/home/khalid/work/codex-tasks/impl-ci-ready-2-p1-result.md (design, context migration, exact EXPECTED_FILES list) and impl-ci-ready-2-p1-r3.md (packet). Re-derive the inventory against current main; do not trust old line numbers or hashes.

## Rules
- EXPECTED_FILES = the exact list in impl-ci-ready-2-p1-result.md, re-checked against fresh main (add a path only if the root fix needs it and record why in the PR body).
- Run overlapcheck before editing and before push. Open #1682 and #1675 may touch the same files (stab-001a-real-postgres-ci.yml, ci-parity-report-gates.workflow.test.mjs). If the only overlaps are those two, they are earlier in the stack: implement on fresh main, keep the hunks minimal, mark this PR as depending on them, and register the stack [1682,1675 -> this PR] in /home/khalid/work/codex-tasks/devtools/overlap-stacks.json. Do not touch their branches.
- No ruleset edit. The PR body lists the exact required-context change the owner applies at merge (game-protocol-contract-index -> classifier; all else unchanged).
- .github is owner-reserved: the merge waits for the owner's approval of the exact diff (supervisor asks him). 007G canonical job body and action pins byte-identical.
- Fail closed: a lane is skipped only when classifier result == success AND its explicit output == unaffected.
- LIBRARY_ADMISSION in PR body for any generic logic (YAML parsing via an installed library, never hand-written).
- README_IMPACT per the README gate (likely NONE; justify from the diff).
- Light local checks; GitHub CI judges heavy lanes.
