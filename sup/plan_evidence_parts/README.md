# Evidence provider domains

`plan_evidence.Provider` retains initialization and its static merged-binding
contract. Five explicit method domains cover transport/memoization, source
reading, history, owner authority and agreements. Methods resolve module-level
dependencies through the public class's `_evidence_api`, preserving call-time
monkeypatches and separate module import identities. No singleton provider state
or new I/O is introduced. Retry budgets, cache identities, custody rules and
redaction remain byte-equivalent after reversing global qualification.

The method certificate verifies all 47 original methods (45 moved, two retained)
and pins the public entry. Existing retry, transient failure, merged memo and
agreement suites remain unchanged and run in hosted qualification.
