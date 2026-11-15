"""Stable action identity, with volatile diagnostics retained separately."""
import hashlib
import json
import re


def stable(value):
    if isinstance(value,str):
        return re.sub(r'/[^\s\'\"]*agreement-replay-[^/\s\'\"]+', '<agreement-replay>', value)
    if isinstance(value,dict):return {k:stable(v) for k,v in value.items()}
    if isinstance(value,list):return [stable(v) for v in value]
    return value


def semantic_identity(plan, report):
    blockers=[{k:r.get(k) for k in ('slice_id','reason_code','request','severity','details')}
              for r in report.get('ready_blockers',[])]
    requests=[dict(slice_id=r['slice_id'],request=r['request'],reason_code=r.get('reason_code'),source_artifact=r.get('source_artifact'),why=stable(r.get('why')))
              for r in report.get('packet_requests',[])]
    others={key:stable(report.get(key,[]))
            for key in ('checks_ready','waiting_for_owner')}
    value=dict(plan=plan.get('_source_sha256'),result=report.get('result'),
               ready_blockers=blockers,packet_requests=requests,**others,
               completion_problems=stable(report.get('completion_problems',{})),
               lock_violations=stable(report.get('lock_violations')),
               lock_recovery=stable([r for r in report.get('lock_recovery',[])
                   if r.startswith(('blocked lock:','lock maintenance unavailable:'))]),
               ambiguous_completions=sorted(report.get('ambiguous_completions',[])),
               reason_code=report.get('reason_code',report.get('stage')),
               reason=stable(report.get('reason')),reasons=stable(report.get('reasons')))
    return hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()


def diagnostic_lines(report):
    ready=[f"{r['slice_id']}: {r['reason_code']}: "+'; '.join(r['details'])
           for r in report.get('ready_blockers',[])[:3]]
    requests=[f"{r['slice_id']}: {r['request']}: "+(r['reason_code']+' '+r.get('source_artifact','') if r.get('reason_code') else r['why'])
              for r in report.get('packet_requests',[])[:3]]
    return ready+requests


def severity(report):
    hard=(report.get('result') in ('ERROR','NOT_EXECUTABLE') or report.get('completion_problems')
          or report.get('lock_violations') or report.get('ambiguous_completions')
          or any(r.startswith('lock maintenance unavailable:') for r in report.get('lock_recovery',[]))
          or any(r.get('severity')=='CRIT' for r in report.get('ready_blockers',[])) or any(r.get('reason_code') in ('AGREEMENT_INVALID','AGREEMENT_UNAVAILABLE')
                                                 for r in report.get('packet_requests',[])))
    return 'CRIT' if hard else 'WARN'
