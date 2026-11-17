"""Static landing extraction certificate; never executes candidate code."""
import ast
import builtins
import hashlib
import json
from pathlib import Path
import re
import symtable
from sup.checks.owner_telegram_extraction import verify as verify_methods


def verify(root):
    root=Path(root)
    record=json.loads((root/'sup/landing_parts/extraction.json').read_bytes())
    entry=(root/'sup/landing.py').read_bytes()
    if hashlib.sha256(entry).hexdigest()!=record['entry_sha256']:
        raise ValueError('changed landing entry')
    public={n.name:n for n in ast.parse(entry).body if isinstance(n,ast.FunctionDef)}
    seen=set()
    for name in sorted({r['module'] for r in record['functions']}):
        raw=(root/name).read_bytes();lines=raw.splitlines(keepends=True)
        module=ast.parse(raw)
        for fn in (n for n in module.body if isinstance(n,ast.FunctionDef)):
            row=next(r for r in record['functions'] if r['name']==fn.name)
            if fn.name in seen or row['module']!=name:raise ValueError('unexpected function')
            seen.add(fn.name)
            if ast.dump(public[fn.name].args,include_attributes=False)!=row.get('context_fix_signature',row['signature']):
                raise ValueError('changed public signature: '+fn.name)
            body=b''.join(lines[fn.body[0].lineno-1:fn.end_lineno])
            original=re.sub(rb"_module_context\['([A-Za-z_][A-Za-z_0-9]*)'\]",rb'\1',body)
            expected=row.get('context_fix_body_sha256',row['body_sha256'])
            # Same reviewed behaviour-revision mechanism as function_extraction.
            if 'behavior_body_sha256' in row:
                reason=row.get('behavior_reason')
                if not isinstance(reason,str) or not reason.strip():
                    raise ValueError('function behavior revision needs a reason: '+fn.name)
                expected=row['behavior_body_sha256']
            if hashlib.sha256(original).hexdigest()!=expected:
                raise ValueError('changed function body: '+fn.name)
        def check(table):
            for symbol in table.get_symbols():
                if (table.get_type()=='function' and symbol.is_global() and symbol.is_referenced()
                        and symbol.get_name() not in dir(builtins)):
                    raise ValueError('unbound moved dependency: '+symbol.get_name())
            for child in table.get_children():check(child)
        check(symtable.symtable(raw.decode(),name,'exec'))
    if seen!={r['name'] for r in record['functions']}:raise ValueError('missing moved function')
    tests=verify_methods(root,'sup/landing_parts/test-extraction.json')
    return dict(functions=len(seen),tests=tests)
