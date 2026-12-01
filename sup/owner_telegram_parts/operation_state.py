"""Pure operation lifecycle metadata derivation."""
from datetime import datetime

MANAGED = {'sending', 'sent', 'uncertain', 'recording', 'worker-recording', 'answered'}
PHASES = {'delivery', 'recording', 'completion', 'notification', 'complete'}


def derive_operation(row, prior, timestamp, now_epoch, flags):
    """Return lifecycle fields; ``None`` denotes an unrecognized status."""
    status = row.get('status')
    if status not in MANAGED:
        return None
    if prior is not None and prior.get('phase') is not None and prior.get('phase') not in PHASES:
        raise ValueError('operation state unavailable')
    pending, notification, result_notification, text_ack, recovery = flags
    if notification or result_notification or text_ack:
        phase, reason = 'notification', 'notification-pending'
    elif status in ('sending', 'sent', 'uncertain'):
        phase = 'delivery'
        reason = 'delivery-uncertain' if status == 'uncertain' else 'delivery-pending'
    elif status in ('recording', 'worker-recording'):
        phase, reason = 'recording', 'operation-recovery'
    elif (pending or recovery or row.get('release_retry_after', 0) > now_epoch or
          row.get('release_reconcile_after', 0) > now_epoch):
        phase, reason = 'completion', 'operation-recovery'
    else:
        phase, reason = 'complete', 'operation-complete'
    previous_phase = prior.get('phase') if prior else None
    if previous_phase == 'complete' and phase != 'complete' and reason == 'operation-recovery':
        reason = 'operation-rearmed'
    changed = (prior is None or prior.get('status') != status or
               (previous_phase is not None and previous_phase != phase))
    fields = {'operation_id': row.get('id'), 'phase': phase, 'reason_code': reason}
    if changed:
        fields['last_transition_at'] = timestamp
    elif prior and 'last_transition_at' in prior:
        fields['last_transition_at'] = prior['last_transition_at']
    return fields


def effective_phase(row, now_epoch, flags):
    """Return effective phase and trusted transition age timestamp."""
    try:
        fields = derive_operation(row, row, '', now_epoch, flags)
    except (TypeError, ValueError):
        return None, None
    if fields is None or row.get('phase') != fields['phase']:
        return (fields['phase'] if fields else None), None
    stamp = row.get('last_transition_at')
    try:
        parsed = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
    except (AttributeError, TypeError, ValueError):
        return fields['phase'], None
    if parsed.tzinfo is None:
        return fields['phase'], None
    if parsed.isoformat(timespec='seconds').replace('+00:00', 'Z') != stamp:
        return fields['phase'], None
    return fields['phase'], stamp
