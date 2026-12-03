# Library catalog

Owner decisions 11, 31 and 43. This catalog applies to Baloot pilot tooling.
Before implementing generic logic, look for a repository helper or an API in
the standard library or an admitted package that meets the task contract.
The tables give preferred APIs. If an entry is absent or unsuitable, finish
that search before deciding whether a dependency request is needed.

Use a suitable admitted API even when this catalog has no row for it. Check
Context7 when available, then the installed version or official versioned
documentation. Record the source, version and retrieval date. Say when
Context7 is unavailable and mark any unresolved version claim as unverified.

Record one admission per generic-logic need and calling file in the
applicable pre-code record. Small glue may call and compose APIs, map
results, choose an explicitly declared handler, enforce pilot-specific
identity or scope rules, and translate errors. Review whether it duplicates
an existing generic capability.

### Repository helper search (owner decision 50, 2026-11-27)

Before writing generic logic, search the whole tracked tree, including tests
and docs, for an existing helper that already does it. Use `git grep` with at
least the need's keywords and the likely symbol names. Reuse a helper whose
inputs, refusals and ownership contract match, and record it as
`repo:path/to/module.py#symbol` (see also "Search for an existing helper" in
the repository helper list below).

Record the search in the applicable pre-code record and in the PR body, one
line per need:

    Helper search: <need> | <git grep terms> | <repo:path#symbol or none found>

`none found` means a helper search found nothing. It is separate from the
`none | no generic logic is added` admission row. Writing generic logic that
duplicates an existing repository helper is a library-first finding: P1 in
verifier, security or privacy paths and P2 elsewhere (AGENTS.md section 2).

### Tooling issue, frozen plan and pull request

For the profile with `PILOT_REQUIRE_REQUIRED_LIBRARIES=1`, the supervisor
supplies one `## Required libraries` section before the issue is queued.
Use these four columns exactly:

| need | library@version | exact API the writer must call | calling file |
| --- | --- | --- | --- |
| JSON parsing | json (stdlib) | json.loads | sup/engine/tooling_pilot.py |

Issue providers use `module (stdlib)`, `dist@version` or
`repo:path/to/module.py#symbol`. Use bare `module` in the frozen plan for a
stdlib provider. Keep the same need, API and calling file, and add the
documentation receipt. Example `library_admission` array entry:

    JSON parsing | json | json.loads | CPython 3.12.16 json reference, checked 2026-11-26 | sup/engine/tooling_pilot.py

The tooling pilot publishes the frozen rows under `## LIBRARY_ADMISSION`
in a `text` fence. Store the bare five-field rows there, with no
`LIBRARY_ADMISSION:` prefix. Keep normalized rows within 300 characters.
Use `\|` for a literal pipe inside a field.

When a fresh planner response supplies `library_admission_receipts`, the gate
derives admission rows from the issue's writer section when present; planner
rows cannot replace those writer receipts on that path. Without the receipt
field, legacy row-based plans remain accepted. A confirmed repair plan may
carry admission rows directly, and the frozen-plan gate checks their receipt
against the writer section only on that repair path. For repo providers, use
`basename#symbol, checked YYYY-MM-DD`. Receipts are limited to 80 characters.

For a change that only wires existing helpers, use these two paragraphs
under `## Required libraries`, naming the actual helpers:

    None: the change only wires existing in-repo helpers

    Existing helpers: repo:sup/engine/tooling_pilot.py#allowed_paths

The corresponding plan entry and PR row is `none | no generic logic is added`.
In an issue's `## LIBRARY_ADMISSION` section, that exact two-field row is the
only form for a no-generic-logic task. It must appear alone; ordinary writer
rows use the five-field format below. Fresh planner responses provide receipts
for writer-derived rows. Legacy planner responses with admission rows remain
accepted when no receipt field is supplied; repair plans may also carry rows
directly, subject to the repair-path frozen-plan check.
For other work with no qualifying provider or helper wiring, ask the
supervisor how to file the task under the current gate. Keep the issue
description truthful.

### Prep Phase A and Phase B

Where the prep Phase A/B workflow applies, follow `rules/library-docs.md`.
Phase A writes only the untracked `.autopilot/<TASK_CODE>-libadmit.md`
record using the Phase A prompt's syntax. The pilot archives it before
implementation. Phase B uses the frozen record and repeats its entries in
the PR body. Repair additions go through the append-only Phase A procedure.

## Admitted packages (pinned in `sup/ci/qualify_python.sh` and `BOOTSTRAP_LIBRARIES`)

- **`jsonschema@4.10.3` (`jsonschema`)** - Structural validation against a
  declared JSON Schema dialect. Reuse the existing validator and schema for the
  record. Keep policy checks and strict decoding at their established
  boundaries.
  - Main API: `Draft202012Validator` for new 2020-12 schemas, `check_schema`
    for the schema, and instance `validate` or `iter_errors`. Configure a
    `FormatChecker` when the contract requires format checks.
- **`markdown-it-py@3.0.0` (`markdown_it`)** - Reading Markdown structure:
  headings, sections, tables, lists, code spans in issue and PR bodies.
  - Main API: `MarkdownIt('commonmark').enable('table').parse`, token `map`.
- **`PyYAML@6.0.1` (`yaml`)** - Read and write supported YAML values.
  Duplicate-key refusal, where a contract requires it, needs an approved
  `DEPENDENCY_REQUEST` or exception.
  - Main API: `yaml.safe_load`, `yaml.safe_dump`.
- **`pyparsing@3.1.1` (`pyparsing`)** - Parse a documented custom grammar when
  existing format parsers do not cover it. Require complete consumption for a
  whole-record grammar.
  - Main API: `Word`, `Literal`, `Combine`,
    `ParserElement.parse_string(..., parse_all=True)`.
- **`psutil@5.9.8` (`psutil`)** - Inspect processes and process relationships
  within the host visibility contract. Handle vanished processes and access
  errors according to the caller's policy.
  - Main API: `psutil.Process`, `psutil.process_iter`, `Process.children`,
    `psutil.NoSuchProcess`, `psutil.AccessDenied`.
- **`attrs@23.2.0` (`attrs`)** - Build validated records when `dataclasses`
  does not meet the need. Use immutable field values when deep immutability is
  required.
  - Main API: `@attrs.frozen`, `attrs.field(validator=...)`.
- **`tenacity@9.2.1` (`tenacity`)** - In-process retry and backoff for
  classified transient outcomes when an admitted operation-specific transport
  does not fit. Admission does not define retry policy or durable retry state.
  - Main API: `Retrying(stop=..., wait=..., retry=..., reraise=True)`,
    `stop_after_attempt`, `stop_after_delay`, `retry_if_exception_type`,
    `wait_exponential_jitter`, `RetryError`.
  - Documentation receipt: Tenacity 9.2.1 tagged user documentation and API
    source, checked 2026-11-28; PyPI metadata confirms no runtime dependencies.
- **`pyrsistent@0.20.0`, `mdurl@0.1.2`** - Bootstrap pins used as
  dependencies. Discuss a proposed direct use with the supervisor and record
  the exact API before relying on it.
  - Main API: See the relevant installed distribution.

[jsonschema 4.10.3](https://python-jsonschema.readthedocs.io/en/v4.10.3/validate/),
[markdown-it-py 3.0.0](https://github.com/executablebooks/markdown-it-py/tree/v3.0.0),
[PyYAML documentation](https://pyyaml.org/wiki/PyYAMLDocumentation),
[attrs 23.2.0](https://www.attrs.org/en/23.2.0/api.html),
[Tenacity 9.2.1 user documentation](https://github.com/jd/tenacity/blob/9.2.1/doc/source/index.rst),
[Tenacity 9.2.1 API source](https://github.com/jd/tenacity/tree/9.2.1/tenacity),
[Tenacity 9.2.1 PyPI metadata](https://pypi.org/project/tenacity/9.2.1/)

## Standard library by need (Python 3.12)

- **JSON decoding and writing** - use `json.load`, `json.loads`, `json.dump`, `json.dumps`
  - Limits: Reuse a duplicate-rejecting `object_pairs_hook` when required. For strict JSON, reject non-finite
  constants on input and use `allow_nan=False` on output. Preserve established serialization for signed or hashed
  bytes.
- **Python CLI with verbs** - use `argparse.ArgumentParser`, `add_subparsers(required=True)`, `add_argument`,
  `set_defaults(handler=...)`, `parse_args`
  - Limits: Use argument declarations for parsing and validation. Invoking the declared handler is glue. Preserve
  existing public CLI behavior during migrations.
- **Running child processes** - use `subprocess.run` with an argv sequence, timeout, and explicit exit-status handling
  - Limits: Treat tool-specific flags, working directory, environment and output limits as part of the call contract.
- **POSIX shell command boundary** - use `shlex.join` for an argv sequence, `shlex.quote` for one token
  - Limits: Use only for a known POSIX shell and the intended quoting layer. `shlex.split` tokenizes shell-like
  input. Keep argv as a sequence where the interface accepts it.
- **Fixed-size worker pool** - use `ThreadPoolExecutor(max_workers=...)`, `submit`, `Future.result`, `wait(...,
  return_when=FIRST_COMPLETED)`, `as_completed`, executor context manager
  - Limits: Choose the wait API that fits the caller. Account for exceptions, cancellation and shutdown.
- **Bounded FIFO buffering and scheduling policy** - use `queue.Queue(maxsize=...)` with `put`, `get`, and
  `task_done` when using `join`. Use separate fixed pools where independent capacity is intentional.
  - Limits: Define shared capacity and fairness explicitly. Executor internals and FIFO retrieval do not provide
  cross-class fairness, quotas or borrowing. Request a suitable scheduler when existing primitives and helpers
  cannot meet the required policy.
- **Thread coordination and process leases** - use `threading.Event` and `threading.Lock` for threads.
  `fcntl.flock(fd, fcntl.LOCK_EX)` or `fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)` for Unix file locks.
  - Limits: Reuse existing lease helpers. Keep the descriptor and stable lock inode for the required lifetime. Keep
  persistent ownership and recovery rules where the protocol requires them.
- **New local transactional state** - use `sqlite3.connect`, parameterized `execute`, constraints, and explicit
  transaction control
  - Limits: Use `BEGIN IMMEDIATE` when reserving the writer up front, with a compatible transaction mode and matched
  commit or rollback. An existing file-backed wire, lease or custody format needs its own migration scope.
- **Hashes and constant-time comparison** - use `hashlib.sha256`, `hmac.compare_digest`
  - Limits: Weak hashes; comparing secrets with `==`
- **Dates, times and time zones** - use `datetime.datetime.now(datetime.timezone.utc)`, `fromisoformat`,
  `zoneinfo.ZoneInfo`
  - Limits: Parsing dates with regex or slicing
- **Python syntax and relative import names** - use `ast.parse`, `ast.walk`, `ast.NodeVisitor`, `ast.get_docstring`,
  `importlib.util.resolve_name(name, package)`
  - Limits: AST is for syntax. `resolve_name` expands a name using known package context. Frozen-tree existence and
  export checks require a static source view.
- **Loading a trusted helper by path under `python3 -I`** - use `importlib.util.spec_from_file_location`,
  `module_from_spec`, `spec.loader.exec_module`
  - Limits: Check the spec and loader, and follow the existing loader’s module registration contract. Loading
  executes code, so use it for trusted helpers only.
- **Path spelling, containment and custody** - use `Path` and `PurePath` for path manipulation.
  `Path.resolve(strict=True)` and `is_relative_to` for a resolved-path check where the filesystem is trusted.
  Descriptor-relative `os.open` and `os.fstat` for custody checks.
  - Limits: Validate raw components where the format requires it. For symlink refusal across a path, walk from a
  trusted directory descriptor with `O_DIRECTORY` and `O_NOFOLLOW`, then verify the opened leaf. A single
  `O_NOFOLLOW` guards only the final component.
- **Name and path globs** - use `fnmatch.fnmatchcase` for string/name patterns. `PurePath.match` or `Path.glob` for
  the corresponding path semantics.
  - Limits: In 3.12 `PurePath.match` can match relative patterns from the right and lacks recursive `**` matching.
  Preserve exact allow-list semantics.
- **Displaying text differences** - use `difflib.unified_diff`, `difflib.SequenceMatcher`
  - Limits: Use for text or sequence comparison. Use Git for Git-compatible patch application.
- **CSV** - use `csv.reader`, `csv.writer`, `csv.DictReader`
  - Limits: `line.split(',')`
- **Temporary files and replacement** - use `tempfile.NamedTemporaryFile` or `mkstemp` in the destination directory,
  then `os.replace`
  - Limits: Reuse the existing durable-write helper when required. Atomic replacement, crash durability and writer
  serialization are separate properties.
- **Text tokens with a fixed, documented grammar (one identifier, one SHA)** - use `re.fullmatch`
  - Limits: Using `re` to parse a structured format (JSON, Markdown, Python, YAML, URLs)
- **URLs** - use `urllib.parse.urlsplit`, `urlencode`
  - Limits: Apply the task's allowed scheme, host, port and path policy separately.
- **HTTP headers and dates** - use `http.client.parse_headers`, `email.utils.parsedate_to_datetime`
  - Limits: Keep status, retry budgets and refusal policy in the transport contract.
- **Retry and backoff** - use the admitted repository transport for the same operation. If a new generic
  engine is needed, use admitted `tenacity.Retrying`.
  - Limits: Specify retryable outcomes, attempt or time bounds, server delays and idempotency.
- **Tests** - use `unittest.TestCase`, `subTest`, `unittest.mock.patch`, and `sys.executable` for a child that
  should use the current interpreter
  - Limits: Keep a pinned executable where the test verifies the deployment interpreter itself.
[Python JSON](https://docs.python.org/3.12/library/json.html),
[argparse](https://docs.python.org/3.12/library/argparse.html),
[shlex](https://docs.python.org/3.12/library/shlex.html),
[SQLite transaction control](https://docs.python.org/3.12/library/sqlite3.html),
[URL parsing](https://docs.python.org/3.12/library/urllib.parse.html)

### Existing command-line tools

Use `jq -e` for JSON queries and predicates in shell, and `jq -n` with
`--arg` or `--argjson` for construction. Use a strict Python decoder where
duplicate-key refusal is required. A static literal is fine.

Use Git plumbing for Git metadata and frozen content. Prefer `git diff
--name-status -z` or `--numstat -z` for the corresponding machine-readable
output and `git apply --check` for patch applicability. Request a parser if
the task needs full unified-diff structure. Shell code can use the existing
`flock` command for descriptor locks.

Record the installed CLI version and exact invocation in workflows that
support CLI receipts. In LIB-GATE issues name the actual admitted Python
provider or existing repository helper when the implementation calls one.
LIB-GATE currently has no standalone CLI-provider form. If a shell-only
need requires one, raise that representation gap with the supervisor.

## Repository helpers to reuse (provider `repo:path#symbol`)

- **Tooling issue admission** - use
  `repo:sup/engine/library_gate.py#validate_issue`.
- **Tooling issue-to-plan admission binding** - use
  `repo:sup/engine/library_gate.py#bind_plan`.
- **Import publication checks against a frozen tree** - use
  `repo:sup/engine/library_gate.py#check_imports`.
- **Owner cap measurements against Git trees** - use
  `repo:sup/engine/diff_size.py#measure_diff`.
- **Shared resource lease and exclusive retirement** - use
  `repo:sup/resource_lifetime.py#lease`, `repo:sup/resource_lifetime.py#retire`.

Search for an existing helper before adding one. Reuse it when its inputs,
refusals and ownership contract match. For Git commands use `subprocess.run`
or the workflow's existing Git wrapper under its established custody rules.

## When no library fits

Stop the affected implementation before adding code. Send this record to
the supervisor with the task ID or issue reference:

    STATE: DEPENDENCY_REQUEST <package>@<version, or none identified> |
    <need and required semantics> | <providers checked and why they do not fit> |
    <licence, or unknown> | <official docs, or none found>

State which target runtime needs the provider, which API was verified, and
which acceptance cases are blocked. Report unknown facts as unknown.
In prep Phase A put the record in `.autopilot/<TASK_CODE>-libadmit.md`.
If Phase B discovers the gap, use the prompt's `LIBRARY_ADMISSION_MISSING`
handoff and return to Phase A. In the tooling issue flow report the request
in the task result to the supervisor, who records it in the originating
issue. The request is a status record outside `library_admission` and the
`## Required libraries` table. The same prefix in a gate error can indicate
malformed syntax or a mismatch, so read the reason before requesting a package.

The supervisor takes an unresolved request to the owner. Resume when the
approved provider is available in the target runtime, the issue or task
packet and pre-code admission name it, and the relevant gate accepts it.

If no suitable maintained provider exists, the supervisor may seek an
explicitly scoped exception through the applicable task or spec. Document
why each candidate fails, the cited specification, and the named edge-case
and bypass tests. Non-author approval is required before merge. For a
LIB-GATE issue, put `exception: <need>` in the need column, `exception` in
the provider column, `<candidate gaps>; spec: <spec>` in the API column,
and `<calling file>; edge-case tests: <tests>; bypass tests: <tests>` in the
calling-file column. Use this exact field structure in the frozen plan and PR:

    exception | <need> | <candidate gaps> | <spec> | edge-case tests:<tests>; bypass tests:<tests>

## For reviewers

Check added or changed generic logic for reuse and verify each applicable
admission against the actual calling file and API. Cite the file and line
and name a suitable provider when one exists. Assess small glue by its
behavior and the repository contract. Apply AGENTS.md severity for missing
or untrue admission, plus any stricter standing rule applicable to the
affected workflow. For an exception, verify its scope, rationale, tests and
required independent approval. LIB-GATE checks admission syntax, binding and
eligible added static imports. Review establishes whether the named API
actually serves the need.

## Changing this file

A catalog entry documents use. Adding a dependency requires owner approval
through `DEPENDENCY_REQUEST`, exact-version provisioning in
`sup/ci/qualify_python.sh`, and a matching entry in the effective admission
registry. `BOOTSTRAP_LIBRARIES` is the fallback used when
`sup/ci/admitted-libraries.json` is absent. If that registry exists, update
it and keep the bootstrap and provisioning pins consistent for their
supported paths. Verify the distribution name, import name and any required
alias in the target runtime.

Use a separate scoped change for dependency admission where needed.
Follow AGENTS.md, the sealed-file guide, and S12. Keep this catalog and each
touched file within the applicable line and byte limits. An entry here does
not authorize edits to frozen files or changes to `.github`.
