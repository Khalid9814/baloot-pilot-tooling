# Baloot 20-min supervisor check (canonical instructions; the trigger prompt only points here)

Device 0b965643-d2f6-4ebe-8692-427f4fa6986e (always pass deviceId). Repo /home/khalid/work/baloot-platform. Autopilot /home/khalid/work/baloot-autopilot3 (A).
Owner is AWAKE: reply in simple Saudi Arabic; every summary gives GMT and Riyadh time (use the digest's RIYADH line, never infer weekdays).
If NOTHING needs action: one short line (time + "ما فيه جديد" + merges count). Details only when there is a decision or a problem.

## Run order
1. FIRST: schedule exactly ONE `mcp__claude-code-remote__send_later` (delay_minutes 20) into the CURRENT supervisor session (session changed 2026-11-02 13:20Z; old triggers trig_01Jf75LF..., trig_01P1abYF... deleted; never re-enable trig_01YJyGvsLNTVRMDPvFDC37vG).
2. `bash A/sup/digest.sh` (timeout_ms 120000). It prints only changes since the last run + a TODO list. "NO ACTION NEEDED" -> stop (one-line reply).
3. Work every TODO line:
   - REVIEW #N -> `bash A/sup/review.sh N` (all mechanical checks + what changed since the last reviewed head + sensitive files).
     Read ONLY the sensitive hunks / changed files it lists (`git diff <mb> <head> -- <file>`). Approve = leave autopilot:prepared and run
     `review.sh N --mark`. Block = append exact guidance to A/baloot-state/guidance-N.md, label needs-fix, remove prepared (+ if it holds the merge
     slot: run the send-back under `flock A/.baloot.lock`: `gh pr ready N --undo`, rm A/baloot-state/{current,fix,reviewed}).
   - CI FAIL #N / ESCALATION N -> `bash A/sup/why.sh N`. Find the ROOT CAUSE (reproduce in a temp worktree with node_modules symlinked from
     the repo; never inside baloot-runs/prep*). Real finding -> exact guidance in guidance-N.md. Non-issue -> ruling + system rule.
     Escalation close-out: `echo 1 > fixcount-N`, mv ESCALATE-N ESCALATE-resolved-N-<ts>, remove label autopilot:escalated.
   - MERGED #N -> queue follow-ups (listing series S2..S5 after each slice; checkout steps 6+6b+6c then 7 after #1712).
   - NO_TASK -> fix the cause at the root (queue text / prompts / scripts).
   - QUEUE LOW -> add items to A/baloot-state/priority-queue.
4. Log supervisor actions to A/baloot-log.txt with `date -u +%FT%TZ`.

## Standing rules
- Roles: Claude = reviewer/supervisor ONLY; Codex = sole author. Owner rule 2026-10-29 (PERMANENT): fix ROOT CAUSES by changing the system
  (prep.sh / premerge.sh / baloot.sh / gate.sh / prompts / queue), never patch; require root-cause fixes from Codex.
- Script edits: atomic replace + backup + chmod --reference + bash -n + diff vs backup.
- Always: docs/audits untouched; every deleted test/assertion needs a stronger replacement or removed code; machine-proof PRs lose 0 proven bindings.
- Never: close PRs without owner approval; production or real money; read/print/change secrets; weaken tests; touch #1699 (owner-held);
  touch Baloot paths, ~/work/wt, ~/work/jobs, baloot-jobs/n8n, ~/work/wt-plan100, PostgreSQL 5432/5433/5434; kill processes except by verified PID.
  Railway is read-only. No model names in commits. Context7 is DISCONTINUED (owner 2026-11-02, baloot-state/OWNER-2026-11-02-NO-CONTEXT7.md): never call it; check library behaviour from the installed package docs/types in node_modules (npm run lib-docs once merged) and the official docs sites, and say so when neither answers.
- Owner direction 2026-10-30: real working journeys + external integrations first. FIRST JOURNEY = LISTING LIFECYCLE (decisions in
  A/baloot-state/pending-listing-lifecycle-series.md, ARCH-FIRST EXEMPT). Queue S2 publish, S3 admin moderation, S4 expiry by package, S5 advertiser
  controls one at a time as 00-listing-sN-*.md after the previous slice merges. If Codex NO_TASKs one for ARCH-FIRST, re-queue with a stronger ruling.
- Next journeys to propose after listings: signup+verification, Moyasar sandbox, contact/chat, featured purchase, invoices. Open owner decisions:
  Apple IAP for featured (3.1.3), provider sandbox accounts, data retention, data residency.
- Pending: after 83 merges wire `npm run test:affected` into gate.sh and require full scope on the slot head; after 96 merges wire
  BALOOT_DEV_CACHE_DIR; after 86b merges queue dead-file deletion slices (backup is live); merge batching dry-run (owner-approved);
  owner to add "Python tests" to branch protection; library plan APPROVED (A/baloot-state/OWNER-2026-10-30-LIBRARIES.md): 80a-80h queued; after 80c merges queue LIB-4, after LIB-4 queue LIB-7 (A/baloot-state/pending-library-followups.md). Owner decided: package durations are elapsed DAYS (N x 24h, UTC), never calendar months (S4).
- The old hourly "Baloot safety-net" trigger was deleted at the 2026-11-02 handover (it pointed to a disabled trigger).

## Model routing (owner 2026-10-30)
Writers: gpt-6-luna. Reviewers: sensitive PRs -> gpt-6.1-sol, routine PRs -> gpt-6.1-terra (A/route-model.sh decides from changed files; terra without a
verdict is repeated with sol). Sensitive = prisma/migrations, auth/OTP/permissions/identity, payments/refunds/webhooks, security scans, PDPL/privacy,
CI workflows, dependency changes (lockfile or package.json versions), lint/git config, supervisor rules, admin proxy, secrets/crypto, or >2500 changed lines.
Emergency switch: touch A/ROUTE_FORCE_SOL sends every review to sol. Compare models with A/sup/model-stats.sh after ~15 PRs each; report
approve/block/fallback counts + fix rounds to the owner. Supervisor (Claude) now runs on Sonnet 5.5 by owner choice (token use): review ALL PRs incl.
payments/permissions on Sonnet, reading sensitive hunks in detail; block rather than guess.

## Load reduction (owner approved 2026-10-30)
- node_modules cache LIVE: A/nm-cache.sh (hard-link copy, key = node version + package-lock hash) used by prep.sh, baloot.sh and gate.sh (admin-web). Entries in /home/khalid/work/baloot-cache/node_modules
  (3 newest per name kept, files read-only). VERIFY at the next check: a run dir npm-ci.log says "nm-cache: HIT" (first run after a lockfile change says "published"). If runs fail with EACCES inside
  node_modules, a tool writes in place: do NOT chmod the cache; add the path to the exclusions in nm-cache.sh or disable by setting BALOOT_NM_CACHE to an empty throwaway dir.
- systemd drop-in for prep slots: Nice=10 CPUWeight=50 IOWeight=50 (merge slot untouched). Remove ~/.config/systemd/user/baloot-autopilot3-prep@.service.d/ + daemon-reload to undo.
- Queue 97-python-test-input-cache (GATE-MERGED 1761) for Codex: after it merges, export BALOOT_PY_TEST_CACHE_DIR=/home/khalid/work/baloot-cache/py-tests in gate.sh (never in CI).
- Measured baseline (load ~17): npm ci 76 s wall / 80 CPU-s / 1.9 GB; HIT 5 s. Python tests ~300% CPU at times (test_launch_plan_coverage.py x3) = biggest consumer.
- LIB-1 Playwright: HELD in A/baloot-state/pending-80a-playwright.md. After the queue item 79z-smoke-use-provided-database becomes a PR and MERGES, copy the pending file to priority-queue/80a-lib-playwright-listing-visual.md with
  line 2 "GATE-MERGED: <that PR number>". Finding for the owner: create-listing is NOT broken; it needs a signed-in customer (OTP). The blocker was the smoke DB guard (port 5433 only).

## PR size rule (owner IDX-040: small PRs, one concern, ~400 changed lines; journal: 600 for code+tests; IDX-015 cap 5,000 for grouped work)
Gate A/pr-size.py (in gate.sh and sup/review.sh): code+tests added+deleted lines vs merge base, generated/evidence/docs/contracts excluded; warn >600, FAIL >1000 unless the branch is in
A/size-exempt-branches.txt. Last 30 merges: median 212, mean 368, p90 680. #1712 (3,860 lines, steps 3+4+5 bundled) is exempt TEMPORARILY until the owner decides (split vs exception): remove its
line from size-exempt-branches.txt as soon as the owner decides. Never exempt without the owner's word.

## Watchdog (owner request 2026-10-30: alert us when a task spins for hours or a PR loops)
A/watchdog.py runs every 10 min (baloot-watchdog.timer, notify-only, no model calls). Rules: slot run >110 min WARN / >150 CRIT (normal ~40, max seen 102); no output for 40/80 min; a PR with >=5 / >=9 fix
rounds in 24h; a PR escalated and resolved >=3 times; no merge for 120/240 min; merge slot held by one PR >45/90 min. Open alerts print in sup/digest.sh ("ALERTS (watchdog)"), history in baloot-state/ALERTS.log.
React: (1) find the ROOT CAUSE (read the run's out.log / evidence; do not just resolve again); (2) for any CRIT or a WARN not seen at the previous check send the owner a short Arabic push with the
PushNotification tool (load it with ToolSearch query "select:PushNotification") and say it in the check summary; (3) a PR with >=3 escalations: ask the owner split-or-stop instead of resolving again;
(4) never kill a run without a verified PID and the owner's word. Telegram (immediate push to the owner's phone) is off until the owner creates ~/.config/baloot-autopilot3/telegram.env (see telegram.env.example there).

## Load governor (owner request 2026-10-30: link all agents so they ease off together)
A/governor.py (baloot-governor.timer, every minute) reads kernel pressure (PSI cpu/memory/io) + load and writes A/baloot-state/load-level: LEVEL green/yellow/red -> slots allowed to START (6/4/2; the queue slot and the merge slot are
never paused) and VITEST_MAX_WORKERS (4/3/2) which prep.sh exports for the whole run (Codex inherits it), gate.sh re-reads before every command, baloot.sh uses for the merge slot. Up is immediate, down needs 3 calm minutes.
Red thresholds: cpu pressure avg60>=40 or load1>=32 or mem>=15 or io>=15; yellow: cpu>=20 or load1>=24 or mem>=5 or io>=5. Log lines "[governor] load level a -> b". Watchdog alerts if red >20 min (WARN) / >60 (CRIT).
Not governed (other projects on this machine, e.g. ~/work/codex-tasks gate.py runs): they only show up as load. To undo: systemctl --user disable --now baloot-governor.timer (agents then fall back to the old load5 rule / 4 workers).

## #1712 split (owner decision 2026-10-30)
Owner chose SPLIT. Guidance written (guidance-1712.md). When #1712 is reduced to PART A and pr-size passes, REMOVE codex/autopilot-10281431-s1 from size-exempt-branches.txt. After A merges queue B from pending-1712-split-BC.md, then C after B merges.

## Queue order rule (owner 2026-10-30)
00-testflight-beta-ios-build-setup is ALWAYS first in the queue until merged (owner top priority: iOS TestFlight build). Then 98a/98b (IAP server verify). After 00 merges tell the owner exactly which placeholders in beta/testflight-config.json he must fill (run `npm run beta:ios:check`).

## Railway server update (owner said «تجاوز» 2026-10-30 17:28Z) — FOLLOW THROUGH EVERY CHECK until done
Project splendid-presence Iwaa abe912e2-db7d-44cf-86c7-1a00ce5c8a05, service Baloot 0079b51a-edbc-4297-a68e-43bf3281ad68, env production 96b407d1-2edf-47a8-b98b-daa62347eaa6.
Source re-connected to Khalid9814/baloot-platform main PINNED to commit 64629c1bce52689116b7a6390edc549174a8286b (all CI green; pinned so merges do NOT auto-deploy production). Deployment 66f3a27e-626b-40d6-8e19-ce91f6f43caa started 17:29:10Z.
preDeployCommand is "npx prisma migrate deploy" (applies the ~25 new migrations). NO DB backup was possible (Railway hides DB credentials from the MCP; owner said no real users).
Verify: list-deployments status SUCCESS; curl https://baloot-production-ea9f.up.railway.app/health and /ready = 200. If FAILED: get-deployment-diagnosis + get-logs (build/deploy, small limit), the old deployment keeps serving if pre-deploy fails; report the cause to the owner in plain Arabic.
Then give the owner the URL for beta/testflight-config.json (item 00-testflight-beta-ios-build-setup) and note AUTH_TEST_OTP_* variables exist on the service (test OTP login for TestFlight testing).

### UPDATE 17:48Z — Railway update FAILED, rolled back
New deployment 66f3a27e (commit 64629c1) built and the migrations ran, but the server CRASHED at start: production env validation requires: AUTH_TEST_OTP_ENABLED=false; exactly one of SMS_PROVIDER_UNIFONIC_ENABLED/SMS_PROVIDER_TWILIO_ENABLED=true; PRIVILEGED_TOTP_ENCRYPTION_KEY; PRIVILEGED_TOTP_KEY_VERSION; SERVICE_AUTH_TOKEN; EMAIL_PROVIDER_POSTMARK_ENABLED (true/false). The old deployment was REMOVED when the new one replaced it, so the server was DOWN 17:32-17:48Z.
Rollback: redeploy of 8dd4ca4b (old code e2e03f1) started as deployment 3e6e5d05 at 17:47:37Z. VERIFY /health=200 at the next check (curl https://baloot-production-ea9f.up.railway.app/health). NOTE the DB now has about 25 NEW migrations applied under the OLD code; if the old code misbehaves, report it.
Source is still PINNED to 64629c1. Do NOT touch variables or redeploy again without the owner deciding: the security-sensitive choices are the owners (test OTP off means real SMS login; needs Unifonic or Twilio enabled and 3 new secrets).

## Root cause of the #1712 escalation loop (found 18:45Z)
premerge.sh regen_generated failed on a REAL generator error (functional-readiness table: route-bound assertions missing in server/tests/e2e/core-advertiser-seeker-journey.e2e.test.ts) but only reported "(regeneration failed)". Fixed: regen_run() keeps the generator error; PREMERGE_CONFLICTS now says "(regeneration failed: <step> :: <error tail>)". Guidance for #1712 rewritten. If another PR escalates with "regeneration failed", read the error text first.

## ROOT CAUSE of the conflict storms (found 18:55Z, fixed in premerge.sh)
PR #1756 (merged 09:41Z) committed .autopilot/pr-body.md and pr-title.txt to main. Every autopilot PR then modified the same tracked files => every PR conflicted with every merge ("real conflicts with main (N files)", "merge commit failed"). Fix: premerge.sh drop_autopilot_meta() removes .autopilot/* from the index during premerge_main/premerge_park/unpark (after the real-conflict verdict, so merge --abort stays clean). Tested on #1784 (rc 0, clean) and #1780 (only the true conflict remains). Queue item 01-untrack-autopilot-metadata cleans main + .gitignore + a guard test.
Watch at the next checks: fewer "conflicts" events; #1784 (TestFlight, owner priority) should be re-prepared and reach the merge slot. NOTE: the digest's .autopilot exclusion in diffs stays.

### CORRECTION 19:06Z — the first premerge fix was incomplete; now fixed and tested slot-faithfully
My first test used a clean tree. The LIVE slot (baloot.sh) overwrites the TRACKED .autopilot/pr-title.txt and pr-body.md BEFORE premerge_main, so git refused the merge ("merge commit failed", main not merged).
Fix: premerge_main/premerge_park are now wrappers: save .autopilot, restore tracked files to HEAD, run the merge logic (_premerge_*_inner), then put the harness copies back. Tested 4 cases on PR heads in temp worktrees:
A dirty tree (slot-like) -> merges, harness files kept; B clean tree -> merges; C real conflict (#1780 library-policy doc) -> rc 1, HEAD unchanged, no merge in progress; D premerge_park -> OK.
LESSON: test harness changes against the harness's real state (dirty tree, extra files), not a clean checkout. My earlier test scripts also wrote user.email=t@t into the Baloot clone config; cleaned (0 user keys now).

## prep-first list (19:14Z)
prep.sh now fixes the PRs listed in baloot-state/prep-first.txt BEFORE older needs-fix PRs (rest keep PR-number order). Contains 1784 (owner top priority: TestFlight). When 1784 merges, REMOVE it from prep-first.txt. prep.sh was replaced atomically (mv) so running instances were not disturbed.
Stall alerts at 19:12Z were checked: slot 1 was reviewing (not stuck, the warning named PR 1762 which merged 18:22Z); two codex execs ran 55-58 min (normal, max seen 102). No action.

## 19:50Z notes
- prep.sh now logs the real git push error ("push failed for #N: <git stderr>") instead of a bare "push failed". #1763 failed to push twice (19:31, 19:32) with NO reason known: at the next check read baloot-log.txt for the new text and root-cause it (suspects: non-fast-forward after a parallel run, pre-push hook, workflow-file permission).
- #1768 (@types/node 24 -> 26 in admin-web) put on autopilot:hold: admin-web runtime is Node 24.x (.nvmrc 24.21.0, engines 24.x); types for Node 26 can accept APIs missing at runtime. Owner decides: close it and ignore @types/node majors above the runtime, or accept. Remove the hold only on owner word.
- Approved (sup-reviewed): #1778 (msw 2.15.0 exact, MIT, transitive MIT/ISC/(MIT OR CC0), postinstall inspected as no-op, onUnhandledRequest error kept), #1761 (real mutation proof + 3 runs, test:python 20 -> 21 commands).
- stalled-5 alert (97 min) NOT resolved: could be stale; slot 5 had a live run dir (gate.log 43 s old at 19:35Z). Re-check at next alert with ps + run dir age.
- prep-first.txt (1784) took effect: #1784 went to preparing at 19:2xZ.

## 19:58Z root-cause fixes in prep.sh (atomic replace, syntax checked)
1. #1763 looped 4x: merging main was clean but the repo PRE-PUSH hook (lefthook server-typecheck) failed on the merged tree; the old code silently dropped the label and repeated. Now a lefthook push failure writes the hook output as evidence and falls through to the normal Codex fix path. (The new push-failed log text is what exposed it.)
2. #1712 escalated 14x: supervisor guidance never reached the conflict-resolution Codex run, and a failing generator after unpark was invisible. Now guidance is copied (not consumed) into the conflict run and the prompt states that every generator must exit 0.
Watch next check: #1763 should show "merged tree fails the pre-push hook; Codex fixing it" then a fix; #1712 should stop escalating.
- 20:00Z owner decided: upgrade #1768 (@types/node 26), app not launched yet. Hold removed, label autopilot:prepared restored. Reviewed (sup-reviewed) earlier at 20a531a9; if head changes the digest will ask again.
- 20:05Z owner: upgrade the Dependabot majors too (#1775 setup-java 6.1.0, #1699 eslint 10.13.0; app not launched). Removed autopilot:hold from #1699 so prep.sh adopts it like the others; #1775 had no hold. Expect Codex (medium effort) to adapt configs; if eslint-config-expo or other plugins do not support ESLint 10, report the exact peer-dependency error to the owner rather than forcing it.

## 20:25Z
- #1784 (TestFlight, owner top priority): pre-review round 2 in progress; reviewer keeps finding new loopback variants of the beta API URL guard => guidance-1784.md written (structural classifier with node:net, table-driven tests). Merge-slot pattern: expect 1-2 more rounds; if it escalates read why.sh first.
- baloot.sh infra regex widened: RemoteDisconnected/Reset/Aborted/Closed/IncompleteRead on 'cannot fetch source comment' count as infrastructure (re-run, not send-back). #1761 had failed CI on that; relabelled autopilot:prepared by hand (content unchanged since the reviewed head).
- Dependabot majors: owner decided to upgrade #1768, #1775, #1699. #1768 prepared but sent back for conflicts at the slot; #1699 DIRTY, #1775 BEHIND (not adopted yet). route-model.sh reads the TRACKED stale .autopilot/pr-title.txt from main in fix runs (wrong title, only affects model routing: harmless but costs sol instead of terra); fixed for good by queue item 01-untrack-autopilot-metadata.

## 20:42Z #1761 CI cancel storm (hypothesis, not proven)
#1761 left the slot again with CANCELLED jobs that ran only 1-3 min (timeouts are 20-25 min, so the harness text "likely hit its timeout-minutes" is wrong) and a failed Security Scans AGGREGATE (it fails when a child was cancelled). Two CI runs existed on the same sha (41119261311 and 41122065698). ci.yml has cancel-in-progress for pull_request events, so baloot.sh re-running cancelled jobs of an OLD run while a NEWER run is in progress can cancel the newer run => cascade. If it repeats: in baloot.sh skip the re-run when any other run for the same sha is in_progress/queued, and fix the misleading text. #1761 relabelled prepared (content unchanged and reviewed). The #1763 hook-loop fix is CONFIRMED working on a live run (20:22Z).

## 21:05Z ROOT CAUSE of the #1761 "checks" loop (proven from the data) — fixed in baloot.sh
gh pr view --json statusCheckRollup holds EVERY check run of EVERY attempt on a head sha (169 entries on #1761; 46 started after 20:30Z). When the slot re-marked #1761 ready on the SAME sha, old FAILED/CANCELLED entries from the earlier attempt made `failed != 0` after ~70 s, the PR went back to draft, and that draft conversion cancelled the fresh CI run (so the jobs show "cancelled" after 1-2 min, not a timeout). The text "likely hit its timeout-minutes" for these is misleading.
Fix: baloot.sh stamps "$S/ready-at-<pr>" ("<sha> <ISO time>") right before `gh pr ready` (both paths) and the required-check rollup now ignores entries with startedAt before that stamp. No stamp for a sha = old behaviour. Syntax checked, jq filter verified on live data; NOT yet seen working on a live slot visit.
Watch: a PR marked ready should now show "waiting for checks" until its own new CI finishes; if a PR with fresh CI is still sent back right after being marked ready, re-read this entry.

## FOCUS MODE (owner «اعتمد» 2026-10-31 00:10 Riyadh) — WIP cap
Why: prepared=0 for ~2 h, 12 autopilot PRs all in needs-fix, main moving every ~15 min so they keep conflicting; merge rate 1.2/h.
What: baloot-state/focus-only.txt (1784, 1788, 1761, 1766, 1763) = the ONLY PRs the fix slots work on (prep.sh); other needs-fix PRs wait (not closed). baloot-state/pause-new-prs (auto-expires after 6 h): no NEW PRs except queue items named 00-*/01-*; Dependabot adoption is off while focus-only.txt exists. prep-first.txt gives the same order. If none of the focus PRs needs a fix the filter is ignored (no permanent idling).
Order: 1784 TestFlight (owner top priority) > 1788 (untrack .autopilot, removes the conflict root cause) > 1761 > 1766 > 1763.
EXIT: as focus PRs merge, remove their numbers from focus-only.txt and prep-first.txt; when all are merged delete focus-only.txt and pause-new-prs. Report to the owner the merge rate before/after (baseline: 14 merges in 12 h = 1.2/h; 239 merges at 19:40Z).
Waiting (not abandoned): 1712 (split decision: reduce to PART A), 1780, 1782, 1768, 1785-1787, Dependabot 1699/1775.
- 00:30 Riyadh CORRECTION: the untrack-.autopilot PR is #1787 (not #1788; 1788 is DB-MIGRATE-DRIFT-CI). focus-only.txt/prep-first.txt fixed to 1784 1787 1761 1766 1763.

## 21:50Z baloot.sh: re-run guard + honest cancelled text (answer to the #1761 CI-owner note)
Receipt: the owner forwarded a note that #1761 is repeatedly flipped ready -> draft on the SAME sha, runs cancelled before finishing, the CI concurrency rule (ci.yml L20-25, cancel-in-progress for pull_request) cancels the previous run, and asks that state changes and re-runs be coordinated and one justified verification cycle completed WITHOUT counting cancelled/skipped as success.
Done: (1) stale-result filter via ready-at stamp (earlier today); (2) NEW: the timeout re-run is skipped while any run on the sha is queued/in_progress; (3) NEW: wording of cancelled jobs no longer claims a timeout. green still requires every required check SUCCESS (or ALL its runs SKIPPED/NEUTRAL = GitHub semantics) and any CANCELLED/FAILURE after the ready stamp sends the PR back; evaluation happens only after the PR is ready (never on a draft).
Still to do: one clean live cycle for #1761 (ready once, wait for its own CI, merge or genuine failure). Not yet observed.

## 22:10Z dependency found: #1763 waits for #1782
#1763's last blocker is the real-browser smoke report for /listing-policy (227 expected, 224 recorded). Producing it needs `npm run smoke:local -- --browser`, whose runner on main only accepts a DB on 127.0.0.1:5433; PR #1782 lets it reuse the provisioned disposable DB. So focus is now: 1784 (TestFlight), 1787 (untrack .autopilot), 1782 (smoke DB), 1761. #1766 is in the merge slot. #1763 is parked (guidance-1763.md ROUND-6 ready, escalation cleared); put it back into focus-only.txt/prep-first.txt when #1782 merges. Chrome is at /usr/bin/google-chrome (PLAYWRIGHT_CHROMIUM_EXECUTABLE).
#1766 approved (both P1s verified in code: deadline starts before open_url, Content-Length stop, tests for slow headers/DNS/closed socket).

## 22:25Z #1766 merge-slot BLOCK was right and I was wrong to approve it by reading only
Reproduced by the slot reviewer: default HTTPS path crashes (`TrackedHTTPSHandler` has no `_check_hostname`) because all tests inject a fake opener. LESSON for review.sh/my reviews: for scripts that talk to the network or parse real library objects, RUN the default path once (python3 -c) before approving; approval by diff-reading is not enough. guidance-1766.md ROUND-6 = simplify to urlopen in a daemon thread + a default-opener test. Focus list is now 1784, 1766, 1787, 1782, 1761 (1763 parked until 1782 merges).

## 22:35Z
- #1787 (untrack .autopilot) verified directly (PR head tracks no .autopilot, deletes the 2 files from main, .gitignore + hygiene test) and approved; it holds the merge slot. When it merges: REMOVE 1787 from focus-only.txt/prep-first.txt and tell the owner the conflict root cause is gone from main.
- #1784 escalated after 3 rounds but the reviewer marks ALL previous findings FIXED; only a NEW P1 (tldts import in the EAS pre-install hook). guidance-1784 ROUND-4 written (zero third-party imports in a pre-install hook, empty-dir tests).
- #1761 escalated: pre-sync assertions FIXED, mutation evidence did not reach the assertions; guidance ROUND-6 (helper + 4 deterministic mutations).
Both escalations cleared.

## 22:35Z FIRST MERGE after the stall: #1787 (untrack .autopilot) MERGED (main a9c810375). The ready-at stamp worked on a live visit (marked ready 22:24:07Z, "waiting for checks" ~11 min, no premature send-back, merge 22:35:21Z). Focus list now 1784 1766 1782 1761. Next in line: #1788 (DB-MIGRATE-DRIFT-CI, pre-review approved 22:32Z), #1789 (agents scoped context, in pre-review; it started 20:55Z before the pause, not a leak).
Owner order: keep following until 2 merges and the slot cycles normally. After the 2nd merge report to the owner.
- 22:40Z #1788 (prisma drift CI) approved: schema edits only align names/relations with existing migrations (no new migration); allowlist has 1 documented DropIndex; the new CI drift check must pass on its head (watch Quality gates).

## 22:45Z merge #240 counted (1787). #1788 sent back at 22:40 by the Codex bot on the DRAFT (before CI): schema @unique(map) breaks server/tests/break-glass-security-outbox-scope.test.ts:70 (literal schema substring). guidance-1788.md written (run ALL schema-reading tests, update assertions to equal-or-stronger). Focus order now: 1788 1784 1766 1782 1761. Goal: 2nd merge = #1788.
- 23:20Z #1761 approved after RUNNING the helper tests (5 ok; my own mutation broke exactly 1) and reading _build_fixture_case (pre-sync snapshot + coverage check happen before the sync). In the merge slot since 23:09Z waiting for the Codex bot; CI next. #1766: code verified by the slot reviewer (32 tests, 2 mutations), only a P2 evidence-literal-output item left; round 3 running.

## 23:36Z 2nd MERGE: #1761 merged 23:32:02Z (241/1000) — went ready 23:17:08Z, waited ~14 min for CI, one review thread auto-resolved, merged. Both merges since the stall (#1787 22:35Z, #1761 23:32Z) passed through the ready-at stamp logic without a false send-back. Focus list now: 1788 1784 1766 1782 1780 (1761 removed; 1780 added as the next near-done PR). #1763 stays parked until #1782 merges. Gap between merges ~57 min; pipeline is flowing but fix rounds (40-75 min) are the pace limiter. Keep following until a 3rd merge or the owner says stop.

## 23:52Z reviews (all verified by RUNNING, lesson applied)
- #1784 TestFlight: ran the EAS pre-install hook from an EMPTY dir: public https (incl. the Railway host) rc0; http/localhost/127.0.0.2/192.168/::ffff:7f00:1/.local/empty rc1; non-beta profiles rc0; no new dependency. Approved. It holds the merge slot since 23:34Z (ready, CI running).
- #1766: 32 unit tests ok; default-opener test against a local server returned the JSON (my first try failed because API_ROOT needs a trailing slash: my harness bug, not the PR). Approved.
- #1782: smoke DB guard still loopback + baloot_tmp_* + port 5433 or (BALOOT_DISPOSABLE_DATABASE=1 and 56400-56499); matches the #1745 ruling; runtime env guard unchanged. Approved. After it merges: put #1763 back into focus-only.txt + prep-first.txt (its last blocker is the real-browser smoke report, now possible).

## 23:52Z #1784 sent back by the MERGE-SLOT reviewer (after CI passed): beta profile lacks SENTRY_DISABLE_AUTO_UPLOAD (preview has it; the EAS "preview" environment does not inherit profile env) -> guidance-1784 ROUND-5. My own run of the hook did not cover eas.json parity: next time diff the new profile against its sibling profiles before approving.

## 00:15Z #1766 CI failed on CodeQL in its NEW TEST file (HIGH insecure SSL context line ~419 + notice empty except ~450); code itself verified good. guidance ROUND-7 written, escalation cleared. LESSON: new test helpers that build SSL contexts trip CodeQL; ask for minimum_version=TLSv1_2 up front.

## 00:23Z approvals after RUNNING tests
- #1788: break-glass outbox + 2 new config tests: 3 files / 14 tests pass on the PR head (the 3 DB-backed integration files need a DB + generated client; CI covers them).
- #1780: phone-utils + saudi-phone-number + customer-web-import-closure: 3 files / 27 tests pass with libphonenumber-js 1.13.15 (MIT) layered in; package.json pins 1.13.15, lockfile integrity matches the npm tarball prefix.
- #1766 got ROUND-7 (CodeQL in its new test file). #1780 is in the merge slot (CI running since 00:02Z). #1788 prepared, waiting for the slot.

## 00:35Z #1780 MERGED 00:24:02Z (242, 3rd merge since the stall). Focus: 1788 1784 1766 1782.
#1788 (00:28:17Z) and #1782 (00:26:22Z) were sent back by the SLOT as "conflicts" within 6-8 s. Slot clone state showed HEAD = a LOCAL merge commit of origin/main (premerge succeeded) that was never pushed: the old code  swallowed a failing push (pre-push hook?), the slot carried on, GitHub still said CONFLICTING. Fixes in baloot.sh: (1) a failed slot push is now logged with the git/hook output and the PR is sent back with that output as evidence; (2) the DIRTY check waits up to 10 min if the REMOTE head already contains main (GitHub mergeability lag). Root reason of the push failure: being checked (see /tmp/hook1788.out).

## STANDING ITEM (owner order 2026-10-31): SERENA ROLLOUT
Every check: read baloot-state/SERENA-ROLLOUT.md, advance the next phase if its condition is met (Phase 0 = PR #1803 merged), update the status line, and mention it in one line of the owner report. Never enable Serena on a slot before Phase 1 is proven on a clean clone. Do not stop following it until Phase 4 is DONE (permanent use in tasks, 5 merged PRs, effect measured).

## PROFILE SIMPLIFY (owner «اعتمد» 2026-11-02 ~13:38Z) — FOLLOW EVERY CHECK until done
Queued 00-f-sessions-revoke-others (user sign-out of all other devices; auth-sensitive: read the route, service, tests yourself). As soon as its PR number exists: copy baloot-state/pending-00-profile-simplify.md to baloot-state/priority-queue/00-g-profile-simplify.md and insert line 2 'GATE-MERGED: <that PR>'. Review the profile PR against the owner's list: seeker never sees إعلاناتي, إعلاناتي+عقاراتي merged, sessions/devices UI removed, support/privacy/notifications/sign-out-all inside settings, no technical wording.

## ADD-LISTING PARITY SERIES (owner «اعتمد» 2026-11-02 ~14:10Z) — FOLLOW EVERY CHECK until AL-9 merges
Plan + owner decisions: baloot-state/pending-add-listing-parity-series.md; design reference baloot-state/design/riyadh-portal-map-58.html. AL-1 queued (00-i). When AL-N has a PR number, queue AL-(N+1) from the plan with GATE-MERGED on it. Review each against the prototype DATA/DEPS for that slice; exclude off-plan/projects/video; 'تحت الإنشاء' allowed for single property; Google is the only map/geocoding provider.
Slice order after AL-1: AL-L (licence numbers: Codex design proposal FIRST, PR on autopilot:hold, bring the proposal to the owner in Arabic, implement only after his OK) -> AL-R (exact-location reveal per contacting seeker) -> AL-2 .. AL-9.

## PUSH NOTIFICATIONS (owner 2026-11-02 ~15:35Z, baloot-state/OWNER-2026-11-02-PUSH-NOTIFICATIONS.md)
00-j queued (Expo provider). When its PR number exists: copy baloot-state/pending-00-k-admin-push-composer.md to priority-queue/00-k-admin-push-composer.md with line 2 'GATE-MERGED: <00-j PR>'. Review payload minimisation strictly. Remind the owner to approve the Terms/Privacy sentence from the 00-j evidence.

## STANDING RULE (owner 2026-11-02 ~16:10Z): every owner decision and every task I queue must also reach the GOVERNED ROADMAP in the repo
File-only records in baloot-state are not enough. After each new owner decision or new 00-* queue item, queue (or extend the next) Codex docs task that records it in data/owner_decision_defaults.json and/or the launch registries via their generators (pattern: 00-m-roadmap-record-owner-decisions-<date>.md). At each check, list decisions not yet recorded in the roadmap and queue them.
E2E-6 (owner approved ~16:12Z): when 00-i2 (AL-1B) has a PR number, copy baloot-state/pending-00-n-e2e6-add-listing-journey.md to priority-queue/00-n-e2e6-add-listing-journey.md with line 2 'GATE-MERGED: <that PR>'. Every later AL slice must extend the journey.
When 00-p evidence lands: bring the owner the Arabic list of items needing his decision or external accounts.
RATINGS (owner 2026-11-02 ~18:15Z): when 00-q S2 (broker directory) has a PR number, copy baloot-state/pending-00-r-advertiser-ratings.md to priority-queue/00-r-advertiser-ratings.md with line 2 'GATE-MERGED: <that PR>'. (roadmap item already given to #1873)
00-m roadmap PR = #1873: items 17-22 delivered as guidance-1873.md (2026-11-02 18:10Z). Future owner decisions: next roadmap-record task.

## OWNER GATE (2026-11-02 ~18:20Z): review threads BEFORE ready
Every review thread (bot, CodeQL, human) must be answered with evidence and resolved BEFORE a PR becomes ready; technical fixes do not replace closing the threads. baloot.sh now runs handle_threads before both `gh pr ready` paths. My own reviews: before `review.sh N --mark`, list open threads (gh api graphql reviewThreads) and do not mark while any is unanswered/unresolved; say so in the log line. A test whose expectations a ruling says must not change: verify `git diff origin/main <head> -- <test>` is empty before approving.

## HEAVY CHECKS: TWO AT A TIME since ~21:55Z (was one; owner 2026-11-02 ~19:45Z, baloot-state/OWNER-2026-11-02-ONE-CHECK-PER-PROJECT.md)
All Baloot local gates are serialized by gate.sh (flock .gate.lock). The SUPERVISOR's own verification runs (vitest/tsc/npm ci/db:generate in temp worktrees) MUST also take a slot: `bash /home/khalid/work/baloot-autopilot3/heavy.sh <command>`. Baloot gets its own single slot via its own supervisor; do not touch it. Measure merge rate vs 1.3/h baseline after ~2 h and report.
PUSH slices 2-3: DONE 20:20Z (queued 00-j2 after #1871 merged). Was: when #1871 merges, copy baloot-state/pending-00-j2-push-integration.md to priority-queue/00-j2-push-integration.md with line 2 'GATE-MERGED: 1871'. Listing series: S3 queued 19:40Z after #1856; queue S4 after S3 merges, S5 after S4.

CI-JOB-TIMEOUTS-001 (owner asked the SUPERVISOR to implement it himself, 2026-11-02 ~20:45Z): branch claude/baloot-handover-2026-hw8kwq (pushed 9e9468f, 3 files vs main). Validation queued on the gate lock: /tmp/cit.sh -> /tmp/cit.log (vitest, mutation, generators). When DONE: if generators changed files (/tmp/cit-generated.diff), apply them on the branch from the cloud session, push, then open the PR (owner asked), subscribe to it, and report.
CI-JOB-TIMEOUTS-001 DONE: #1877 merged 2026-11-02 22:31Z (CI wall time 16.1 -> 11.8 min measured on its own run). Re-measure CI wall time on the next 3 merges and report.
BACK-NAV: slice 1 #1874 approved 22:38Z; slice 2 queued (00-o2, GATE-MERGED 1874); when slice 2 has a PR number copy baloot-state/pending-00-o3-back-nav-swipe.md to priority-queue/00-o3-back-nav-swipe.md with line 2 'GATE-MERGED: <that PR>'.

## PUSH-HOOK LOSS (root fix 2026-11-03 00:40Z)
prep.sh new-PR push used to log a bare "push failed" and drop the priority task when the pre-push hook (server-typecheck) rejected it: S3 moderation (22:04Z) and push slices 2-3 (22:36Z) were lost. Now: hook output -> .autopilot/push-hook-failure.log + log line, one Codex fix round, retry, else re-queue (cap 2). Re-queued: 00-listing-s3-moderation-retry, 00-j2. Watch the log for "push failed (try" and confirm both tasks get PRs. Open question for the morning: why did the local gate pass while server-typecheck fails (gate gave up on infra at 22:35Z and still pushed).

## OWNER ORDER 2026-11-03 ~08:50Z: gpt-6.1-sol STOPPED completely (token cost). All reviews (pre-review, merge-slot, fallback) use gpt-6.1-terra. Do not reintroduce sol.

## OWNER 2026-11-04 20:05Z
Manual PR review is replaced by the live auto-reviewer (baloot-autoreview.sh, Sonnet). The supervisor does NOT run review.sh/fullcheck per PR any more: it manages, watches autoreview/autoreview.log and logs/, verifies verdict quality on samples, and fixes root causes (pipeline, scripts, CI cost, stuck PRs).

## LESSON 2026-11-04 22:27Z
Atomic replace via os.replace of a fresh file drops the execute bit (baloot.sh -> systemd 203/EXEC, merge slot down 22:08-22:27Z). Always edit autopilot scripts with sup/atomic_edit.py (keeps mode + bash -n), then check `ls -l` and `systemctl --user is-failed baloot-autopilot3-main` within 2 minutes.
LESSON 2026-11-05: governor.py is Python, atomic_edit.py only syntax-checks .sh — run python3 -m py_compile on a copy before replacing .py files.

## Standing rules added 2026-11-06 (owner: «هذي دايم تتكرر اكتبها كتعليمات دائمه»)
- Conflict escalations: generated files (README counters, package manifest, module-inventory, code-map, docs/roadmap tables, OpenAPI JSON, theme/feedback inventories) -> take origin/main's version and REGENERATE with the repo generators; hand-written files (endpoint registries, route lists, locale JSON, shared types) -> keep BOTH sides. The same rule is now built into prep.sh's conflict prompt (STANDING CONFLICT RULE), so most conflicts should no longer escalate.
- Handling ANY escalation = write baloot-state/guidance-N.md + move ESCALATE-N to ESCALATE-N.handled-<ts> + `gh pr edit N --remove-label autopilot:escalated`. Without removing the label prep.sh skips the PR forever (lesson 2026-11-06: #1962/#1966/#1974 sat idle for hours).
- Codex Cloud from this device: only Legacy environments work with the CLI; Baloot Legacy env id 69fcc67530ec8191ae444da974520d44; always pass --branch main (the local checkout is stale and must not be updated).
- OWNER RULE 2026-11-06 («اي شي يتصعدلك بشكل متكرر وله حل واضح المفترض يكتب بتعلمات الوكيل علشان مايكررها»): after handling ANY escalation, ask "has this class happened before, or is the fix generic?" If yes, add ONE numbered line to rules/standing-lessons.md (it is appended to EVERY Codex run by codex_run in prep.sh and baloot.sh), and if the reviewer should catch it, add it to autoreview/cloud/system.md + RULE UPDATE to R1-R3. Log the new lesson in baloot-log.txt and tell the owner in one line. Keep the file short: merge or replace older lines instead of piling up.
- (2026-11-07) Queue items: the Codex slots can NOT read baloot-state/ files. Always quote owner decisions verbatim inside the queue item itself; never point the slot at an baloot-state path as its only source (PROFILE-VERIFICATION NO_TASK x3).

## Library admission exception review (LIB-E)

An `exception` row in `LIBRARY_ADMISSION` requires an independent non-author
review before merge. Check each named candidate library against the stated API
need, verify the cited specification and the named edge-case and bypass tests,
and record the exact-head approval receipt:

`LIBRARY_ADMISSION_EXCEPTION: APPROVED | <exact entry> | <reviewed head sha>`

The receipt must name the exact reviewed head.
Rejection or a missing receipt blocks merge approval.
Renew the receipt after any head change.
