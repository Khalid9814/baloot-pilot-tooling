"""Adopt answered legacy scope receipts only when their complete authority remains current."""
# LIBRARY_ADMISSION: receipt and marker JSON | json@3.12 | loads |
#     Python 3.12 json docs checked 2026-11-25 | sup/owner_telegram_parts/scope_backfill.py
# LIBRARY_ADMISSION: receipt and incident identity | hashlib@3.12 | sha256().hexdigest |
#     Python 3.12 hashlib docs checked 2026-11-25 | sup/owner_telegram_parts/scope_backfill.py
# LIBRARY_ADMISSION: marker, grant and escalation file checks | pathlib@3.12 |
#     Path.read_text, Path.read_bytes, Path.exists, Path.is_file, Path.is_symlink |
#     Python 3.12 pathlib docs checked 2026-11-25 | sup/owner_telegram_parts/scope_backfill.py
# LIBRARY_ADMISSION: chain inventory and receipt binding | existing in-repo helpers |
#     plan_owner.CHAIN.inventory/verify/seed_plan, owner_record.receipt, pr_lifecycle.scope_blocker |
#     source receipts in sup/plan_owner.py, sup/owner_record.py, sup/pr_lifecycle.py, checked 2026-11-25 |
#     sup/owner_telegram_parts/scope_backfill.py


def adopt(bridge, data):
    from plan_owner import CHAIN, PAIR
    from owner_record import receipt
    from pr_lifecycle import scope_blocker

    text = bridge.chain.read_text()
    plan = bridge._owner_api.json.loads(bridge.plan.read_text()) if bridge.plan.exists() else CHAIN.seed_plan(text)
    inventory = CHAIN.inventory(bridge.ledger.read_text(), plan)
    CHAIN.verify(text, inventory)
    backfills = data.setdefault('scope_backfills', {})
    known = {}
    for section in ('questions', 'scope_backfills'):
        for row in data.get(section, {}).values():
            saved = row.get('receipt')
            if isinstance(saved, dict) and isinstance(saved.get('reference'), str):
                known[saved['reference']] = (section, row)

    for item in inventory:
        try:
            block = bridge._owner_api.json.loads(item[4])
            if not isinstance(block, str):
                raise ValueError('receipt-block')
            pair = PAIR.fullmatch(block)
            fields = bridge._owner_api.pr_scope(pair[2]) if pair else None
            if not fields:
                continue
            if pair[3] != 'اعتمد':
                continue
            line = int(item[1].split('-')[0])
            saved = receipt(line, block)
        except (IndexError, TypeError, ValueError, KeyError):
            bridge.audit('refused', reason='legacy-scope-malformed')
            continue
        ref = saved['reference']
        prior = known.get(ref)
        if prior and 'release_binding' in prior[1]:
            continue
        existing_row = prior[1] if prior else None
        if existing_row and existing_row.get('application') not in (
                'failed', 'release-deferred', 'release-unrelated', 'recorded-only'):
            continue
        question = pair[2]
        previous_pending = existing_row.get('pending', {}) if existing_row else {}
        if existing_row and (
                existing_row.get('receipt') != saved or
                ('question' in existing_row and existing_row['question'] != question) or
                (not isinstance(previous_pending, dict)) or
                previous_pending.get('answer', pair[3]) != pair[3] or
                ('update_id' in previous_pending and
                 (type(previous_pending['update_id']) is not int or previous_pending['update_id'] < 0))):
            bridge.audit('refused', reason='legacy-scope-row-mismatch', line=saved['line'])
            continue
        pr = fields['pr']
        identity = bridge._owner_api.hashlib.sha256(block.encode()).hexdigest()
        marker = bridge.state/f'owner-scope-{pr}'
        grant_path = bridge.state/'owner-grants'/f'scope-{pr}-{identity}.json'
        escalation = bridge.state/f'ESCALATE-{pr}'
        try:
            if marker.is_symlink() or grant_path.parent.is_symlink() or grant_path.is_symlink():
                raise ValueError('unsafe-path')
            marker_value = bridge._owner_api.json.loads(marker.read_bytes())
            grant_value = bridge._owner_api.json.loads(grant_path.read_bytes())
            if (not escalation.is_file() or escalation.is_symlink()):
                raise ValueError('incident')
            incident = escalation.read_bytes()
            digest = bridge._owner_api.hashlib.sha256(incident).hexdigest()
            expected = dict(operation='scope', repo=bridge._owner_api.REPO, pr=pr,
                            evidence_url=ref, paths=fields['paths'])
            if marker_value != expected or grant_value != expected:
                raise ValueError('grant')
            if not scope_blocker(incident, pr, fields['paths']):
                raise ValueError('incident')
        except (OSError, ValueError, KeyError, TypeError):
            bridge.audit('refused', reason='legacy-scope-unbound', line=saved['line'])
            continue

        if existing_row and 'scope_incident_sha256' in existing_row:
            if existing_row['scope_incident_sha256'] != digest:
                bridge.audit('refused', reason='legacy-scope-incident-changed', line=saved['line'])
                continue
        update_id = previous_pending.get('update_id')
        if type(update_id) is not int or update_id < 0:
            update_id = 'ledger-'+str(saved['line'])
        pending = dict(previous_pending, update_id=update_id, answer=pair[3])
        binding = dict(grant=identity, epoch='', operation='scope',
                       paths=sorted(fields['paths']), escalation_sha256=digest)
        row = existing_row or dict(question=question, receipt=saved, chat_id=bridge.chat,
                                   pending=pending)
        row.update(question=question, receipt=saved, pending=pending,
                   release_binding=binding, application='release-deferred',
                   release_exit_code=3, completion_pending=True)
        if prior is None:
            backfills[ref] = row
        bridge.save(data)
        known[ref] = prior or ('scope_backfills', row)
