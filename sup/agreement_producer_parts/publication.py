"""Plan chooser publication; explicit call-time context preserves public dependency seams."""


def fixed_text(_module_context, /, path, text):
    """Resume immutable outputs only when they equal their rederived bytes."""
    path = _module_context['Path'](path)
    if path.exists():
        if path.is_symlink() or path.read_text() != text:
            raise ValueError('fixed finalization output differs: '+path.name)
    else:
        fd, tmp = _module_context['tempfile'].mkstemp(dir=path.parent, prefix='.fixed-')
        try:
            with _module_context['os'].fdopen(fd, 'w') as out:
                out.write(text); out.flush(); _module_context['os'].fsync(out.fileno())
            _module_context['os'].link(tmp, path)
        finally:
            _module_context['Path'](tmp).unlink(missing_ok=True)


def write_doc(_module_context, /, path, metadata, body):
    _module_context['fixed_text'](path, '```json\n'+_module_context['json'].dumps(metadata, ensure_ascii=False, indent=2)+'\n```\n'+body)


def atomic_json(_module_context, /, path, data):
    path = _module_context['Path'](path)
    fd, tmp = _module_context['tempfile'].mkstemp(dir=path.parent, prefix='.'+path.name+'-')
    try:
        with _module_context['os'].fdopen(fd, 'w') as out:
            _module_context['json'].dump(data, out, ensure_ascii=False, indent=2); out.write('\n')
        _module_context['os'].replace(tmp, path)
    finally:
        _module_context['Path'](tmp).unlink(missing_ok=True)


def publish_github(_module_context, /, directory, metadata, request):
    """Reconcile uncertain comment allocation before another POST."""
    intent = directory/'publication-intent.json'
    allocation = directory/'publication.json'
    if not intent.exists(): _module_context['atomic_json'](intent, dict(marker='<!-- agreement-operation:'+_module_context['uuid'].uuid4().hex+' -->',
                                                    legacy_allocation=allocation.exists()))
    operation = _module_context['json'].loads(intent.read_text()); marker = operation['marker']
    if allocation.exists():
        row = _module_context['json'].loads(allocation.read_text())
    else:
        pages = _module_context['json'].loads(request(['api', 'repos/Khalid9814/baloot-platform/issues/1527/comments', '--paginate', '--slurp']))
        matches = [r for page in pages for r in page if marker in r.get('body', '')]
        if len(matches) > 1: raise ValueError('ambiguous publication allocation')
        row = matches[0] if matches else _module_context['json'].loads(request(['api', '--method', 'POST',
                  'repos/Khalid9814/baloot-platform/issues/1527/comments', '-f', 'body='+marker]))
        _module_context['atomic_json'](allocation, row)
    if row.get('issue_url') != _module_context['ISSUE_URL'] or row.get('html_url') != _module_context['COMMENT_URL']+str(row['id']):
        raise ValueError('publication allocation is not on #1527')
    expected = dict(metadata, posted_comment_url=row['html_url'])
    if (directory/'agreement.md').exists():
        if _module_context['pa'].document(directory/'agreement.md')[0] != expected:
            raise ValueError('fixed publication metadata differs')
    else:
        _module_context['write_doc'](directory/'agreement.md', expected, marker+'\n')
    body = (directory/'agreement.md').read_text()
    current = _module_context['json'].loads(request(['api', 'repos/Khalid9814/baloot-platform/issues/comments/'+str(row['id'])]))
    if current.get('body') != body:
        legacy_pending = operation.get('legacy_allocation') and current.get('body') == row.get('body')
        if marker not in current.get('body', '') and not legacy_pending:
            raise ValueError('publication operation marker differs')
        _module_context['atomic_json'](directory/'publication-body.json', dict(body=body))
        request(['api', '--method', 'PATCH', 'repos/Khalid9814/baloot-platform/issues/comments/'+str(row['id']),
                 '--input', str(directory/'publication-body.json')])
    current = _module_context['json'].loads(request(['api', 'repos/Khalid9814/baloot-platform/issues/comments/'+str(row['id'])]))
    if current.get('body') != body or current.get('issue_url') != _module_context['ISSUE_URL']:
        raise ValueError('publication readback differs')
