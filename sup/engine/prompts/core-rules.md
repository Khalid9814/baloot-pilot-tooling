## Always-rendered core rules

- Classify this PR as extraction, tooling, or intentional behaviour change;
  never mix kinds. [AGENTS.md §2]
- Respect decision 14: add at most 400 nonblank, noncomment production lines
  and at most 800 raw test lines. [AGENTS.md §2]
- Keep total additions below 1,500; keep each touched file at most 600 physical
  lines and 256 KiB. [AGENTS.md §2; S12]
- Put one statement on each line, keep lines at most 120 characters, and avoid
  compound one-liners; never pack code to fit a cap. [AGENTS.md §2]
- Write added code in normal formatting; the pilot runs the format guard on
  your diff. [wave-rules.md; sup/ci/format_guard.py]
- For each generic-logic need, record the need, provider, exact API,
  documentation receipt, and calling file. [AGENTS.md §2; LIBRARIES.md]
- If no admitted provider fits, stop the affected work and report
  DEPENDENCY_REQUEST; never hand-write a substitute. [AGENTS.md §2; LIBRARIES.md]
- Never edit an existing test's expected value or message.
  [wave-rules.md; AGENTS.md §4]
- Assert the exact message in every new refusal test; give each new branch a
  named killing test. [wave-rules.md]
- Tests and code under test must never run git against the repository root.
  [wave-rules.md]
- For tests that need Git, build a temporary repository fixture or pass the
  index explicitly. [wave-rules.md]
- For task work, run focused test modules only; hosted qualification runs the
  full suite. Before each push, the PR author follows AGENTS.md section 3,
  decision 50, including its full-suite duty. [wave-rules.md; AGENTS.md §3]
- Run Python as python3 -B. [LESSONS.md B5]
- Never write secrets to files, logs, commits, PRs, or messages.
  [AGENTS.md §2]
- Do not include model names in code comments, commits, PR titles, or PR bodies.
  [AGENTS.md §2]
- Change only files under the exact ## Allowed files heading; report any
  out-of-list file. [writer prompt; tooling-pilot issue contract]
