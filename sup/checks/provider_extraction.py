"""Static proof of Provider's explicit public-context forwarding contract."""
import ast
import builtins
import copy
import hashlib
import re
import symtable


def verify_unit(root, unit, revisions=()):
    entry=(root/unit['path']).read_bytes();lines=entry.splitlines(keepends=True)
    if hashlib.sha256(entry).hexdigest()!=unit['entry_sha256']:
        raise ValueError('changed Provider entry')
    cls=next(n for n in ast.parse(entry).body if isinstance(n,ast.ClassDef)
             and n.name==unit['class_name'])
    fields=[ast.dump(n,include_attributes=False) for n in cls.body if not isinstance(n,ast.FunctionDef)]
    if fields!=unit['class_fields'] or cls.bases:raise ValueError('changed Provider class contract')
    methods={n.name:n for n in cls.body if isinstance(n,ast.FunctionDef)}
    rows={r['name']:r for r in unit['methods']}
    if len(rows)!=len(unit['methods']) or set(methods)!=set(rows)|set(unit['retained']):
        raise ValueError('changed Provider method inventory')
    for name,expected in unit['retained_hashes'].items():
        fn=methods[name];first=min([fn.lineno]+[d.lineno for d in fn.decorator_list])-1
        if hashlib.sha256(b''.join(lines[first:fn.end_lineno])).hexdigest()!=expected:
            raise ValueError('changed retained method: '+name)
    seen=set()
    for path in sorted({r['module'] for r in rows.values()}):
        raw=(root/path).read_bytes();module_lines=raw.splitlines(keepends=True)
        domain=next(n for n in ast.parse(raw).body if isinstance(n,ast.ClassDef))
        for fn in domain.body:
            if not isinstance(fn,ast.FunctionDef) or fn.name in seen or fn.name not in rows:
                raise ValueError('unexpected domain member')
            seen.add(fn.name);row=rows[fn.name];public=methods[fn.name]
            if row['module']!=path or row['domain_class']!=domain.name:
                raise ValueError('changed method domain')
            if ast.dump(public.args,include_attributes=False)!=row['signature']:
                raise ValueError('changed public signature: '+fn.name)
            expected_args=copy.deepcopy(public.args)
            expected_args.kwonlyargs.append(ast.arg(arg='_module_context'))
            expected_args.kw_defaults.append(None)
            if ast.dump(fn.args,include_attributes=False)!=ast.dump(expected_args,include_attributes=False):
                raise ValueError('changed domain signature: '+fn.name)
            statements=public.body
            if isinstance(statements[0],ast.Expr) and isinstance(statements[0].value,ast.Constant):
                statements=statements[1:]
            forwarded=[arg.arg for arg in public.args.posonlyargs+public.args.args]
            if public.args.vararg:forwarded.append('*'+public.args.vararg.arg)
            forwarded.extend(arg.arg+'='+arg.arg for arg in public.args.kwonlyargs)
            if public.args.kwarg:forwarded.append('**'+public.args.kwarg.arg)
            forwarded.append('_module_context=globals()')
            call=domain.name+'.'+fn.name+'('+', '.join(forwarded)+')'
            expected=ast.parse(call,mode='eval').body
            if (len(statements)!=1 or not isinstance(statements[0],ast.Return)
                    or ast.dump(statements[0].value)!=ast.dump(expected)):
                raise ValueError('changed public forwarding: '+fn.name)
            start=fn.body[0].lineno-1
            if row['inline']:
                body=module_lines[start][fn.body[0].col_offset:]+b''.join(module_lines[start+1:fn.end_lineno])
            else:body=b''.join(module_lines[start:fn.end_lineno])
            body=re.sub(rb"_module_context\['([A-Za-z_][A-Za-z_0-9]*)'\]",rb'\1',body)
            expected_digest=row['sha256']
            key=(unit['path'],unit['class_name'],path,fn.name)
            matching=[r for r in revisions if (r['entry'],r['class_name'],r['module'],r['name'])==key]
            if len(matching)>1:raise ValueError('duplicate Provider behavior revision')
            if matching:
                revision=matching[0]
                if revision['original_sha256']!=expected_digest or not revision.get('reason'):
                    raise ValueError('Provider behavior revision does not bind original proof')
                expected_digest=revision['adapted_sha256']
            if hashlib.sha256(row['header'].encode()+body).hexdigest()!=expected_digest:
                raise ValueError('changed original method bytes: '+fn.name)
        def globals_bound(table):
            for symbol in table.get_symbols():
                if (table.get_type()=='function' and symbol.is_global() and symbol.is_referenced()
                        and symbol.get_name() not in dir(builtins)):
                    raise ValueError('unbound domain dependency: '+symbol.get_name())
            for child in table.get_children():globals_bound(child)
        globals_bound(symtable.symtable(raw.decode(),path,'exec'))
    if seen!=set(rows):raise ValueError('missing domain method')
    return len(methods)
