# Documented Telegram owner approvals

This tooling is shipped with **both** channels enabled. A missing
`baloot-state/owner-approval-mode` also means `both`. Nothing installs a service,
reads the live configuration during tests, or activates `telegram-only`.

## Supervisor and owner

Use the exact canonical question already required by the target gate:

```bash
sup/owner-ask.sh 'QUEUE-NEW' 'Approve QUEUE-NEW?'
sup/owner-ask.sh 'PLAN-SCOPE S1' 'Approve plan scope for S1 EXPECTED_FILES: ["docs/x.md"]?'
sup/owner-ask.sh "MERGE-APPROVAL pr=#7 head=$head" "Merge #7 head=${head:0:12}?"
```

The key identifies one immutable question. Reusing it with different question
bytes refuses. For a later decision about the same subject, use a fresh key
that still names the subject, e.g. `PLAN-SCOPE S1 request=2`; exact MERGE/GITHUB
keys must retain their fixed field contract (do not add a suffix). A later merge
request therefore needs a changed head. This initial version does not support
asking the same exact merge tuple again after a refusal.

The owner presses **اعتمد** or **لا** in the private bot chat for authority and
choice questions (`DeliveryMethods.ask` in `sup/owner_telegram_parts/delivery.py`).
Substantive free-text replies are accepted only as a reply to the exact sent
question, in the owner chat, before it has been answered. Authority/choice
questions reject typed answers, as do bare acknowledgments and non-substantive
affirmations (`ConsumptionMethods.typed_reply` in
`sup/owner_telegram_parts/consumption.py`; `text_answer` in
`sup/owner_channel.py`). Typed text is recorded as a text answer, not classified
here as approval or refusal; the canonical answer forms are one registry (`callback_answers` in `sup/owner_channel.py`). Forwarded messages, other
users/chats, mismatched messages/nonces, edited questions and repeated answers
do not create evidence: a typed answer must be a reply from the owner chat to the
exact sent question (`ConsumptionMethods.typed_reply` in
`sup/owner_telegram_parts/consumption.py`; `require` in `sup/owner_channel.py`). The receipt shows the recorded answer and ledger
line (`ConsumptionMethods.notify` in
`sup/owner_telegram_parts/consumption.py`).

An affirmative canonical existing-PR scope question is now applied by the pilot:

```text
Add to EXPECTED_FILES for Khalid9814/baloot-platform #1726: ["scripts/a.py", "scripts/b.py"]?
```

Only this exact form (positive PR number, nonempty sorted list serialized by
`json.dumps(sorted(paths))`) selects the fixed PR-scope applier. Dispatch never
uses the request key or typed text. The grant verifier still validates every
path and the latest owner authority. `لا` is recorded as a negative decision,
creates no grant, releases nothing, and receives an explicit refusal receipt.

After **every** recorded answer, the pilot sends plain text containing its
ledger line, verified chain block count, and full head digest. Only a successful
send with matching message/chat/text can be checkpointed using
`owner-ledger-chain.py checkpoint --expected-head <head> --echo-reference
"telegram message_id=<id>"`. Failed echoes/checkpoints log and retry on the next
poll; no scope application occurs before the checkpoint. A completed echo is
persisted and reused when only checkpoint recording needs retrying.

For an approved PR scope, the pilot atomically publishes
`baloot-state/owner-scope-<pr>` with `evidence_url`, `operation`, `paths`, `pr`,
and `repo`. It executes the exact embedded `PYGRANT` Python from the live
`prep.sh` `owner_grant` function, passing the same state, repository and evidence
paths; it never sources `prep.sh` or keeps another verifier implementation.
Only successful verification permits renaming an open `ESCALATE-<pr>` to
`ESCALATE-<pr>.handled-telegram-<update_id>`, then invoking
`bash sup/unhold.sh <pr> needs-fix`. Missing/symlinked escalations refuse release.
Verification failures preserve the open escalation and hold and log the reason
locally (`ApplicationMethods.apply_scope` and `ConsumptionMethods.complete` in
`sup/owner_telegram_parts/application.py` and `consumption.py`). The owner sees
sanitized Arabic result text, with only allowlisted numeric diagnostics, never
the raw command reason (`result_message` in `sup/owner_telegram.py`;
`ConsumptionMethods.notify_result` in
`sup/owner_telegram_parts/consumption.py`).
The grant record may remain on verification failure; consumers must still run
`owner_grant` and cannot treat its presence as authority.

Duplicate callbacks and restarts do not reapply completed decisions
(`ConsumptionMethods.complete` in `sup/owner_telegram_parts/consumption.py`).
Release intent is persisted before renaming/calling unhold; a crash or uncertain
mutation requires read-only reconciliation and is never automatically replayed
against a possibly newer incident (`ApplicationMethods.release` in
`sup/owner_telegram_parts/application.py`; `RecoveryMethods.reconcile_release`
in `sup/owner_telegram_parts/recovery.py`). A non-deferred application failure
is terminal for that answer; after its cause is fixed, reconcile local state and
ask a fresh question with a fresh immutable key (`ConsumptionMethods.complete`
and `DeliveryMethods.ask` in `sup/owner_telegram_parts/consumption.py` and
`delivery.py`). A deferred release (`unhold.sh` exit 3), for continuation and
scope questions alike, stays pending and is retried with backoff (parked up to
3600 s and re-armed; the owner gets one exhausted notice) and reconciled; it does
not require a new question solely because the release was deferred
(`ContinuationMethods.deferred_release`, `park_release`, `renewable_release` and
`ContinuationMethods.consume_continue` in
`sup/owner_telegram_parts/continuation.py`). When tooling code generation is
unavailable, the release is deferred and retried under the same identity once
it is restored (`ContinuationMethods.release_generation` in
`sup/owner_telegram_parts/continuation.py`). A release is marked applied only
after generation and GitHub state checks (`ApplicationMethods.release` in
`sup/owner_telegram_parts/application.py`; `RecoveryMethods.reconcile_release`
in `sup/owner_telegram_parts/recovery.py`).

The fixed PR-scope applier and deferred continuation applier are selected only
by canonical question bytes (`APPLIERS` in `sup/owner_telegram.py`). A positive
continuation consumes its checkpoint and allowance grant, advances the lifecycle,
and attempts release (`ContinuationMethods.consume_continue` in
`sup/owner_telegram_parts/continuation.py`). Previously recorded affirmative
continuation answers are inventoried and backfilled from the verified chain;
only canonical `اعتمد` answers are eligible for application
(`PollingMethods.backfill_continuations` in
`sup/owner_telegram_parts/polling.py`).

**Recovery:** `PollingMethods.backfill_continuations` scans the chain on polling
and backfills legacy continuation records. An ambiguous continuation delivery
whose outbox entry exists is marked uncertain and raises on every poll instead of
resending; with no outbox entry for the key, the same key is retried;
`PollingMethods.ask_stopped_continuations` audits `continue-ask-refused`
(`ask_stopped` in `sup/owner_continuation.py` and
`PollingMethods.ask_stopped_continuations` in
`sup/owner_telegram_parts/polling.py`). For an ambiguous release, polling uses
the durable release journal, incident binding, local receipt, lifecycle and
GitHub readback to reconcile without repeating the mutation
(`RecoveryMethods.reconcile_release` in
`sup/owner_telegram_parts/recovery.py`). The operator-only `retry-release`
command may re-arm the existing approved decision only after the original
unhold is quiesced and unchanged held labels are proven; normal checks then run
again (`RecoveryMethods.retry_release` in
`sup/owner_telegram_parts/recovery.py`). **A3-07 remains open**; this guide
states current behavior only. No merge is performed (`sup/owner_telegram.py`).

Questions are sent as exact plain text (no parse mode), with a 3900 UTF-16-unit
limit to leave room for the receipt. Ledger fields must be single lines without
control characters or nested guillemets; they are refused rather than rewritten.
Canonical positive-action validation remains in the existing gate consumers.

## Packet debate choices

The agreement producer keeps round 1 independent, then runs at most four isolated
revision rounds. `revision.json` gives both writers the same previous positions
and pilot scope. Contract values normalize whitespace; question-free aliases
normalize to `none`. Pilot identity/branch keys and effective EXPECTED_FILES are
excluded from debate. Missing effective scope fails closed.

After round 5, `ESCALATE-agreement-<SID>` contains the canonical question, an Arabic
field-by-field comparison and both latest positions. The immutable attempt contains
`owner-A.md` (Codex), `owner-B.md` (Claude), and `owner-candidates.json`, which binds
the slice, base, inputs hash and both packet sha256 values. The supervisor uses the
same outbox API (never sends Bot API requests itself):

```python
Bridge(state, ledger, chain, plan).ask(
    'PACKET-SELECTION <SID> sha256=<sha256 of owner-candidates.json>',
    'Choose packet for <SID>: A (Codex) or B (Claude)?')
```

Equivalently, use `owner-ask.sh KEY QUESTION` with those exact bytes. The private
chat displays **A (Codex)** / **B (Claude)**; it records verbatim `A` / `B` through
the same nonce, message, archive and chained ledger path. Ordinary questions retain
**اعتمد** / **لا**. Typed answers to choice and packet questions are refused. The artifact hash lives in the
immutable question key and chained subject; a later attempt requires its own key.
Consult the escalation/candidate artifacts when deciding. No choice changes scope
or authorizes a merge. The latest applicable chained selection must bind this exact
artifact; malformed, superseded, wrong-hash or unverifiable records refuse.

The next producer tick replays all five rounds and the selected packet, then asks
both agents for explicit assent to its exact bytes and runs the unchanged local
validation, dry run and publication. Unresolved owner/game questions still block
publication. Outbox delivery failures retain `owner-decision` with a delivery error;
normal repeated ticks reuse the durable key and never start a sixth round.

Deployment note: existing legacy `escalated` entries keep their original cache
hold. Use the producer's existing `--retry` once for such a slice to start its first
debate after installing this tooling. An active `owner-decision` debate always
resumes its five saved rounds, including with `--retry`; it cannot start round 6.

## Runtime configuration

### Opt-in owner-request delivery

Opt in only after the canonical owner-ask runtime entry is installed: create the
regular marker `<state>/owner-ask.enabled` in the pilot's `baloot-state` directory.
Remove that marker to return new GITHUB-APPROVAL and MERGE-APPROVAL requests to
the legacy supervisor wake. A request keeps the channel selected on its first
dispatch, even if the marker changes while delivery is pending. OWN-RULESET-PRE
continues to use the legacy wake. For MERGE-APPROVAL the canonical Arabic bytes
are `تدمج #N head=<h12>؟`; the immutable key binds the full head.

The operator provisions `/home/khalid/.config/baloot-autopilot/telegram.env`
as a regular, non-symlink file owned by the service UID with mode **600**. It
contains only `TELEGRAM_BOT_TOKEN=...` and `TELEGRAM_CHAT_ID=<positive owner user
ID>`. The owner must have started the bot's private chat. The parser accepts
optional matching quotes, never executes shell, rejects duplicates, and checks
permissions before reading contents. Config errors fail closed into the audit
log. No exception body, token, Bot API URL, or free-text update enters logs.

Use a dedicated bot with no webhook and no competing getUpdates consumer. The
poller persists a nonnegative offset and requests callbacks plus messages (so
typed replies can be recorded or explicitly refused). Updates expire at Telegram if the poller
stays offline too long; consult the [Bot API documentation](https://core.telegram.org/bots/api#getupdates).

## Install the user unit (operator action; not performed by this change)

After deploying the tooling to its intended pilot directory:

```bash
pilot=/path/to/installed/pilot
mkdir -p "$pilot/baloot-state" "$HOME/.config/systemd/user"
sed "s|@PILOT_ROOT@|$pilot|g" "$pilot/sup/systemd/baloot-owner-telegram.service.in" \
  > "$HOME/.config/systemd/user/baloot-owner-telegram.service"
systemctl --user daemon-reload
systemctl --user enable --now baloot-owner-telegram.service
journalctl --user -u baloot-owner-telegram.service
```

The template does not source an EnvironmentFile; Python validates config at
runtime. Verify systemd supports these sandbox directives on the target host.
The unit needs writable access to the existing ledger/chain directory, its lock
and recovery journal, and pilot `baloot-state`, plus append access to `baloot-log.txt` and the existing
`.prep-claim.lock` for the scope release path. `unhold.sh` retains its existing
exact-sync, worker/lifecycle and label checks and makes the GitHub calls.

## Supervisor rollout and live verification

The author does not restart services. For an existing installed unit with the
older write allowlist, the supervisor must add the two paths **before** restart:

```bash
mkdir -p ~/.config/systemd/user/baloot-owner-telegram.service.d
cp /home/khalid/work/codex-tasks/tg-apply/poller-write-paths.conf \
  ~/.config/systemd/user/baloot-owner-telegram.service.d/write-paths.conf
systemctl --user daemon-reload
systemctl --user restart baloot-owner-telegram.service
```

The prepared drop-in only extends the write allowlist; the template has the same
paths for new installations. Both named files already exist in the live pilot.
Do not run a second production poller for verification or read bot credentials.
On the next genuine owner scope approval (ask a fresh key if it was already
answered), verify in order:

1. The owner sees the line/count/full-head echo and the application result.
2. `owner-answers.chain.tsv.checkpoint.json` cites that head and
   `telegram message_id=<id>`; the poller state has `checkpoint_recorded: true`.
3. `owner-scope-1726` pins the new ledger line and exact approved paths; the
   corresponding `owner-grants/scope-1726-*.json` matches it.
4. Audit events for that line progress through `recorded`,
   `checkpoint-recorded`, `scope-verified`, `scope-applied`; state says
   `application: applied`. The escalation is `.handled-telegram-<update_id>`.
5. `gh pr view 1726 -R Khalid9814/baloot-platform --json labels` shows
   `autopilot:needs-fix` and no hold/escalated labels. Release can legitimately
   refuse if exact sync, worker or lifecycle checks fail; inspect the recorded
   reason in `baloot-log.txt`/audit and reconcile before requesting again.

Offline tests use only disposable config/state and `FakeTransport`; unhold is
mocked. They do not prove Telegram or GitHub availability on the live service.

## Mode switch

Only when the owner/operator elects to require Telegram for new decisions:

```bash
python3 sup/owner_telegram.py mode telegram-only
```

This records the current verified chain length/head in
`owner-approval-cutover.json` **before** publishing `owner-approval-mode`.
Existing prefix blocks retain their status; new cited blocks require a valid
TELEGRAM marker and byte-matching archived update. A manually written
`telegram-only` without the cutover anchor fails closed. `mode both` restores
both-channel admission; a later switch back to Telegram keeps the first anchor,
so post-cutover manual blocks never become grandfathered by toggling modes.
Never remove/recreate the cutover file. No switch is executed during install or
tests against real state. Provider snapshots include mode, cutover and archive
bytes for deterministic evidence replay.

## Durability and operational limits

* `owner-telegram-state.json` is the protected outbox, nonce/hash/message binding,
  offset, pending decision and receipt. `.owner-telegram.lock` serializes pollers
  and asks. State and JSON archives are written mode 600 with fsync.
* `owner-telegram/<update_id>.json` preserves each exact raw JSON update object
  from the getUpdates response, including its internal whitespace. It is
  exclusively created and is never overwritten. Fixture transports serialize
  dict fixtures once; real transport preserves the wire substring.
* `owner-telegram.audit.jsonl` contains safe event/reason/identifier metadata,
  never config or raw updates. Archives contain owner metadata: protect backups.
* The watchdog raises a WARN alert for an owner operation stalled 15 minutes or
  more and for an unreconciled delivery (never resend), reading only
  `owner-telegram-state.json` (`collect` in
  `sup/watchdog_parts/owner_operations.py`).
* `owner-record.sh` and Telegram share `owner_record.py`, the existing lock name,
  CHAIN inventory/append/verify, and a recoverable append journal. A crash between
  ledger and chain writes is completed from the journal on the next record.
  Corrupt/foreign partial writes refuse and need operator investigation. Keep
  all ledger writers on this shared path.
* After an accepted decision, failed callback acknowledgement/message edits
  retry on later polls; they cannot append another owner block. Telegram may
  expire an acknowledgement; the ledger/archive remain authoritative.
* Explicit HTTP 429/5xx receive at most four attempts with bounded delay. Other
  HTTP errors and network failures never automatically resend a question.
  A crash after sending but before persisting its message ID leaves `sending`;
  failed sends leave `uncertain`. Both require operator reconciliation. Do not
  delete those entries to retry blindly.
* **Telegram has no sendMessage idempotency key.** Strict remote exactly-once
  delivery cannot be guaranteed after an ambiguous server-side 5xx, response
  loss or host crash. Durable outbox deduplication prevents normal repeated
  sends; explicit 429/5xx retries can still duplicate a remote message. Only the
  persisted successful message ID can approve anything.
* **The chain/archive are evidence, not a separate security principal.** An
  agent with the same UID and unrestricted write access to tooling/state can
  fabricate JSON, recompute hashes, alter mode, or replace the verifier. A Bot
  API update is not Telegram-signed proof. The stated checks prevent callback
  spoof/replay through this receiver; preventing a privileged local agent from
  fabricating evidence requires an owner-controlled service/storage boundary
  (and verifier deployment), with agents denied write access to receipts and
  mode. Mode 600 and a user unit alone do not establish that boundary.

Offline regression: `python3 -m unittest sup.tests.test_owner_telegram`.
All tests create disposable fake config, use public seed fixtures and inject a
fake transport. Do not run the production CLI against real credentials for QA.
