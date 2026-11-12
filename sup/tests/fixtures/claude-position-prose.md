```json
{
  "author": "Claude",
  "fresh": true,
  "role": "independent-position",
  "attestation": "written from inputs.md only; I have not read any packet",
  "inputs_sha256": "689bc1ca1fee6214a5f884ceeb714182b463a5e66c3661d8c020e7047524ecc6",
  "run_id": "20261112T101220Z-a6146c08c626",
  "instance_id": "c0f903bcb64340e18b03bce9856fd237",
  "time": "2026-11-12T10:12:20Z"
}
```

# Position: OWNER-INDEX-DOC (LR-259), index of post-2026-10-31 owner decisions

## Blocking finding

`codex-tasks/owner-decisions-after-1031-v53.md`, the source named in `objective_intent`, does not exist at base `cb43fc67`. There is no `codex-tasks/` directory and no tracked file matching that name. Section 0, Section A and Section C, and the class (a) and (c) labels, therefore cannot be checked against the repo. The implementer must not invent rows from that source. Before the first edit they must obtain it from the pilot or ledger as a pinned input, or stop with `STATE: BLOCKED`. See UNRESOLVED_QUESTIONS.

## Exact files

- **Create:** `docs/decisions/OWNER_DECISIONS_INDEX_2026-11-10.md`. This is the only file in my recommended EXPECTED_FILES.
- **Not touched:** `README.md`, `docs/decisions/OWNER_DECISIONS_INDEX.md` and the two existing dated continuations. See Risks for the index-linking gap.

## Approach

1. Read the pinned source and `docs/decisions/OWNER_DECISIONS_INDEX_2026-10-30.md`. Mirror its header, its "source comment governs" language, and its table columns: ID, Date, Decision, Status, Source, Roadmap row.
2. Put Section 0 (class (a)) first. Then add the Section A rows, using owner words only.
3. Add a Section C table of the OWNER_WORDS quotes. Each quote carries its record link and date. Class (c) quotes are labelled `context, agent-posted record`.
4. Add a "Transcriptions, not decisions" list and an "Agent text excluded" statement. Agent proposals, agent questions' framing and agent interpretations are never counted as decisions.
5. Quote Arabic owner answers verbatim and keep the summary lines in English. Use date and ledger line as the link. The `inputs.md` primary evidence uses ledger line anchors, for example `ledger:2026-11-11T08:05:41Z#L2328`.
6. Include only owner answers that the source file classifies as Section A or C. These ledger entries are the candidate evidence:
   - L2132: tournament fees are paid in coins and refunded if the tournament is cancelled («نعم»).
   - L2133: ranked-match win coins by table level (0 / 200 / 300), a daily cap of 10 wins, and a Riyadh midnight reset («نعم اعتمده»).
   - L2136: open a separate task to fix the CI lifecycle test hang at its root («نعم افتح»).
   - L2285 and L2297: the `.github` approval for #1714, bound to the head and diff fingerprints («نعم» and «اعتمد»).
   - L2286: the light gate applies to the four requests only («للاربعة بس»).
   - L2290: the light gate applies to all requests («نعم»).
   - L2309: the plan stop rule («نعم»).
   - L2311: continue #1722 («كمل»).
   - L2328: approval of plan v53 («اعتمد الخطة»).
7. Handle the status of L2286 and L2290 carefully. They are in tension: L2290 is later and broader, and it asks about a one-request-only prior approval. Record both verbatim. Add a status note only if the source file does so. Do not resolve the tension by interpretation.
8. Keep each GITHUB-APPROVAL row bound to its pr, head and diff values, so it is not read as a standing approval. Do not state that a head approval carries over to another head.
9. Do not alter wording of the owner's answers. Do not paraphrase game rules beyond a one-line pointer.

## Risks

- **Missing source (blocking).** See above.
- **Index not linked.** `docs/decisions/OWNER_DECISIONS_INDEX.md` says every dated continuation must be linked under Coverage, and rows must be added in the same cycle. Without that link, the new file is orphaned. This conflicts with the "Docs only" and single-file intent.
  - Adding the link needs `OWNER_DECISIONS_INDEX.md` in EXPECTED_FILES. That requires an owner scope update or an agreed Claude–Codex adjustment recorded before the path is touched. The pilot should decide this.
  - My recommendation: add `OWNER_DECISIONS_INDEX.md`, for a Coverage bullet only. Leave the totals line alone, because the new file adds no rows to it.
  - If the pilot declines, state the orphan limitation in the PR body.
- **Misclassifying agent text as decisions.** Mitigated by the rules above. For every row, the quote must be traceable to the cited ledger line.
- **Unicode fidelity.** The Arabic quotes include diacritics, such as «المصنّفة». Verify byte-for-byte against the inputs, not by retyping.
- **Out-of-range dates.** The title says post-2026-10-31, and the inputs run from 2026-11-10 to 2026-11-11. File naming is dated 2026-11-10. Keep the ledger timestamps as the date of record, in UTC.

## SAFETY_CHECK

Before editing, before committing, before pushing and before merge consideration:

- Confirm the branch is `WORK_BRANCH` and that its base commit is `cb43fc67d0ba2415b833da7450c0e751721bf018`.
- Confirm that `git status --porcelain` shows only paths listed in EXPECTED_FILES.
- Confirm that the pinned source file exists and is readable.
- Confirm that no secret, token or key material appears in the new file.

## VERIFICATION

- `git diff --name-only cb43fc67..HEAD` equals EXPECTED_FILES exactly. For a docs-only change there must be no code, `.github` or `package*.json` diff.
- `git diff --check` exits 0.
- `npm run lint` (`node scripts/validate-bootstrap.mjs`) exits 0.
- `npm run verify:launch-placeholders` exits 0.
- A script run outside the repo checks that each quoted Arabic string in the new file is a byte-exact substring of the ledger lines cited in the source. Another check confirms that every table row has a source link and a date.
- Run the repo's file-size budget check, `npm run verify:file-size-budget`, if it covers docs.

## README_IMPACT

NONE

## README_IMPACT_REASON

The change adds one decision-record document under `docs/decisions`. It does not change architecture, setup, runtime or test commands, environment variables, deployment, workflow or governance links. The README does not list the dated index files. README.md is therefore not edited, and README_FRESHNESS_STATE is NOT_APPLICABLE.

## UNRESOLVED_QUESTIONS

1. Where is `codex-tasks/owner-decisions-after-1031-v53.md`? It is absent at the base commit. It must be supplied as a pinned input, with its sha256.
2. Is `docs/decisions/OWNER_DECISIONS_INDEX.md` (Coverage link) added to EXPECTED_FILES, or deliberately left unlinked?
3. What are the ISSUE_NUMBER, TASK_CODE, WORK_BRANCH and NEXT_TASK values? `inputs.md` supplies none, and only the roadmap row `LR-259` and slice `OWNER-INDEX-DOC`. I used placeholders below. The pilot must substitute the real values.
4. Does the source mark L2286 as superseded by L2290? The packet should follow the source rather than my interpretation.

---

## Codex packet fields

ISSUE_NUMBER: UNRESOLVED (pilot to supply; not given in inputs.md)
TASK_CODE: OWNER-INDEX-DOC
TASK_TITLE: Index the post-2026-10-31 owner decisions in docs/decisions (LR-259)
OBJECTIVE: Add docs/decisions/OWNER_DECISIONS_INDEX_2026-11-10.md from the pinned codex-tasks/owner-decisions-after-1031-v53.md. List Section 0 (class (a)) first, then the Section A rows (owner words only), then the OWNER_WORDS quotes of Section C with record link and date. Label class (c) quotes "context, agent-posted record". List transcriptions as not decisions and exclude agent text. Docs only.
BASE_BRANCH: main (base commit cb43fc67d0ba2415b833da7450c0e751721bf018)
WORK_BRANCH: UNRESOLVED (pilot to supply; suggested docs/lr-259-owner-decisions-index-2026-11-10)
EXPECTED_FILES: docs/decisions/OWNER_DECISIONS_INDEX_2026-11-10.md (plus docs/decisions/OWNER_DECISIONS_INDEX.md, Coverage link only, if the pilot or owner approves that scope adjustment before the path is touched)
SAFETY_CHECK: On WORK_BRANCH from base cb43fc67. Run git status --porcelain and confirm only EXPECTED_FILES changed. Confirm the pinned source file exists. Confirm no secrets in the new file. Run before editing, before committing, before pushing and before merge consideration.
VERIFICATION: git diff --name-only cb43fc67..HEAD equals EXPECTED_FILES; git diff --check; npm run lint; npm run verify:launch-placeholders; npm run verify:file-size-budget; external byte-exact check of every Arabic quote against the cited ledger lines. All must exit 0.
COMMIT_MESSAGE: docs(decisions): index post-2026-10-31 owner decisions (LR-259)

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>
PR_TITLE: docs(decisions): index post-2026-10-31 owner decisions (LR-259)
PR_BODY: Adds docs/decisions/OWNER_DECISIONS_INDEX_2026-11-10.md, built from the pinned owner-decisions-after-1031-v53 source. Section 0 (class (a)) comes first, then the Section A rows (owner words only), then the Section C OWNER_WORDS quotes with record link and date. Class (c) quotes are labelled "context, agent-posted record". Transcriptions are listed as not decisions, and agent text is excluded. Docs only. Verification: list the commands and results here. README_IMPACT: NONE. README_IMPACT_REASON: a documentation index file is added and no README-facing fact changes. README_FRESHNESS_STATE: NOT_APPLICABLE. LIBRARY_ADMISSION: none, no generic logic. Scope: only EXPECTED_FILES changed.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
MERGE_POLICY: Draft PR against BASE_BRANCH. Merge only under the Merge Gate and Standing Merge Authorization in docs/agents/REVIEW_REPAIR_MERGE.md, after independent exact-head review, CI green and mergeable on the current head, and a PR body that matches the final state. No `.github` changes, so no separate `.github` approval is needed.
NEXT_TASK: UNRESOLVED. None is selected in inputs.md. Per the Next Task Gate, report the PR state and a recommendation, then wait for owner selection, unless a recorded approved plan names the next item.
README_IMPACT: NONE
README_IMPACT_REASON: Adds a decision-index document only. No architecture, setup, commands, environment, deployment, workflow or governance-link facts change, and README.md is not in EXPECTED_FILES.
LIBRARY_ADMISSION: NONE. No generic logic (parsing, validation, matching or similar) is written. The task is a Markdown document, and verification uses existing repo scripts.
MEASURED_SIZE: UNMEASURED. The source file is unavailable, so the row count cannot be counted. The input evidence has about 11 candidate owner-answer entries (ledger L2132 to L2328). The 2026-10-30 continuation index has about 60 table rows and 14 KB. Expect roughly 5 to 15 KB for a docs-only file, one file in the diff. The implementer measures and records the actual size after drafting.