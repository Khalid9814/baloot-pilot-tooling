# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
ts = time.strftime("%H%M")
B = "/home/khalid/work/baloot-autopilot3/"
PRBODY = '''
def _pr_body():
    """Baloot: justifications live in the PR body (AGENTS/BRIEF forbid evidence files in the repo)."""
    import os, subprocess as _sp
    if os.path.exists('.autopilot/pr-body.md'):
        return open('.autopilot/pr-body.md', encoding='utf-8', errors='ignore').read()
    r = _sp.run(['gh', 'pr', 'view', '--json', 'body', '-q', '.body'], capture_output=True, text=True, timeout=60)
    return r.stdout if r.returncode == 0 else ''
'''
def edit(name, pairs):
    p = B + name; s = open(p).read()
    for old, new in pairs:
        assert s.count(old) == 1, (name, old[:70])
        s = s.replace(old, new)
    shutil.copy(p, p + ".bak-bl" + ts); open(p, "w").write(s); print("ok", name)

edit("removed-tests.py", [
    ("TEST = re.compile(r'(^|/)(__tests__/|tests?/)|\\.(test|spec)\\.[cm]?[jt]sx?$')",
     "TEST = re.compile(r'(^|/)(__tests__/|tests?/)|\\.(test|spec)\\.[cm]?[jt]sx?$|_test\\.dart$')  # Baloot: Flutter tests too"),
    ("git('diff', '-U0', base, 'HEAD', '--', '*.ts', '*.tsx', '*.js', '*.mjs')",
     "git('diff', '-U0', base, 'HEAD', '--', '*.ts', '*.tsx', '*.js', '*.mjs', '*.cjs', '*.dart')"),
    ("f.endswith(('ts','tsx','js','mjs'))", "f.endswith(('ts','tsx','js','mjs','cjs','dart'))"),
    ("evid_text = '\\n'.join(open(f, encoding='utf-8', errors='ignore').read() for f in evid if __import__('os').path.exists(f))",
     PRBODY.strip('\n').replace('\n', '\n') + "\nevid_text = '\\n'.join(open(f, encoding='utf-8', errors='ignore').read() for f in evid if __import__('os').path.exists(f)) + '\\n' + _pr_body()"),
    ("write the exact')\n    print('      old title in a \"Removed or changed tests\" table in this PR\\'s delivery/evidence/*.md with:",
     "write the exact')\n    print('      old title in a \"Removed or changed tests\" table in the PR BODY (Baloot: never an evidence file) with:"),
])
edit("removed-refs.py", [
    ('evidence = "\\n".join(removed_sections(open(p, encoding="utf-8", errors="replace").read()) for p in changed if p.endswith(".md") and os.path.exists(p))',
     PRBODY.strip('\n') + '\nevidence = "\\n".join(removed_sections(open(p, encoding="utf-8", errors="replace").read()) for p in changed if p.endswith(".md") and os.path.exists(p)) + "\\n" + removed_sections(_pr_body())'),
    ("heading of this PR's delivery/evidence/*.md with", "heading of the PR BODY (Baloot: never an evidence file) with"),
])
edit("pr-size.py", [
    (':!**/__snapshots__/**", ":!prisma/migrations/**/rollback.sql")',
     ':!**/__snapshots__/**", ":!prisma/migrations/**/rollback.sql",\n'
     '           # Baloot generated/lock files (supervisor 2026-11-07)\n'
     '           ":!packages/game-protocol/generated/**", ":!**/*.g.dart", ":!**/package-lock.json", ":!**/pubspec.lock")'),
    ('if ".test." in f or "/tests/" in f or "/__tests__/" in f or f.startswith("test/"):',
     'if ".test." in f or ".spec." in f or f.endswith("_test.dart") or "/tests/" in f or "/test/" in f or "/__tests__/" in f or f.startswith("test/"):  # Baloot: spec.ts and Flutter tests are tests'),
])
# proven-kept.py guards contracts/state_machine_test_bindings.json, which Baloot does not have: always a no-op, so not run.
edit("gate.sh", [('  gate_run "python3 -B /home/khalid/work/baloot-autopilot3/proven-kept.py $base"\n', ''),
                 ("(removed test titles, removed references,\n  # kept-proof, PR size soft limit).", "(removed test titles incl. Flutter, removed references,\n  # PR size soft limit); justifications are read from the PR body. proven-kept.py is Aqar-only (no state-machine bindings file in Baloot).")])
