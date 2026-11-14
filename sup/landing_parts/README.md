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
