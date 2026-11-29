def custody(_module_context, /, state, files, host):
    """Observation only: never transfer or retire another host's claim markers."""
    result = {}
    for pr in {_module_context['evidence_pr'](n) for n in files} - {None}:
        row = {}
        claim = state / ('claimlock-' + pr)
        try:
            if claim.is_symlink():
                raise ValueError('symlink claim')
            paths = [claim / n for n in ('holder', 'identity.json', 'generation')]
            if any((p.is_symlink() for p in paths)):
                raise ValueError('symlink claim metadata')
            owner, pid = paths[0].read_text().split()
            identity = _module_context['json'].loads(paths[1].read_text())
            generation = paths[2].read_text().strip()
            if (owner not in ('khalidWorks', 'sknana')
                    or type(identity['pid']) is not int
                    or identity['pid'] != int(pid)
                    or (int(pid) <= 0)
                    or (not identity['boot'])
                    or (type(identity['created']) not in (int, float))
                    or (not _module_context['math'].isfinite(identity['created']))
                    or (identity['created'] <= 0)
                    or (not _module_context['re'].fullmatch('[0-9a-f]{32}', generation))):
                raise ValueError('invalid claim')
            working = state / ('working-' + pr)
            if working.is_symlink():
                raise ValueError('symlink working marker')
            if working.exists():
                value = _module_context['json'].loads(working.read_text())
                if value != int(pid) and value != identity:
                    raise ValueError('working owner differs')
            row['claim'] = dict(host=owner, identity=identity, generation=generation, since=paths[2].stat().st_mtime)
        except (OSError, ValueError, KeyError, TypeError):
            pass
        try:
            name, side = _module_context['evidence_names'](pr)
            sealed = _module_context['json'].loads(
                _module_context['base64'].b64decode(files[side]['data'], validate=True)
            )
            run = sealed['run']
            if not isinstance(run, str) or not _module_context['re'].fullmatch('prep[0-9]+\\.[A-Za-z0-9]+', run):
                raise ValueError('invalid run')
            root = state.parent / 'baloot-runs' / run
            receipt = root / 'gate-run.json'
            if root.parent.is_symlink() or root.is_symlink() or receipt.is_symlink():
                raise ValueError('symlink run receipt')
            gate = _module_context['json'].loads(receipt.read_text())
            if (not isinstance(gate, dict) or gate.get('complete') is not True
                    or gate.get('head') != sealed['head']):
                raise ValueError('unbound run receipt')
            row['producer'] = dict(host=host, run=run, head=gate['head'], completed=receipt.stat().st_mtime)
        except (OSError, ValueError, KeyError, TypeError):
            pass
        row['hold_blocked'] = any(
            p.exists() or p.is_symlink()
            for p in (claim / 'holder', state / ('working-' + pr))
        )
        hold = _module_context['checked_member'](state, state / ('ESCALATE-' + pr + '.owner-hold'), 'owner hold')
        if hold.is_file() and hold.read_bytes().strip():
            row['owner_hold'] = _module_context['sha'](hold.read_bytes())
        alert = _module_context['checked_member'](
            state, state / ('ALERTS-state-evidence-' + pr + '.json'), 'evidence alert'
        )
        if alert.is_file():
            pinned = _module_context['json'].loads(alert.read_text()).get('expected_quarantine')
            if pinned is not None:
                row['expected_quarantine'] = pinned
        if host == 'khalidWorks' and (not row.get('owner_hold')):
            retained = _module_context['retained_owner_hold'](state, pr, files)
            if retained:
                row['owner_hold'] = retained['hold_sha256']
                row.setdefault('expected_quarantine', retained)
        row['leases'] = []
        for path in sorted((state / 'task-leases').glob('*.json')):
            try:
                if path.is_symlink():
                    raise ValueError('symlink lease')
                lease = _module_context['json'].loads(path.read_text())
                if not isinstance(lease, dict):
                    raise ValueError('invalid lease')
                if str(lease.get('pr')) == pr and lease.get('phase') not in ('released', 'recovered'):
                    row['leases'].append({k: lease.get(k) for k in ('host', 'run', 'identity', 'generation', 'phase')})
            except (OSError, ValueError, TypeError):
                row['leases'].append({'invalid': True})
        result[pr] = row
    return result
