import os, shutil, time, sys
D = '/home/khalid/work/baloot-autopilot3'
os.makedirs(D + '/rules', exist_ok=True)
rule = '''

---
REUSE BEFORE INVENT (owner-approved supervisor rule, 2026-11-01; root cause of PR #1791 looping for many rounds: a hand-written export/module resolver that re-implemented what the TypeScript compiler API already does).
FOR WRITERS: before you write any parser, resolver, scope/export/import analysis, path or module resolution, schema/validation logic, date/crypto/encoding helper or any other generic capability, FIRST check whether a dependency that is ALREADY installed in this repository (package.json, node_modules, the standard library) provides it, for example the TypeScript compiler API (ts.createProgram, TypeChecker, getExportsOfModule, resolveModuleName), Prisma, Fastify, Zod. If one does, use it. Put one line in the PR body / evidence: "Library check: <library and function used>" or "Library check: none applies because <specific reason>". Small glue code is fine; do not rebuild a capability that an installed library already provides.
FOR REVIEWERS: block (as a real defect, cite file:line and name the library function that should be used) when the diff re-implements a capability that an installed library already provides AND the hand-written version carries edge-case risk (language semantics, parsing, resolution, security, money, dates). Do not block small glue code, and do not require a new dependency to be added. Also block a missing or untrue "Library check:" line when the diff contains such logic.
'''
open(D + '/rules/reuse-before-invent.md', 'w').write(rule)

stamp = time.strftime('%Y%m%dT%H%M')
for name, old, new in [
    ('baloot.sh', '-s "$4" -C "$1" -o "$3" - < "$2" >> "$3.log" 2>&1',
                '-s "$4" -C "$1" -o "$3" - < <(cat "$2" "$D/rules/reuse-before-invent.md") >> "$3.log" 2>&1'),
    ('prep.sh', '-s workspace-write -C "$1" -o "$3" - < "$2" >> "$3.log" 2>&1',
                '-s workspace-write -C "$1" -o "$3" - < <(cat "$2" "$D/rules/reuse-before-invent.md") >> "$3.log" 2>&1'),
]:
    p = D + '/' + name
    s = open(p).read()
    if s.count(old) != 1:
        print(name, 'PATTERN COUNT', s.count(old)); sys.exit(1)
    shutil.copy(p, p + '.bak-reuse-' + stamp)
    open(p, 'w').write(s.replace(old, new, 1))
    print(name, 'patched')
