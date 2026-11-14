# Owner Telegram domains

The public entry remains `sup/owner_telegram.py`, including its direct landed
CLI fence, configuration constants, transport/error classes, question serializers,
CLI and `Bridge` constructor. `Bridge` composes seven explicit method families:
state, delivery, application, recovery, continuation, consumption and polling.
No method is copied twice; no transaction, lock, retry or notification boundary
is split inside a method. The public entry is 324 lines; each domain is under
200 lines.

Moved methods resolve original module dependencies through the public class's
`_owner_api` module reference. This is an explicit compatibility seam: changes
or test injection of `record`, `atomic`, `APPLIERS`, `SUP`, `Refused`, time and
transport dependencies must remain visible at call time. There are no circular
imports, frozen imported copies of mutable dependencies, dynamic source exec,
or new runtime dispatch/authority decisions. Constructor defaults remain at
their original definition point. Method source locations and qualifying class
names now reflect their domain; the public `Bridge` identity stays in the entry.

The original `Telegram` unittest class remains in
`sup/tests/test_owner_telegram.py`, with shared fixture helpers retained there.
Its test bodies live in eight non-TestCase mixins under
`sup/tests/support/owner_telegram/`. Discovery still creates cases of the public
class, retaining original test IDs, assertions, setup and cleanup behavior.
The connected E2E and other suites can still import that fixture. `_test_api`
retains the original test module's dependency identity even when unittest
discovery and package imports load distinct fixture module objects.

`extraction.json` pins the parent and public entries and every moved method's
original bytes. `sup/checks/owner_telegram_extraction.py` reverses only explicit
dependency qualification, checks each method hash, checks that the composed
class includes every mixin, and rejects unbound module globals. This static
certificate does not substitute for hosted authority, consumption, rollback,
release reconciliation and connected E2E qualification.
