# Agreement production domains

The public module retains `Producer`, its complete sequential production state
machine, exceptions and constants. Twelve supporting functions move into four
explicit domains: publication, evidence, validation and monitoring. The public
chooser retains its `lru_cache`; call-time context keeps dependency injection and
its sibling chooser path intact. No agent invocation or publication rule changes.

The existing ProducerTests class retains helpers and five tests with local class
definitions; six non-TestCase mixins hold the other test bodies. All 55 original
methods and assertions are retained with the same discovery IDs. Function and
method byte certificates are checked without executing the producer. Hosted
qualification uses the existing synthetic launchers; this refactor never calls
paid agents during development.
