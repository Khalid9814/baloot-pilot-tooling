import shutil, time, re
ts = time.strftime("%H%M")
LINE = ('# Supervisor 2026-11-08 (root fix, #1659): Baloot tests need the Flutter/Dart SDK (186 *_test.dart, Analyzer AST verifiers);\n'
        '# it is installed per host but was not on the slot PATH. Export it when present (sknana has its own path, skipped if absent).\n'
        'for _fr in "$HOME/development/flutter" "$HOME/flutter" /opt/flutter; do\n'
        '  [ -x "$_fr/bin/flutter" ] && { export FLUTTER_ROOT="$_fr"; export PATH="$_fr/bin:$_fr/bin/cache/dart-sdk/bin:$PATH"; break; }\n'
        'done\n')
for name in ("prep.sh", "baloot.sh"):
    p = "/home/khalid/work/baloot-autopilot3/" + name; s = open(p).read()
    m = re.search(r'^S=\$D/baloot-state.*\n', s, re.M)
    assert m, name
    s = s[:m.end()] + LINE + s[m.end():]
    shutil.copy(p, p + ".bak-fl" + ts); open(p, "w").write(s); print("ok", name)
