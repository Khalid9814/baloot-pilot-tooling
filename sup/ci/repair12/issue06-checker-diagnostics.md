# Issue6 / A2-04: structured author-check observations

The actual `sup/author_selfcheck.py` checker records each discovered file-size
command, admission repetition and EXPECTED_FILES result. The existing five
positional arguments remain valid. Optional `--diagnostics-file ABSOLUTE_PATH`
writes a version1 `author-check-observation` outside the checked repository and
source/tool roots; its parent must already exist. No diagnostics-only bypass
exists. Existing budget discovery/scripts, frozen admission precedence, legacy
current-body fallback, heading/entry matching and scope predicates still decide
success. `--assemble` retains its existing byte-for-byte policy and receipt.

The report separates failed commands (argv, cwd, return code and 600-second
budget), discovery/collection infrastructure errors, missing admission authority
and an incomplete proposed body. Admission details list exact required/missing
entries in source order, source selection and heading presence. For the original
seven/five shape the two omitted entries are individually visible; five present
entries cannot conceal them. No narrative or archive is changed by observation.

Input descriptors bind exact raw-byte SHA256/length for the observed packet,
body, admission, guidance, applicable legacy current body, budget manifests and
checker/schema/scope/gate source files. Universal newline decoding retains the
existing text-matching policy while the digests preserve original CRLF/UTF8
bytes. Head and merge-base identify the Git observations; these are not a
complete tree/generation attestation or a replacement for the caller's fresh
source/input checks. `payload_sha256` hashes canonical JSON of all fields except
itself. Hashes describe actual observed bytes, never grant admission authority.

Required result rows, statuses and input descriptors are schema-checked. A
requested output is capped at512KiB, uses a private0600temporary, atomic replace
and file/parent fsync, refuses input/source overwrite, symlink ancestry and
nonregular destinations. Serialization/publication errors return nonzero.
Failure before replace preserves the prior output; a parent fsync error after
replace may leave the new observation visible but cannot return success.
No report reader/repair/publication grant is introduced here. Later consumers
must verify current head, trusted source generation and input hashes themselves.

Hosted tests use private offline Git and a fake package discovery adapter with
real private subprocess budget commands. They cover exact omissions, raw hashes,
all collected failures, schema/budget/output refusal, legacy CLI and actual
checker-to-report consumption. Existing assertions remain. The writer fixture
copies the helper package with the real checker dependency; no writer decision
or assertion is replaced. No local tests/app/model/sandbox execution qualifies
this change; final-head GitHub Codex and hosted Pilot qualification are required.

This is one partial A2-04 source unit. The actual original+second archived/body
byte replay remains outstanding; the seven/five fixtures are explicitly
synthetic. The writer path still needs typed input-bound missing-authority
blocked receipts, and transaction-level retry suppression/adoption must consume
these diagnostics in a later nonoverlapping unit. A2-02 published-input versus
candidate-result ordering remains separate. No Issue6/7 closure, central round
budget, split checkpoint, continuation grant, Scope or Owner authority change is
claimed. No prep/claims/extraction-history wiring or sealed vendor is changed.
