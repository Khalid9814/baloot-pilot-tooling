# Notification occurrence/channel delivery

The watchdog imports its legacy pending file, outbox and completed spool files
before the next detector invocation. The actual publisher's append and importer
share a source mutex with projection updates. The shell never deletes the
projection independently. Incomplete source lines remain intact; append refuses to
concatenate another alert onto an unfinished line. Inputs are moved to owned
UUID queue files, then stable occurrence IDs and import receipts are committed
before any destination is invoked. A crash at import boundaries can repeat the
import operation without repeating the occurrence. Completed source receipts
and event history remain retained; the hot path scans pending events only.

The actual detector publisher persists a bounded outbox/state transaction before
changing either file. Both publisher restart and source handoff recover it before
reading dedup state or delivering: target outbox bytes become durable, then target
state, then transaction removal. A crash before/after the state commit therefore
cannot republish an already-delivered transition after its journal is archived.
This recovery uses exact previous/target bytes; conflicts remain for reconciliation.
A later real cooldown occurrence remains independent even with identical text.

Each occurrence has independent Telegram and, for CRITICAL messages, supervisor
wake state. A reservation precedes the actual channel effect. Confirmed and
explicitly disabled destinations are terminal and never resend after restart.
Unconfirmed requests remain durable and create stable local reconciliation
tickets under watchdog/delivery/escalations. They never become permission to
blindly resend. A later exact provider response, actual wake terminal receipt or
matching successful notifier stamp can reconcile the same attempt without a new
effect. A client timeout or nonzero status alone cannot prove nondelivery.

Complete Telegram API rejection permits at most three attempts, with a minimum
60-second receipt-based backoff. A larger positive Telegram JSON retry_after
is preserved in full; no local cap shortens the provider minimum. Re-observing a
response does not renew that clock. A missing local wake prerequisite is not
reserved; after 900 seconds it also receives a local reconciliation ticket. These bounds are implementation
policy, not requirements attributed to the historical audit. A message with an
unobservable postcommit result cannot be called exactly-once; no provider
idempotency or sent-history oracle is invented here.

Telegram uses the existing `tg()` source, optional BALOOT_NOTIFY default0 and
the same credential reference/readability policy. It preserves inherited curl
guards and captures only bounded response bytes plus the selected chat target;
no token URL/argv/stderr is retained. Success requires the HTTP/API response,
message ID, exact text and destination, not wrapper exit0. Disabling the optional
channel is distinct from claiming a remote send. Wake uses the actual existing
helper with its attempt receipt and original SID, timeout, PATH and CRITICAL-only
policy. The old BALOOT2_SHADOW policy guarded GitHub/git writes, not these observer
notifications; no new alert suppression or live-write opt-in is inferred.

`pending.txt` is now a derived compatibility view. Receipts/journals are the
delivery authority. An identical later occurrence can notify again after its
previous event completes; an identical still-pending occurrence is coalesced.
No task completion, Owner approval, merge, scope or custody authority is granted.

Hosted regressions use real tg/wake source with private fake provider binaries.
Old fixtures which treated timeout/client-error as permission to resend now
assert retention, no duplicate and late positive reconciliation. Other fixture
updates install the new dependencies or use complete typed API responses.
The exact changed assertion expectations are documented in the delivery manifest.
No live notification/model or local application tests were used for this work.

Qualified live code aliases are normalized only when their target is this helper's
own qualified code root. Landed runtime uses the existing launcher-pinned state
bind. A worker state symlink is accepted only through the existing independently
bound code-generation pointer/inventory and its exact canonical runtime target.
This does not follow arbitrary state aliases or alert descendants: watchdog,
spool, pending, queue and journal symlinks still refuse, including before source
mutex creation. The caller's known code/state prefix may be translated for source
identity; alert leaves are never blindly resolved. Real bootstrap/launcher and
worker materialization regressions run only in hosted qualification.

The compatibility pending projection contains at most256 complete message lines
and at most512 KiB including its header. A larger unresolved backlog remains
fully authoritative in the journal; delivery enumerates every event, including
events outside that view. Any unresolved journal keeps a nonempty projection so
the shell still schedules delivery. No synthetic overflow alert is imported.
Oversized legacy source files remain untouched with a retained-input diagnostic;
this bounded writer never treats unreadable external bytes as disposable state.

Owned producer messages now use a typed UTF-8 frame per physical source line,
with a message SHA256. JSON escaping preserves diagnostic blank lines/newlines
as one exact message; no diagnostic stripping or silent row deletion occurs.
The actual detector transaction, append helper and shell spool publish frames.
Legacy complete physical rows remain accepted unchanged; malformed/oversized
sources remain retained with stable source-reconciliation tickets. Incomplete
legacy appends keep their existing waiting behavior and receive a local ticket.

The pending compatibility view uses the same frames and counts their actual
encoded byte widths in its512-KiB cap. Terminal archival excludes every message
present in the exact durable view snapshot, even if a channel completes while
that snapshot is being saved. The next import can therefore never reinterpret
an archived terminal notification as a new legacy append from that view.

A bad legacy input cannot disable unrelated authoritative journal delivery.
Import still reports its original failure type; the wrapper retains a failing
exit status/diagnostic while its independent channels validate and process all
existing journal events. No failed input is declared delivered or deleted, no
unknown attempt is resent, and an external manually selected bad source does
not acquire authority to deliver unrelated events. Empty symlinked spool
inventories are refused explicitly rather than treated as complete absence.

Derived view frames additionally bind the exact event IDs. Ingest verifies each
reference against its immutable event and durable import receipt, including
terminal history, before treating it as a known view. Restoring a completed
view snapshot cannot mint another occurrence, and moving a view frame into an
outbox cannot turn it into producer authority. Ambiguous old unbound legacy view
rows are retained for reconciliation; new legacy appends within a bound view
and legitimate later producer occurrences remain distinct supported inputs.


Owned producer checkpoints may accumulate more than256 framed records within
the existing512-KiB source/publication budget before handoff. The importer
validates that whole framed source, then uses stable child sources of at most256
records and512KiB each. Child identity binds the retained parent UUID, complete
source SHA256 and batch index. The small parent `.batches` manifest contains
counts/digest/status, never a growing event-ID list; each child retains its own
bounded positive import receipt. Raw parent input is removed only after every
child receipt is durable. Restart reuses those identities even if earlier child
channels are already confirmed and archived. Same-message coalescence within
one immutable parent source matches the original single-batch import rule; a
later independent same-message publication remains a new occurrence.

Partitioning applies only to fully validated owned source frames. The default
256-record decoder, external input, legacy-row validation, individual message
limit, source512-KiB bound, and channel receipt/retry rules remain. Oversized or
malformed legacy sources stay retained with explicit reconciliation diagnostics;
they are never silently partitioned, truncated or skipped. Publisher transaction
byte overflow still refuses before committing its dedup state.

Readable Telegram configuration with a missing token/chat is a local prerequisite
wait, not a disabled channel or reserved transport attempt. The adapter evaluates
the actual tg function/subshell prefix through the existing credential guard,
including its local f/response and sole message argument, with output suppressed; no credential
value is returned, journaled or placed in argv. Repairing that configuration can
therefore admit the pending event's first attempt.

If credentials disappear after preparation, the actual tg credential guard may
write an identity-bound `pre-send.json` before the curl boundary. That positive
local no-send receipt is distinct from a provider rejection and permits the
existing bounded retry policy without a provider backoff. It never confirms a
notification. Actual curl entry is recorded and fsynced before invoking the
preloaded curl shadow. Configured changes to that shadow refuse instead of
bypassing it; boundary functions and event/attempt metadata are readonly. This
protects these sender hooks, not arbitrary Bash configuration as an OS sandbox.

Boundary writers retain an incomplete marker through every write/fsync/rename.
Only after successful file and directory fsync do they remove that marker as
their last operation. A crash resurrecting that removal only causes conservative
refusal. Missing or malformed no-send proof, any incomplete marker, any curl
entry, timeout/crash or changed hook remains unknown and cannot authorize resend.
A durable no-send receipt comes from the actual credential guard, never from a
wrapper exit code or absence of a response/entry marker. Existing unknown attempts
from before this protocol are not guessed into local no-send outcomes. Provider
positive receipt checks and server retry minimums remain unchanged.
