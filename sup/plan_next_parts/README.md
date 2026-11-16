# Deterministic chooser domains

`plan-next.py` retains its landed fence, CLI, constants and `Env` class. Inputs,
selection, authority, GitHub history, live environment and admission publication
now reside in six domains. All 27 public functions keep signatures/defaults and
call-time dependency resolution, including nested functions, decorators and the
public `__file__` used to locate `pilot_git.py`. The extraction preserved selection
ordering and refusal rules. The legacy receipt inventory explicitly covers each module;
the strict receipt already inventories the production tree recursively.

`extraction.json` pins original body bytes/signatures and the forwarding entry.
`sup/checks/function_extraction.py` verifies it statically. Existing selection and
enforcement tests remain unchanged; hosted regressions also exercise nested
public dependency injection and complete legacy receipt coverage.

Issue21 subsequently changes five function bodies: the live lock reader receives
the actual Task state, reservation captures complete acquired rows, release
compares those complete rows, and admission publishes/restores a Task lock receipt
alongside the existing evidence. These are explicit behavior changes.
`sup/checks/chooser_task_revision.py` reverses only those literal edits before
the original 27-function proof runs. It also pins the unchanged certificate;
replacing a behavior digest or adding a reason cannot authorize another edit.
Negative hosted cases cover omitted Task state, unrelated body drift, missing or
duplicate receipt installation, and certificate resealing.
