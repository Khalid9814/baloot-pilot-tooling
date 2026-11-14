# Deterministic chooser domains

`plan-next.py` retains its landed fence, CLI, constants and `Env` class. Inputs,
selection, authority, GitHub history, live environment and admission publication
now reside in six domains. All 27 public functions keep signatures/defaults and
call-time dependency resolution, including nested functions, decorators and the
public `__file__` used to locate `pilot_git.py`. Selection ordering and refusal
rules are unchanged. The legacy receipt inventory explicitly covers each module;
the strict receipt already inventories the production tree recursively.

`extraction.json` pins original body bytes/signatures and the forwarding entry.
`sup/checks/function_extraction.py` verifies it statically. Existing selection and
enforcement tests remain unchanged; hosted regressions also exercise nested
public dependency injection and complete legacy receipt coverage.
