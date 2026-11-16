"""Stable action identity, with volatile diagnostics retained separately."""
import hashlib
import json
import re

MAX_DIAGNOSTIC_LINES=40


def stable(value):
    if isinstance(value,str):
        return re.sub(r'/[^\s\'\"]*agreement-replay-[^/\s\'\"]+', '<agreement-replay>', value)
    if isinstance(value,dict):return {k:stable(v) for k,v in value.items()}
    if isinstance(value,list):return [stable(v) for v in value]
    return value


def skip_action(item):
    """Classify the chooser's legacy skip diagnostics, excluding routine progress."""
    reason=item.get('reason','')
    if not any(word in reason for word in
               ('lock acquisition refused','evidence unresolved','malformed','lock held:')):
        return None
    expected=('evidence unresolved' not in reason and 'malformed' not in reason and
              ('lock held:' in reason or 'open PR holds a requested lock' in reason))
    return dict(slice_id=item.get('slice_id'),reason=stable(reason),severity='WARN' if expected else 'CRIT')


def diagnostic_skips(report):
    rows=[]
    for item in report.get('actionable_skips',[])+report.get('skipped',[]):
        row=skip_action(item)
        if row and row not in rows:rows.append(row)
    return rows


def actionable(report):
    return (report.get('result') in ('ERROR','NOT_EXECUTABLE') or any(report.get(key) for key in
            ('ready_blockers','packet_requests','checks_ready','waiting_for_owner','completion_problems',
             'lock_violations','lock_wait_total','lock_waits','ambiguous_completions')) or
            bool(diagnostic_skips(report)) or any(r.startswith(('blocked lock:','lock maintenance unavailable:'))
                                                 for r in report.get('lock_recovery',[])))


def semantic_identity(plan, report, input_identity=None):
    blockers=[{k:r.get(k) for k in ('slice_id','reason_code','request','severity','details')}
              for r in report.get('ready_blockers',[])]
    requests=[dict(slice_id=r['slice_id'],request=r['request'],reason_code=r.get('reason_code'),source_artifact=r.get('source_artifact'),why=stable(r.get('why')))
              for r in report.get('packet_requests',[])]
    others={key:stable(report.get(key,[]))
            for key in ('checks_ready','waiting_for_owner')}
    value=dict(plan=plan.get('_source_sha256'),input_identity=input_identity,result=report.get('result'),
               ready_blockers=stable(blockers),packet_requests=requests,**others,
               actionable_skips=diagnostic_skips(report),
               lock_waits=stable(report.get('lock_waits',[])),lock_wait_total=report.get('lock_wait_total',0),
               completion_problems=stable(report.get('completion_problems',{})),
               lock_violations=stable(report.get('lock_violations')),
               lock_recovery=stable([r for r in report.get('lock_recovery',[])
                   if r.startswith(('blocked lock:','lock maintenance unavailable:'))]),
               ambiguous_completions=sorted(report.get('ambiguous_completions',[])),
               reason_code=report.get('reason_code',report.get('stage')),
               reason=stable(report.get('reason')),reasons=stable(report.get('reasons')))
    return hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()


def diagnostic_lines(report):
    lines=[]
    def add(message, hard=False, category=0):
        # Normalize before bounding, so scratch path length cannot change text.
        lines.append((not hard,category,len(lines),stable(message)[:300]))
    for r in report.get('ready_blockers',[]):
        add(f"{r['slice_id']}: {r['reason_code']}: "+'; '.join(r['details']),r.get('severity')=='CRIT',0)
    for r in diagnostic_skips(report):
        add(f"{r['slice_id']}: {r['reason']}",r['severity']=='CRIT',1)
    for r in report.get('packet_requests',[]):
        reason=(r['reason_code']+' '+r.get('source_artifact','') if r.get('reason_code') else r['why'])
        add(f"{r['slice_id']}: {r['request']}: "+reason,
            r.get('reason_code') in ('AGREEMENT_INVALID','AGREEMENT_UNAVAILABLE'),2)
    for reason in report.get('lock_recovery',[]):
        if reason.startswith(('blocked lock:','lock maintenance unavailable:')):
            add(reason,reason.startswith('lock maintenance unavailable:'),3)
    if report.get('ambiguous_completions'):
        add('ambiguous completions: '+', '.join(sorted(report['ambiguous_completions'])),True,4)
    for key in ('checks_ready','waiting_for_owner','completion_problems','lock_violations',
                'lock_waits','lock_wait_total','reason','reasons'):
        if report.get(key):
            hard=key in ('completion_problems','lock_violations') or (
                key in ('reason','reasons') and report.get('result') in ('ERROR','NOT_EXECUTABLE'))
            add(key+': '+json.dumps(stable(report[key]),ensure_ascii=False,sort_keys=True),hard,5)
    ordered=[row[3] for row in sorted(lines)]
    if len(ordered)>MAX_DIAGNOSTIC_LINES:
        omitted=len(ordered)-MAX_DIAGNOSTIC_LINES+1
        ordered=ordered[:MAX_DIAGNOSTIC_LINES-1]+[f'{omitted} additional diagnostic lines omitted; inspect the retained result artifact']
    return ordered


def severity(report):
    hard=(report.get('result') in ('ERROR','NOT_EXECUTABLE') or report.get('completion_problems')
          or report.get('lock_violations') or report.get('ambiguous_completions')
          or any(r.startswith('lock maintenance unavailable:') for r in report.get('lock_recovery',[]))
          or any(r['severity']=='CRIT' for r in diagnostic_skips(report))
          or any(r.get('severity')=='CRIT' for r in report.get('ready_blockers',[])) or any(r.get('reason_code') in ('AGREEMENT_INVALID','AGREEMENT_UNAVAILABLE')
                                                 for r in report.get('packet_requests',[])))
    return 'CRIT' if hard else 'WARN'
