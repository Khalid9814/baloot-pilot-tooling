"""Proof-scoped compatibility counters; unknown cross-host history is not a budget.

Central fresh/adopted accounting supplies count authority. A worker can only
request a known prior: its receipt/ledger must be a monotonic prefix of that
actual central source, or reviewed migration must cover its exact legacy bytes.
Hidden receipts are local bookkeeping, never worker output or revision inputs.
"""
import base64
import hashlib
import json
import os
import stat
from pathlib import Path
import re

SCHEMA = 'repair-counter-projection/v1'
RECEIPT = 'repair-counter-receipt/v1'
REPO = 'Khalid9814/baloot-platform'


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def read(path, limit=4 * 1024 * 1024):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    try:
        before = os.fstat(fd)
        _require(stat.S_ISREG(before.st_mode) and before.st_size <= limit, 'bounded regular counter record required')
        parts = []; size = 0
        while True:
            chunk = os.read(fd, min(65536, limit + 1 - size))
            if not chunk: break
            parts.append(chunk); size += len(chunk)
            _require(size <= limit, 'counter record exceeds byte limit')
        after = os.fstat(fd)
        _require((before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns) ==
                 (after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns), 'counter record changed during read')
        return b''.join(parts)
    finally:
        os.close(fd)


def proof_name(pr):
    return 'counter-projections/' + pr + '.json'


def _proofs(manifest):
    supplied = manifest.get('counter_projections', {})
    _require(isinstance(supplied, dict), 'invalid counter projection inventory')
    proofs = dict(supplied)
    for name, value in manifest['files'].items():
        match = re.fullmatch(r'counter-projections/([1-9][0-9]*)\.json', name)
        if match:
            proof = json.loads(_raw(value)); pr = match[1]
            _require(pr not in proofs or proofs[pr] == proof, 'counter transport proof conflicts with metadata')
            proofs[pr] = proof
    return proofs


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def counter(name):
    match = re.fullmatch(r'fixcount-([1-9][0-9]*)', name)
    return match[1] if match else None


def _raw(record):
    raw = base64.b64decode(record['data'], validate=True)
    _require(hashlib.sha256(raw).hexdigest() == record['sha256'], 'counter source content hash differs')
    return raw


def _record(raw):
    return dict(data=base64.b64encode(raw).decode(), sha256=hashlib.sha256(raw).hexdigest())


def _row(files, pr):
    record = files.get(f'pr-lifecycle-{pr}.json')
    _require(isinstance(record, dict), 'counter accounting source missing')
    row = json.loads(_raw(record))
    _require(isinstance(row, dict), 'counter accounting source invalid')
    return row, record['sha256']


def _reviewed_credit(row, pr, credit):
    request = credit['request']; sha = request.get('proof_sha256')
    encoded = row.get('maintenance_proofs', {}).get(sha)
    _require(isinstance(encoded, str), 'counter credit proof missing')
    raw = bytes.fromhex(encoded)
    _require(hashlib.sha256(raw).hexdigest() == sha, 'counter credit proof bytes differ')
    proof = json.loads(raw)
    _require(proof.get('schema') == 'repair-maintenance/v1' and proof.get('operation') == 'credit' and
             proof.get('repo') == REPO and type(proof.get('pr')) is int and proof['pr'] == int(pr) and
             proof.get('attempts') == request.get('attempts') and proof.get('reason') == request.get('reason') and
             proof.get('checkpoint') == request.get('checkpoint') and isinstance(proof.get('sources'), dict) and proof['sources'] and
             all(isinstance(key, str) and key and isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value)
                 for key, value in proof['sources'].items()), 'counter credit proof does not bind reviewed attempts')


def _account(row, pr):
    try:
        from repair_lifecycle.rounds import ledger, count
    except ImportError as error:
        raise ValueError('counter accounting verifier unavailable') from error
    value = ledger(row)
    _require(isinstance(value.get('adoption'), dict) and isinstance(value['adoption'].get('request'), dict),
             'counter accounting adoption missing')
    if not value['adoption'].get('creation_receipt'):
        from repair_lifecycle.creation_ready import maintenance
        _require(maintenance(int(pr), row), 'counter reviewed adoption proof missing')
    for credit in value['credits']:
        _reviewed_credit(row, pr, credit)
    return value, count(row)


def _projection(files, pr):
    row, lifecycle = _row(files, pr)
    ledger, count = _account(row, pr)
    raw = (str(count) + '\n').encode()
    return dict(schema=SCHEMA, pr=int(pr), lifecycle_sha256=lifecycle, ledger_sha256=digest(ledger),
                source_sha256=digest(ledger['adoption']), count=count,
                sha256=hashlib.sha256(raw).hexdigest()), ledger, raw


def _validate(manifest, pr):
    proof = _proofs(manifest).get(pr)
    expected, ledger, raw = _projection(manifest['files'], pr)
    _require(proof == expected, 'counter projection proof differs from exact source')
    _require(manifest['files'].get('fixcount-' + pr) == _record(raw), 'counter projection bytes differ from ledger count')
    return proof, ledger


def _receipt_path(state, pr):
    from state_generation import checked_member
    return checked_member(Path(state), Path(state) / '.counter-projections' / (pr + '.json'), 'counter projection receipt')


def snapshot(state, host, files):
    """Actual source validator runs only for the central issuance role."""
    projections = {}; receipts = {}
    directory = _receipt_path(state, '1').parent
    if host != 'khalidWorks' and directory.exists():
        for path in sorted(directory.glob('*.json')):
            pr = path.stem
            _require(re.fullmatch('[1-9][0-9]*', pr), 'invalid counter receipt name')
            try:
                raw = read(_receipt_path(state, pr), 4 * 1024 * 1024)
                if raw is not None:
                    receipts[pr] = json.loads(raw)
            except (OSError, ValueError, TypeError):
                receipts[pr] = dict(unreadable=True)  # No permission; retain source history and isolate this prior.
    if host == 'khalidWorks':
        for name in list(files):
            if re.fullmatch(r'counter-projections/[1-9][0-9]*\.json', name):
                del files[name]
        for name in list(files):
            match = re.fullmatch(r'pr-lifecycle-([1-9][0-9]*)\.json', name)
            if not match:
                continue
            pr = match[1]
            try:
                candidate = json.loads(_raw(files[name]))
                if not isinstance(candidate, dict) or 'rounds' not in candidate:
                    continue
                from repair_lifecycle.creation_ready import ready
            except (ValueError, TypeError, ImportError):
                continue
            if not ready(state, int(pr)):
                continue
            # ready's fresh/adoption read must agree with this exact snapshot.
            from state_generation import checked_member
            actual = read(checked_member(Path(state), Path(state) / name, 'counter source'))
            _require(actual is not None and hashlib.sha256(actual).hexdigest() == files[name]['sha256'],
                     'counter source changed during validation')
            try:
                proof, _, raw = _projection(files, pr)
            except (ValueError, KeyError, TypeError, AttributeError):
                continue  # Missing/forged reviewed credit never grants projection authority.
            projections[pr] = proof
            files['fixcount-' + pr] = _record(raw)
            files[proof_name(pr)] = _record(json.dumps(proof, sort_keys=True, separators=(',', ':')).encode())
    return dict(counter_projections=projections, counter_receipts=receipts)


def _prefix(old, new):
    if (old.get('schema') != new.get('schema') or old.get('baseline') != new.get('baseline') or
            old.get('adoption') != new.get('adoption') or len(old['attempts']) > len(new['attempts']) or
            new['credits'][:len(old['credits'])] != old['credits']):
        return False
    for before, after in zip(old['attempts'], new['attempts']):
        if (before['id'] != after['id'] or before['ordinal'] != after['ordinal'] or
                before['reservation'] != after['reservation'] or after['steps'][:len(before['steps'])] != before['steps'] or
                before.get('completion') is not None and before['completion'] != after.get('completion')):
            return False
    return True


def _prior(local, pr, raw, current_row, current):
    """Local JSON is only a request; current central immutable history proves it."""
    try:
        from repair_lifecycle.rounds import ledger, count
    except ImportError:
        return False
    candidates = []
    receipt = local.get('counter_receipts', {}).get(pr)
    if isinstance(receipt, dict) and receipt.get('schema') == RECEIPT and receipt.get('pr') == int(pr):
        proof = receipt.get('projection'); old = receipt.get('ledger')
        if isinstance(proof, dict) and isinstance(old, dict):
            try:
                validated = ledger(dict(rounds=old))
                _require(proof.get('schema') == SCHEMA and proof.get('pr') == int(pr) and
                         proof.get('ledger_sha256') == digest(validated) and proof.get('source_sha256') == digest(validated['adoption']) and
                         proof.get('count') == count(dict(rounds=validated)) and
                         proof.get('sha256') == hashlib.sha256((str(proof['count']) + '\n').encode()).hexdigest(),
                         'counter prior receipt invalid')
                if proof['sha256'] == hashlib.sha256(raw).hexdigest():
                    candidates.append(validated)
            except (ValueError, KeyError, TypeError, AttributeError):
                pass
    try:
        row, _ = _row(local['files'], pr)
        old, number = _account(row, pr)
        if raw == (str(number) + '\n').encode():
            candidates.append(old)
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    for old in candidates:
        # Current reviewed credit proofs are mandatory, including old credits.
        try:
            if _prefix(old, current):
                for credit in old['credits']:
                    _reviewed_credit(current_row, pr, credit)
                return True
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return False


def _migration(row, pr, raw, prior_lifecycle=None):
    adoption = row['rounds']['adoption']; request = adoption['request']
    for sha, encoded in row.get('maintenance_proofs', {}).items():
        try:
            proof_raw = bytes.fromhex(encoded)
            if hashlib.sha256(proof_raw).hexdigest() != sha or request.get('token') != sha[:32]:
                continue
            proof = json.loads(proof_raw)
            if (proof.get('schema') == 'repair-maintenance/v1' and proof.get('operation') == 'adopt' and
                    proof.get('repo') == REPO and proof.get('pr') == int(pr) and proof.get('unknown') is False and
                    request == dict(inventory=proof.get('inventory'), baseline=proof.get('baseline'),
                                    reason=proof.get('reason'), token=sha[:32]) and
                    proof.get('sources', {}).get('legacy-counter:sknana:fixcount-' + pr) == hashlib.sha256(raw).hexdigest() and
                    (prior_lifecycle is None or proof.get('sources', {}).get('legacy-lifecycle:sknana:pr-lifecycle-' + pr + '.json') == prior_lifecycle)):
                return True
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return False


def account_record(record):
    try:
        value = json.loads(_raw(record))
        return isinstance(value, dict) and 'rounds' in value
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


def permitted(local, remote, pr):
    _, current = _validate(remote, pr)
    ours = local['files'].get('fixcount-' + pr)
    row, _ = _row(remote['files'], pr)
    prior = local['files'].get('pr-lifecycle-' + pr + '.json')
    if account_record(prior):
        try:
            previous, _ = _account(json.loads(_raw(prior)), pr)
            matching = _prefix(previous, current)
        except (ValueError, KeyError, TypeError, AttributeError):
            matching = False
        if not matching:
            return ours is not None and _migration(row, pr, _raw(ours), prior['sha256'])
    if ours is None or ours == remote['files']['fixcount-' + pr]:
        return True
    return _prior(local, pr, _raw(ours), row, current) or _migration(row, pr, _raw(ours))


def exchange(local, remote, previous, pull, push, deleted, conflicts):
    """Handle every counter before the generic two-way path can grant a push."""
    names = {name for name in local['files'].keys() | remote['files'].keys() if counter(name)}
    for member in local['files'].keys() | remote['files'].keys():
        match = re.fullmatch(r'pr-lifecycle-([1-9][0-9]*)\.json', member)
        if match and (account_record(local['files'].get(member)) or account_record(remote['files'].get(member))):
            names.add('fixcount-' + match[1])
    handled = set(); granted = {}
    for name in sorted(names):
        pr = counter(name); ours = local['files'].get(name); theirs = remote['files'].get(name)
        proof = _proofs(remote).get(pr)
        if proof is not None:
            handled.add(proof_name(pr))
            _validate(remote, pr)
            if permitted(local, remote, pr):
                pull[name] = theirs; granted[pr] = proof
                pull[proof_name(pr)] = remote['files'].get(proof_name(pr),
                    _record(json.dumps(proof, sort_keys=True, separators=(',', ':')).encode()))
            else:
                conflicts[name] = dict(versions=dict(local={name: ours} if ours else {}, remote={name: theirs}))
        elif ours and theirs and ours != theirs:
            conflicts[name] = dict(versions=dict(local={name: ours}, remote={name: theirs}))
        elif theirs:
            pull[name] = theirs
        elif name in previous:
            deleted.append(name)  # Existing acknowledged-absence/live-custody contract.
        else:
            conflicts[name] = dict(versions=dict(local={name: ours} if ours else {}, remote={}))
        lifecycle = 'pr-lifecycle-' + pr + '.json'
        left, right = local['files'].get(lifecycle), remote['files'].get(lifecycle)
        if pr not in granted and (left != right or ours != theirs) and (account_record(left) or account_record(right)):
            pull.pop(name, None)
            if name in deleted:deleted.remove(name)
            conflicts[name] = dict(versions=dict(local={name:ours} if ours else {}, remote={name:theirs} if theirs else {}))
            conflicts[lifecycle] = dict(versions=dict(local={lifecycle:left} if left else {}, remote={lifecycle:right} if right else {}))
            handled.add(lifecycle)
        handled.add(name)
    return handled, granted


def preflight(state, incoming, current, *, worker_output=False):
    _require('counter_receipts' not in incoming, 'counter receipt is host-local, not incoming authority')
    if worker_output:
        _require(not incoming.get('counter_projections') and
                 not any(budget(name) for name in incoming['files']) and
                 not any(budget(name) for name in incoming.get('deleted', [])),
                 'worker cannot publish counter authority')
    proofs = _proofs(incoming)
    _require(all(isinstance(pr, str) and re.fullmatch('[1-9][0-9]*', pr) for pr in proofs),
             'invalid counter projection inventory')
    incoming['counter_projections'] = proofs
    for pr in proofs:
        _validate(incoming, pr)
        _require(permitted(current, incoming, pr), 'counter legacy bytes require reviewed migration or exact prior source')
    for name in incoming['files'].keys() | set(incoming.get('deleted', [])):
        match = re.fullmatch(r'pr-lifecycle-([1-9][0-9]*)\.json', name)
        if match and match[1] not in proofs and (account_record(current['files'].get(name)) or account_record(incoming['files'].get(name))):
            _require(incoming['files'].get(name) == current['files'].get(name), 'counter accounting source cannot downgrade without proof')
    for name, value in incoming['files'].items():
        pr = counter(name)
        if pr is None or pr in proofs:
            continue
        ours = current['files'].get(name)
        _require(ours is None or ours == value or opaque(ours, value), 'bare counter replacement has no proven accounting authority')


def installed(state, incoming, deferred):
    from pr_lifecycle import save
    for pr, proof in incoming.get('counter_projections', {}).items():
        if 'fixcount-' + pr in deferred or f'pr-lifecycle-{pr}.json' in deferred:
            continue
        _, ledger = _validate(incoming, pr)
        value = dict(schema=RECEIPT, pr=int(pr), projection=proof, ledger=ledger)
        path = _receipt_path(state, pr)
        path.parent.mkdir(exist_ok=True)
        save(path, value, durable=True)


def authority(incoming, name):
    pr = counter(name)
    return pr is not None and pr in incoming.get('counter_projections', {})


def budget(name):
    return bool(counter(name) or name.startswith('counter-projections/') or
                re.fullmatch(r'(?:pr-lifecycle-[1-9][0-9]*\.json|nochange-count-[1-9][0-9]*)', name))


def opaque(before, after):
    # Old recovery fixtures may carry diagnostics in this filename. Neither
    # opaque stream can become a readable compatibility budget.
    return all(not re.fullmatch(rb'[0-9]{1,10}\n?', _raw(value)) for value in (before, after))


def claim_source(state, pr, values):
    """Central inline collector derives a proof only from its ACTUAL source."""
    from state_generation import checked_member, state_root
    state = state_root(state); pr = str(pr)
    _require(re.fullmatch('[1-9][0-9]*', pr), 'invalid claim counter PR')
    name = 'pr-lifecycle-' + pr + '.json'
    path = checked_member(state, state / name, 'claim counter source')
    raw = read(path)
    if raw is None:
        return values
    files = {name: _record(raw)}
    source = snapshot(state, 'khalidWorks', files)
    proof = source['counter_projections'].get(pr)
    if proof is None:
        return values
    stamp = path.stat().st_mtime_ns
    output = dict(values)
    for member in ('fixcount-' + pr, name, proof_name(pr)):
        output[member] = dict(files[member], mtime_ns=stamp)
    return output


def claim_preflight(state, values, before):
    """Claim refresh is a central pull; payload JSON cannot select direction."""
    files = {name: dict(data=value['data'], sha256=value['sha256']) for name, value in values.items() if value is not None}
    current_files = {name: dict(data=value['data'], sha256=value['sha256']) for name, value in before.items() if value is not None}
    prs = {counter(name) for name in values if counter(name)}
    receipts = {}
    for pr in prs:
        raw = read(_receipt_path(state, pr), 4 * 1024 * 1024)
        if raw is not None:
            receipts[pr] = json.loads(raw)
        old = current_files.get('fixcount-' + pr)
        if old is not None and values.get('fixcount-' + pr) is None:
            _require(not re.fullmatch(rb'[0-9]{1,10}\n?', _raw(old)),
                     'claim counter absence cannot erase unaccounted numeric history')
    incoming = dict(version=1, files=files)
    current = dict(files=current_files, counter_receipts=receipts)
    preflight(state, incoming, current)
    return incoming


def quarantinable(name):
    return bool(counter(name) or re.fullmatch(r'pr-lifecycle-[1-9][0-9]*\.json', name))


def claim_preserve(state, incoming, before):
    from state_generation import preserve_versions
    losing = {name: dict(data=value['data'], sha256=value['sha256']) for name, value in before.items()
              if value is not None and budget(name) and incoming['files'].get(name) != dict(data=value['data'], sha256=value['sha256'])}
    if losing:
        names = sorted(losing)
        winning = {name: incoming['files'][name] for name in names if name in incoming['files']}
        preserve_versions(Path(state), 'claim-counter-' + digest(names), dict(local=losing, remote=winning), names, packed=True)
