# Landing domains

`sup/landing.py` remains the public supervisor entry, constants, signatures and
transaction coordinator. Seven domains own inventory, assembly, qualification,
custody, bootstrap, references and activation. They receive the public module's
call-time context explicitly; no mutable context singleton, circular imports or
source execution is used. Existing dependency injection remains effective.

`extraction.json` records original function bytes/signatures and parent identity;
`sup/checks/landing_extraction.py` reverses context qualification without importing
the application. The public entry hash pins forwarding and orchestration. Test
mixins retain the public `Landing` class and discovery IDs. Two explicitly marked
fixture adaptations copy the complete new package alongside `landing.py`; their
assertions are unchanged. Systemd smoke packaging includes the package too.

## Explicit qualification context correction

A separate commit fixes a pre-existing handoff: the frozen generation's selftest
previously inherited `TRUSTED_PR_BASE` and `PILOT_SIZE_GIT_ROOT`, although `main`
had already resolved and checked the supervisor's base and source checkout.
`qualify` now requires both as explicit keyword arguments, rejects symbolic or
missing anchors and a candidate-local source checkout, overrides inherited gate
environment values, and retains `qualification-context.json`. The size guard
still validates that base's policy in the explicit Git source; there is no HEAD
or historical fallback. The command-line coordinator supplies its existing
custody-checked `tree` and `base`. Companion import isolation is unchanged.

The extraction certificate retains original hashes and records the corrected
qualification body/signature separately. Existing tests supply their private
fixture anchors; no assertion was removed. New hosted regressions cover poisoned
inherited context, both gate subprocesses, retained identity and early refusal.
