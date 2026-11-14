# Evidence provider domains

`plan_evidence.Provider` retains initialization and its static merged-binding
contract. Five explicit method domains cover transport/memoization, source
reading, history, owner authority and agreements. Public forwarding methods pass their module's call-time namespace explicitly
to the domains. This preserves monkeypatches, separate import identities and
unbound method borrowing by compatible fixture providers, without requiring
them to inherit Provider or mutating their state. No singleton provider state
or new I/O is introduced. Retry budgets, cache identities, custody rules and
redaction remain byte-equivalent after reversing global qualification.

The method certificate verifies all 47 original methods (45 moved, two retained)
and pins the public entry. Retry, transient-failure, merged-memo and agreement
assertions are retained; hosted regression additions cover discovered boundary
and compatibility defects separately from method extraction.

The replay correction in `../plan_audit.py` derives its package closure from
the artifact's historical tooling commit, includes required package initializers
and nested imports, rejects unmanifested files/directories and symlink traversal,
and rechecks exact bytes before copying into a private replay tree. Historical
flat artifacts remain governed by their own commit. The shared memo repair in
`../merged_inventory.py` preserves publication order across tied/coarse mtimes;
these corrections are explicit behavior fixes, not claims of byte-identical
method relocation.
