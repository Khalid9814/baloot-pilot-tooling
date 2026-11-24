"""Verify original extraction proofs plus explicit reviewed behavior revisions."""
import ast
import builtins
import hashlib
import json
from pathlib import Path
import symtable


def verify(root, certificate_path="sup/owner_telegram_parts/extraction.json"):
    root=Path(root)
    certificate=json.loads((root/certificate_path).read_bytes())
    revisions_path=root/'sup/checks/method-behavior-revisions.json'
    revisions=json.loads(revisions_path.read_bytes()) if revisions_path.exists() else []
    keys=[(r['entry'],r['class_name'],r['module'],r['name']) for r in revisions]
    if len(set(keys))!=len(keys):raise ValueError('duplicate method behavior revision')
    entry_revisions_path=root/'sup/checks/entry-behavior-revisions.json'
    entry_revisions=json.loads(entry_revisions_path.read_bytes()) if entry_revisions_path.exists() else []
    entry_keys=[(r['entry'],r['class_name']) for r in entry_revisions]
    if len(set(entry_keys))!=len(entry_keys):raise ValueError('duplicate entry behavior revision')
    counts={}
    for unit in certificate['units']:
        if unit.get('dispatch')=='public-context':
            from .provider_extraction import verify_unit
            counts[unit['class_name']]=verify_unit(root,unit,revisions)
            continue
        entry=(root/unit['path']).read_bytes()
        expected_entry=unit['entry_sha256']
        entry_revision=next((r for r in entry_revisions if (r['entry'],r['class_name'])==
                             (unit['path'],unit['class_name'])),None)
        if entry_revision is not None:
            if entry_revision['original_sha256']!=expected_entry or not entry_revision.get('reason'):
                raise ValueError('entry behavior revision does not bind original proof')
            expected_entry=entry_revision['adapted_sha256']
        if hashlib.sha256(entry).hexdigest()!=expected_entry:
            raise ValueError('changed public entry: '+unit['path'])
        tree=ast.parse(entry)
        cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name==unit['class_name'])
        fields=[n for n in cls.body if not isinstance(n,ast.FunctionDef)
                and not (isinstance(n,ast.Assign) and len(n.targets)==1
                         and isinstance(n.targets[0],ast.Name) and n.targets[0].id==unit['api_name'])]
        if [ast.dump(n,include_attributes=False) for n in fields]!=unit['class_fields']:
            raise ValueError('retained class fields differ: '+unit['class_name'])
        retained={n.name for n in cls.body if isinstance(n,ast.FunctionDef)}
        if retained!=set(unit['retained']):raise ValueError('retained methods differ')
        expected={r['name']:r for r in unit['methods']}
        if len(expected)!=len(unit['methods']):raise ValueError('duplicate method certificate')
        seen=set()
        for name in sorted({r['module'] for r in unit['methods']}):
            path=root/name;raw=path.read_bytes();lines=raw.splitlines(keepends=True)
            module=ast.parse(raw)
            mixin=next(n for n in module.body if isinstance(n,ast.ClassDef))
            if mixin.name not in {n.id for n in cls.bases if isinstance(n,ast.Name)}:
                raise ValueError('unwired mixin: '+name)
            for method in mixin.body:
                if not isinstance(method,ast.FunctionDef):raise ValueError('unexpected mixin body')
                if method.name in seen or method.name not in expected:raise ValueError('unexpected method')
                seen.add(method.name);row=expected[method.name]
                if row['module']!=name:raise ValueError('method domain mismatch')
                content=b''.join(lines[method.lineno-1:method.end_lineno])
                original=content.replace(('self.'+unit['api_name']+'.').encode(),b'')
                key=(unit['path'],unit['class_name'],name,method.name)
                revision=next((r for r in revisions if (r['entry'],r['class_name'],r['module'],r['name'])==key),None)
                expected_digest=row.get('adapted_sha256',row['sha256'])
                if revision is not None:
                    certified_digest = row['sha256'] if row.get('history') else expected_digest
                    if (revision['original_sha256']!=certified_digest or not revision.get('reason') or
                            (row.get('history') and
                             row.get('adapted_sha256')!=revision['adapted_sha256'])):
                        raise ValueError('method behavior revision does not bind original proof')
                    expected_digest=revision['adapted_sha256']
                if hashlib.sha256(original).hexdigest()!=expected_digest:
                    raise ValueError('moved method bytes differ: '+method.name)
            def check_globals(table):
                for symbol in table.get_symbols():
                    if (table.get_type()=='function' and symbol.is_global() and symbol.is_referenced()
                            and symbol.get_name() not in dir(builtins)):
                        raise ValueError('unbound moved dependency: '+symbol.get_name())
                for child in table.get_children():check_globals(child)
            check_globals(symtable.symtable(raw.decode(),name,'exec'))
        if seen!=set(expected):raise ValueError('missing moved methods')
        counts[unit['class_name']]=len(seen)+len(retained)
    return counts
