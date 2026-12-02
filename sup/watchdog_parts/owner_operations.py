"""Read-only stalled owner operation alerts for the final watchdog pass."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


UNAVAILABLE = ('WARN', 'owner operation state unavailable; stall observation incomplete')
STATUSES = {'sending', 'sent', 'uncertain', 'recording', 'worker-recording', 'answered'}
PHASES = {'delivery', 'recording', 'completion', 'notification', 'complete'}
REASONS = {
    'delivery-pending', 'delivery-uncertain', 'operation-recovery',
    'operation-complete', 'operation-rearmed', 'notification-pending',
}


def _unavailable(context):
    context['outcomes']['owner-operations'] = 'unknown'
    context['sources']['owner-operations-unavailable'] = 'owner-operations'
    return {'owner-operations-unavailable': UNAVAILABLE}, {}


def _timestamp(value):
    if not isinstance(value, str):
        raise ValueError('timestamp unavailable')
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        raise ValueError('timestamp unavailable')
    if parsed.isoformat(timespec='seconds').replace('+00:00', 'Z') != value:
        raise ValueError('timestamp unavailable')
    return parsed


def collect(state_root, now, context):
    """Return static alerts and incident identities from a bounded state snapshot."""
    path = Path(state_root) / 'owner-telegram-state.json'
    try:
        if not path.exists() and not path.is_symlink():
            context['outcomes']['owner-operations'] = 'healthy'
            return {}, {}
        from sup.repair_lifecycle.records import read
        raw = read(path)
    except (OSError, ValueError):
        return _unavailable(context)
    if raw is None:
        context['outcomes']['owner-operations'] = 'healthy'
        return {}, {}
    try:
        text = raw.decode('utf-8', errors='strict')
        document = json.loads(text)
        if not isinstance(document, dict) or not isinstance(document.get('questions'), dict):
            raise ValueError('invalid owner state')
        rows = document['questions']
        if any(not isinstance(row, dict) for row in rows.values()):
            raise ValueError('invalid owner row')
        alerts = {}
        incidents = {}
        for row in rows.values():
            status = row.get('status')
            if status is None:
                continue
            if status not in STATUSES:
                raise ValueError('unknown owner status')
            legacy_delivery = 'phase' not in row
            if legacy_delivery:
                if status not in ('sending', 'uncertain'):
                    continue
                phase = 'delivery'
                reason = 'delivery-pending' if status == 'sending' else 'delivery-uncertain'
            else:
                phase = row.get('phase')
                reason = row.get('reason_code')
                if phase not in PHASES or reason not in REASONS:
                    raise ValueError('unknown owner lifecycle label')
                if phase == 'complete':
                    continue
                if phase == 'delivery' and status not in ('sending', 'uncertain'):
                    continue
                stamp = _timestamp(row.get('last_transition_at'))
                age = int((now - stamp).total_seconds() // 60)
                if age < 15:
                    continue
            operation_id = row.get('id')
            if not isinstance(operation_id, str):
                raise ValueError('invalid operation identity')
            digest = hashlib.sha256(operation_id.encode('utf-8')).hexdigest()
            key = f'owner-op-{digest[:16]}-{phase}-{reason}'
            if phase == 'delivery':
                message = 'delivery outcome needs reconciliation; do not resend'
            else:
                message = (f'owner operation stalled; phase={phase}; reason={reason}; '
                           f'age_minutes={age}')
            alerts[key] = ('WARN', message)
            incidents[key] = {'operation_sha256': digest, 'phase': phase, 'reason_code': reason}
            context['sources'][key] = 'owner-operations'
    except (UnicodeError, ValueError, TypeError, RecursionError):
        return _unavailable(context)
    context['outcomes']['owner-operations'] = 'healthy'
    return alerts, incidents
