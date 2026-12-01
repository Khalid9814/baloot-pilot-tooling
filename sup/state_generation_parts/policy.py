def two_way(_module_context, /, name):
    return bool(
        name == 'evidence/index.sqlite3'
        or _module_context['re'].fullmatch(
            'evidence/[1-9][0-9]*/[0-9a-f]{40}/'
            '[A-Za-z0-9][A-Za-z0-9._:-]{0,127}/(?:transcript[.]md|identity[.]json)',
            name,
        )
        or _module_context['re'].match('(evidence|last-block|fixcount)-', name)
        or _module_context['re'].fullmatch('repair-notes-[0-9]+\\.md', name)
    )


def central_epoch(_module_context, /, name):
    return bool(
        _module_context['re'].fullmatch(
            '(?:pr-lifecycle-[0-9]+\\.json|nochange-count-[0-9]+)',
            name,
        )
    )


def central_replica(_module_context, /, name):
    return (
        bool(
            _module_context['re'].fullmatch(
                'counter-projections/[1-9][0-9]*\\.json',
                name,
            )
        )
        or _module_context['central_epoch'](name)
        or bool(
            _module_context['re'].fullmatch(
                '(?:guidance-[0-9]+\\.md|guidance-used-[0-9]+-[A-Za-z0-9-]+\\.md|lastclaim-[0-9]+)',
                name,
            )
        )
    )


def selected(_module_context, /, name):
    p = _module_context['Path'](name)
    if p.as_posix().startswith('evidence/index.sqlite3-'):
        return False
    return (
        bool(p.parts)
        and not p.is_absolute()
        and '..' not in p.parts
        and p.parts[0] not in _module_context['EXCLUDED']
        and not any(
            x == 'wake-receipts'
            or x.startswith('.')
            or x.endswith(('.lock', '.mutex', '.tmp', '.log'))
            for x in p.parts
        )
        and not p.parts[0].startswith(
            (
                'priority-task',
                'ALERTS',
                'claimlock-',
                'working-',
                'ESCALATE-',
                'botreq',
                'ready-at-',
                'gatepass-',
                'arwait-',
                'mainred-',
                'load-paused-',
                'choose-',
                'github-ci-only',
                'owner-approved-github-',
            )
        )
        and p.parts[0]
        not in (
            'focus-only.txt',
            'no-light-gate-codes',
            'decision-generation.json',
            'decision-current.json',
        )
    )


def sha(_module_context, /, raw):
    return _module_context['hashlib'].sha256(raw).hexdigest()


def evidence_pr(_module_context, /, name):
    match = _module_context['re'].fullmatch(
        'evidence-([0-9]+)\\.md(?:\\.identity\\.json)?',
        name,
    )
    return match[1] if match else None


def evidence_names(_module_context, /, pr):
    return (
        'evidence-' + pr + '.md',
        'evidence-' + pr + '.md.identity.json',
    )


def bound_evidence(_module_context, /, record, pr, claim, head, central_leases=()):
    try:
        name, side = _module_context['evidence_names'](pr)
        raw = _module_context['base64'].b64decode(
            record['files'][name]['data'],
            validate=True,
        )
        sealed = _module_context['json'].loads(
            _module_context['base64'].b64decode(
                record['files'][side]['data'],
                validate=True,
            )
        )
        producer = record['custody'][pr]['producer']
        leases = central_leases
        return (
            bool(raw.strip())
            and sealed.get('version') == 1
            and sealed.get('pr') == int(pr)
            and sealed.get('head') == head
            and bool(_module_context['re'].fullmatch('[0-9a-f]{40}', head or ''))
            and sealed.get('sha256') == _module_context['sha'](raw)
            and producer['host'] == claim['host']
            and producer['run'] == sealed.get('run')
            and producer['head'] == head
            and producer['completed'] >= claim['since']
            and all(
                lease.get('host') == claim['host']
                and lease.get('run') == sealed['run']
                and all(
                    lease.get('identity', {}).get(key) == claim['identity'][key]
                    for key in ('pid', 'boot', 'created')
                )
                for lease in leases
            )
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


def revision(_module_context, /, files):
    return _module_context['sha'](
        _module_context['json'].dumps(
            {
                name: row['sha256']
                for name, row in files.items()
                if not _module_context['re'].fullmatch(
                    'counter-projections/[1-9][0-9]*\\.json',
                    name,
                )
            },
            sort_keys=True,
            separators=(',', ':'),
        ).encode()
    )


def authoritative(_module_context, /, name, pr):
    return (
        name == 'evidence/index.sqlite3'
        or bool(
            _module_context['re'].fullmatch(
                'evidence/' + _module_context['re'].escape(str(pr))
                + '/[0-9a-f]{40}/[A-Za-z0-9][A-Za-z0-9._:-]{0,127}/(?:transcript[.]md|identity[.]json)',
                name,
            )
        )
        or
        bool(
            _module_context['re'].fullmatch(
                'counter-projections/'
                + _module_context['re'].escape(str(pr))
                + '\\.json',
                name,
            )
        )
        or name
        in {
            'fix-round-limit',
            'no-light-gate-codes',
            'focus-only.txt',
            'prep-first.txt',
            'owner-approval-mode',
            'owner-approval-cutover.json',
            'owner-preapproved-github.tsv',
        }
        or bool(
            _module_context['re'].fullmatch(
                '(?:evidence|guidance|fixcount|last-block|nochange-real|nochange-count|'
                'nochange-sig|pr-lifecycle|owner-scope|owner-continue|owner-approved-github|'
                'github-ci-only|squash|packet-amendment|pending-squash|ESCALATE)-'
                + _module_context['re'].escape(str(pr))
                + '(?:\\.md(?:\\.identity\\.json)?|\\.json|\\.bundle)?',
                name,
            )
        )
        or bool(
            _module_context['re'].fullmatch(
                'owner-grants/(?:continue|scope)-'
                + _module_context['re'].escape(str(pr))
                + '-[0-9a-f]{64}\\.json',
                name,
            )
        )
    )


def terminal_authority(_module_context, /, record, pr=None):
    """Terminal records plus the leases that bind them to a published PR."""
    files = dict(record['files'], **record.get('authority', {}))
    terminal = set()
    for name in files:
        match = _module_context['re'].fullmatch(
            'task-terminal/([A-Za-z0-9][A-Za-z0-9._-]*)\\.json',
            name,
        )
        if not match:
            continue
        lease = files.get('task-leases/' + match[1] + '.json')
        if lease is None:
            continue
        row = _module_context['json'].loads(
            _module_context['base64'].b64decode(lease['data'], validate=True)
        )
        if (
            not isinstance(row, dict)
            or row.get('task_code') != match[1]
            or (
                row.get('pr') is not None
                and (type(row['pr']) is not int or row['pr'] <= 0)
            )
        ):
            raise ValueError('invalid terminal task PR binding')
        if row.get('pr') is not None and (pr is None or str(row['pr']) == str(pr)):
            terminal.update((name, 'task-leases/' + match[1] + '.json'))
    return terminal


def pr_revision(_module_context, /, record, pr):
    files = dict(record['files'], **record.get('authority', {}))
    terminal = _module_context['terminal_authority'](record, pr)
    return _module_context['revision'](
        {
            name: row
            for name, row in files.items()
            if _module_context['authoritative'](name, pr)
            or (name in terminal and name.startswith('task-terminal/'))
        }
    )


class IndexTransfer:
    @staticmethod
    def tuple_names(context, record):
        row = record.get('files', {}).get('evidence/index.sqlite3')
        if row is None:
            return set()
        from primary_evidence_parts.evidence import prepare_index_transfer
        return set(prepare_index_transfer(row, context['tempfile'].gettempdir())[1])

    @staticmethod
    def complete_manifest(context, manifest, source, peer):
        row = manifest.get('evidence/index.sqlite3')
        if (row is None or
                peer.get('files', {}).get('evidence/index.sqlite3', {}).get('sha256') == row['sha256']):
            return
        from primary_evidence_parts.evidence import prepare_index_transfer
        _, tuples, _ = prepare_index_transfer(row, context['tempfile'].gettempdir())
        for name, digest in tuples.items():
            if source['files'].get(name, {}).get('sha256') != digest:
                raise ValueError('indexed evidence tuple incomplete or stale')
            manifest[name] = source['files'][name]

    @staticmethod
    def reconcile_install(context, current, incoming, deferred):
        helpers = context['_state_policy'].IndexTransfer
        names = helpers.tuple_names(context, current) | helpers.tuple_names(context, incoming)
        group = names | {'evidence/index.sqlite3'}
        deferred.update(group if group.intersection(deferred) else ())
        return names
