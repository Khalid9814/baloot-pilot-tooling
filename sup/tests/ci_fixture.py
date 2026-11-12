"""Offline positive CI evidence matching the real producer/consumer contract."""
import json
from pathlib import Path

STAMP='2026-11-11T00:00:00Z'


def install(state,head,context='CI / quality',pr=7,steps=None,stamp=STAMP):
    root=Path(state);root.mkdir(parents=True,exist_ok=True)
    steps=steps or ['Run focused tests']
    ref=[f'https://github.com/Khalid9814/baloot-platform/pull/{pr}#issuecomment-8',8,stamp]
    contract=dict(version=1,pr=pr,head=head,review_reference=ref,input_sha256='c'*64,
                  execution=[dict(context=context,steps=steps)],applicability=[],task_required_contexts=[])
    (root/f'ci-contract-{pr}-{head}.json').write_text(json.dumps(contract))
    (root/f'ready-head-{pr}-{head}.json').write_text(json.dumps(dict(version=1,pr=pr,head=head,ready_at=stamp,event_id='fixture-ready-event')))
    (root/'review-publications').mkdir(exist_ok=True)
    path=root/'review-publications/8.json'
    publication=json.loads(path.read_text()) if path.exists() else {}
    publication.update(pr=pr,head=head,reference=ref,deployment=dict(input_sha256='c'*64),
                       record=dict(ci_execution=contract['execution'],ci_applicability=[],task_required_contexts=[]))
    path.write_text(json.dumps(publication))
    meta=dict(provider='github-actions',head=head,workflow_id=1,run_id=1,job_id=101,attempt=1,observed_attempt=1,
              started_at=stamp,steps=[dict(name=s,status='completed',conclusion='success',started_at=stamp) for s in steps],failures=[],workflow_history=[])
    return context+'\tcompleted\tsuccess\turl\t'+json.dumps(meta)+'\n'
