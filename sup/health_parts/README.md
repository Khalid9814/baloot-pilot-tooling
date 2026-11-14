# Health invariant domains

The public health module retains constants, deadline/result classes and CLI.
Recovery, deadlines, selftest state, cached observations, dependencies, lessons,
alerts and coordination are separate domains. Call-time context preserves patch
seams and the original `__file__` for sibling helpers. The contextmanager remains
on the public deadline wrapper. Import setup supports standalone dynamic loads;
private health fixtures copy the complete new package.

Original function bytes and signatures are verified statically. The existing
health/watchdog suites provide runtime qualification on GitHub, including critical
signals, partial failures, incident identity and deadline persistence.
