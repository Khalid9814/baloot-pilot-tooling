# PILOT-ENFORCE-0A implementation and qualification

Rollout remains **shadow**. Position invocations always use prove/enforce, including when the rollout file says off or shadow. The author sandbox denies ptrace and external DNS. Local transport fixtures are not live isolation receipts. Enforce must not be enabled until the external probes and exact-commit non-author reviews pass.

## Declared flows

`sup/isolate.py --flow FLOW --workspace RUN --docs -- codex exec ...` constructs the outer mounts and fixed MCP settings. Arbitrary old `--add-dir`/`-c` values never grant capabilities.

| Flow | Extra reads | Extra writes |
| --- | --- | --- |
| prep-fix, prep-implementation, prep-roadmap, merge-slot, autopilot | run parent (including internal gitdir alias), heavy.sh, hooks, existing heavy lock files; optional local docs runtime/store | repo, gate-slots directory |
| prep-library | run parent, repo | repo/.autopilot only |
| prep-review, luna-review, autopilot-review | run parent, repo | none |
| packet-dryrun | repo | none |
| position | inputs.md and clean repo; CLI runtime/login and declared read-only caches | private tmpfs/result only |

Every task flow also receives only the exact pilot rule files and SUPERVISOR_RULES.md named in its prompt, read-only; neither their parent archive nor the pilot root is bound. Position flows do not receive those host files.

Mounts for run parents precede narrower repo/phase mounts; dependency trees remain read-only. The gate lock files are read-only because heavy.sh opens them for read before flock. Output publication is performed by the launcher after verification, outside the agent's mounts. The internal `RUN/gitdir -> repo/.git` alias remains usable; external/shared Git metadata is refused. Existing clone branches already create standalone metadata in enforce. The pilot still clones, provisions dependencies, gates and pushes outside the agent sandbox.

Fixed Context7 endpoint: `https://mcp.context7.com/mcp`; tools: `resolve-library-id`, `query-docs`. Optional local docs MCP keeps its existing read-only store, approved tool list and telemetry-off settings, and respects docs-mcp-off. No arbitrary MCP command/env/endpoint is forwarded. The Context7 host is an **unqualified candidate until the live probe records its actual traffic**; no wildcard or redirect host is allowed. The traffic report derives the observed host set from verified CONNECT/SNI events. This author session could not capture traffic because DNS is denied.

## Claude's external qualification commands

Run from `/home/khalid/work/baloot-autopilot3`. Use new output directories each time. None of these writes to GitHub or a product repository.

```bash
nice -n 15 bash sup/probe-position-github-blocked.sh --output /home/khalid/work/codex-tasks/claude-0a-gh-probe
nice -n 15 bash sup/probe-position-context7.sh --output /home/khalid/work/codex-tasks/claude-0a-context7-probe
PILOT_FLOW_EVIDENCE_DIR=/home/khalid/work/codex-tasks/claude-0a-flow-evidence nice -n 15 bash sup/probe-pilot-flows.sh
```

The first probe requires an actual denied api.github.com tunnel, no allowed GitHub destination, the production gh mask and the agent's blocked-gh result. The second requires successful nonempty protocol results for BOTH Context7 tools and a real mcp.context7.com connection. A claimed lookup in the answer alone is insufficient. It also asks for an npm registry lookup. `probe-result.json` includes observed allowed/denied hosts and the verified run/config identifiers; raw evidence is retained beside it.

The flow suite uses production bwrap, strace, proxy, policy and verification with a deterministic CLI fixture (no model/network calls). Each writer commits, acquires the heavy lock, installs a real tarball dependency offline from a private copy of a read-only content-addressed npm cache, and publishes the resulting commit to a local bare fixture **outside** the launcher. Read-only and phase-A fixtures actively attempt forbidden source writes. Every flow attempts to read an outside candidate and requires failure plus an actual-open attempt in the log. No fixture pushes to GitHub. The default unit-test transport replaces OS tracing/network only for restricted CI; its results do not qualify namespace enforcement.

Run both live probes under the same systemd user-unit properties used in Claude's round-3 qualification, and retain separate outputs. A fresh Claude position additionally needs its own live runtime qualification: api.anthropic.com is its only proposed model host, and any missing required host remains denied pending traffic review.

## Agreement artifacts

`sup/plan-next.py` applies packet agreement when the plan declares execution_policy.packet_agreement (v53 does), before overlap/admission and again before handoff. Prep's deterministic roadmap branch uses this existing caller. Pre-plan open PR repair paths retain their EXT exemption. Every plan-admitted queue/source packet also goes through the same validator; installed bytes must match packet.md exactly.

Markdown artifacts begin with a single fenced `json` metadata record, followed by prose as appropriate. Inputs have no free-text body. `inputs.md` uses exactly these keys:

- base: recorded 40-hex base SHA;
- owner_instructions: nonempty list of `{source, verbatim}` extracts; source is an owner GitHub comment on #1527/#929, or `ledger:UTC_TIMESTAMP` from the verified owner chain;
- roadmap_row: exactly `{slice_id, row, title}` from the plan (no expected_files);
- objective_intent: exact plan objective;
- primary_evidence and scope_constraints: nonempty `{source, verbatim}` extracts, checked against `repo:exact/path` at base or an authoritative owner source;
- open_questions: the open questions;
- provenance: `owner/roadmap/primary evidence only; no packet-derived scope or approach`.

Both positions include author, fresh=true, role=independent-position, instance_id, run_id, time, inputs_sha256 and the exact attestation `written from inputs.md only; I have not read any packet`. Claude's body has EXPECTED_FILES, APPROACH, RISKS, SAFETY_CHECK, VERIFICATION, README_IMPACT, README_IMPACT_REASON and UNRESOLVED_QUESTIONS headers. Codex includes every header in packet_agreement.COMPLETE and must omit the dry_run metadata field. The dry-run evidence is exclusively the pilot-produced baloot-state/packet-ok/<packet-hash> receipt for the exact final installed packet, checked by plan-next before agreement admission and again at handoff. A position cannot attest to a dry run; changing the final packet requires its own new receipt. The pilot stamps time from its own UTC clock before hashing the answer; admission requires equality with the sealed position_time configuration field. The metadata record itself is part of the output hash bound into the sealed launcher evidence. An existing packet is never reused as a position.

Generate each fresh position from the SAME inputs and clean base checkout:

```bash
nice -n 15 python3 sup/packet-position.py --agent Codex --model gpt-6.1-terra --directory /path/to/packet-agreements/SLICE --repo /path/to/local/clean-source
nice -n 15 python3 sup/packet-position.py --agent Claude --model opus --directory /path/to/packet-agreements/SLICE --repo /path/to/local/clean-source
```

The helper clones only into a new temporary directory and never fetches/writes the source. Only inputs.md and repo are copied into the position surface. Existing outputs are immutable. Claude uses a new no-persistence invocation, private config state, no project/user settings, disabled hooks/skills, fixed tools/MCP and telemetry-off environment. Its existing CLI credential file is only ro-bound; tooling never reads or hashes its contents. This new backend has unit coverage but is not live-qualified by the author.

`comparison.md` metadata binds inputs_sha256, packet_sha256, positions (both filename->hash entries), compared (both positions plus candidate-packet.md when present), resolution=consensus|owner, and owner_resolution={source,verbatim} when the owner resolves disagreement; that authoritative source must name this slice. For EXISTING packets, the candidate/original text must occur in the exact #1527 comment named by packet_ref. An amended candidate preserves original-packet.md, whose hash is recorded as original_packet_sha256 in comparison metadata. The body records the reconciliation. `agreement.md` binds slice_id, inputs_sha256, packet_sha256, comparison_sha256, assents=["Claude: agree","Codex: agree"] and posted_comment_url on #1527. The exact agreement must occur in that live comment's body (batched posting is accepted). No code here posts it. Any final/installed packet or reconciliation change invalidates agreement. Inputs, output and creating-run hashes must match; all isolation receipts must be complete prove/enforce receipts. Similar or identical independent prose, order, and textual references never imply contamination.

## Receipts and remaining work

Packet freshness now scans all REST pages for merged PRs with base main and maps every commit in base..origin/main to exactly one distinct PR number. Missing local merge commits, incomplete API data, duplicate mappings and unmappable commits refuse. It no longer assumes squash/first-parent counts. Fractional ordering/selection and the existing overlap caller remain in place. This work covers case a; the broader v53 case-b completion/evidence matrix is not claimed complete by the existing legacy dependency implementation.

The five protected gates and isolation-mode remain byte-identical. Prep's concurrent launch-failure-accounting edits were preserved, not authored here. Missing-strace/bwrap handling on sknana was not changed. The supervisor should separately schedule mode-specific dependency checks (shadow tracing must not require bwrap/socat, and an incomplete shadow launch must not fail in a guardian dependency before the original command starts; enforce/prove still refuse). The local owner-chain verify presently refuses a new unchained OWNER block at ledger line 2391; only the supervisor should append that exact block/head.

P3-11 was not changed: ptrace is forbidden in the author sandbox, so no qualifying non-zero terminal trace was captured. P3-4 remains open. Enforce qualification still needs real Context7/registry traffic, both position runtimes, production-flow/systemd evidence and the required exact-head non-author reviews. No receipt/status/mode was changed to claim those checks passed.

Documentation receipt (2026-11-11): Context7 unavailable in this environment. Installed Claude Code 2.1.303 `--help` verified the fresh-run flags. Hosted MCP endpoint/tool names are documented in https://github.com/upstash/context7/blob/master/docs/resources/all-clients.mdx and https://github.com/upstash/context7/blob/master/packages/mcp/README.md. Telemetry environment is documented at https://code.claude.com/docs/en/env-vars. Version-specific live behavior remains unverified until external probes pass.


## Author handoff results (2026-11-11)

Tested code head: `e364e3c6d81398a6d6455c0447089f4a88370dfb`. This is an author implementation report, not a non-author acceptance receipt. All runtime code is in ap3-tooling.git; no product repository or GitHub writes were made.

| Requested item | Commits |
| --- | --- |
| P3-6 flow declarations, mounts, fixed MCP configuration and launcher fixtures | d751cec86a8b01a34f164a5ad9e4c55d2b12b365; 242f1016e3a22fdcc9d2a71ff5de6e42cf33c67b |
| Position profile / fresh callers / case-a agreement, source and hash checks / PR freshness | d751cec86a8b01a34f164a5ad9e4c55d2b12b365; 242f1016e3a22fdcc9d2a71ff5de6e42cf33c67b; e364e3c6d81398a6d6455c0447089f4a88370dfb |
| Claude's live GitHub-block and Context7 probes | d751cec86a8b01a34f164a5ad9e4c55d2b12b365 |
| Optional P3-11 | no behavior change: no real qualifying trace could be captured |

| Check | Exit / result |
| --- | --- |
| unittest: isolation, pilot_flows, position_launcher, packet_agreement, packet_freshness, position_probes, claude_transport, plan_selection, plan_enforcement, owner_ledger_chain, tooling_index | 0; 242 tests, 4 environment-dependent skips |
| bash sup/tests/test-ledger-approval-check.sh | 0; all 16 cases |
| Individual bash -n checks for the seven changed shell/probe callers | 0 |
| packet-position.py --help; probe-position.py --help | 0 each |
| Protected gate/mode hashes and concurrent prep accounting comparison | 0; unchanged |
| owner-ledger-chain.py verify | 1; unchained OWNER block 2391-2391 |
| Production-transport flow attempt in the author sandbox | suite exit 1; each launcher refused 125 at strace preflight, PTRACE_TRACEME forbidden; no enforced flow ran |
| P3-11 trace attempt | 1; PTRACE_TRACEME forbidden; no trace supporting a widening |
| Live Context7 / GitHub acceptance | pending Claude's external probes; not claimed passed |

Full output and JSON summary are in `/home/khalid/work/codex-tasks/sol-enforce-0a-evidence/`; source backups are in `/home/khalid/work/codex-tasks/sol-enforce-0a-backup/`. The four skipped tests and the default synthetic transport do not supply live qualification evidence. The external flow script retains raw evidence when PILOT_FLOW_EVIDENCE_DIR is set. The author snapshot includes the concurrent prep accounting patch and earlier concurrent lessons without modifying their contents; accounting was compared byte-for-byte to the re-read backup, excluding only the intentionally changed launcher invocation line. Lessons 282, 283 and 284 were added via sup/add-lesson.sh, one per root cause.

Remaining before enforce: actual Context7 host derivation and successful lookup/registry evidence; the blocked-position GitHub probe; fresh position runtime and production-flow qualification in shell and systemd; exact-head non-author reviews; supervisor append of the new owner block; separately scheduled sknana dependency behavior. P3-4 and the broader legacy case-b dependency/evidence matrix are not claimed fixed here. isolation-mode remains shadow and no enforcement receipt or plan status was advanced.
