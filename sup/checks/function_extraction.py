"""Verify explicit function extraction without importing candidate modules."""
import ast
import builtins
import hashlib
import json
from pathlib import Path
import re
import symtable
from .chooser_task_revision import CERTIFICATE, historical_body, verify_certificate


def verify(root, entry_path, certificate_path):
    root=Path(root)
    raw_certificate=(root/certificate_path).read_bytes()
    chooser=Path(certificate_path)==Path(CERTIFICATE)
    if chooser:verify_certificate(raw_certificate)
    record=json.loads(raw_certificate)
    entry=(root/entry_path).read_bytes()
    if hashlib.sha256(entry).hexdigest()!=record['entry_sha256']:
        raise ValueError('changed public entry: '+entry_path)
    public={n.name:n for n in ast.parse(entry).body if isinstance(n,ast.FunctionDef)}
    seen=set()
    for name in sorted({r['module'] for r in record['functions']}):
        raw=(root/name).read_bytes();lines=raw.splitlines(keepends=True)
        for fn in (n for n in ast.parse(raw).body if isinstance(n,ast.FunctionDef)):
            row=next(r for r in record['functions'] if r['name']==fn.name)
            if fn.name in seen or row['module']!=name:raise ValueError('unexpected function')
            seen.add(fn.name)
            if ast.dump(public[fn.name].args,include_attributes=False)!=row['signature']:
                raise ValueError('changed public signature: '+fn.name)
            body=b''.join(lines[fn.body[0].lineno-1:fn.end_lineno])
            original=re.sub(rb"_module_context\['([A-Za-z_][A-Za-z_0-9]*)'\]",rb'\1',body)
            if chooser:original=historical_body(fn.name,original)
            expected=row['body_sha256']
            if 'behavior_body_sha256' in row:
                if not row.get('behavior_reason'):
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
    return len(seen)
