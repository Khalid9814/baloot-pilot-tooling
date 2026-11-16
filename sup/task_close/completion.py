"""Observe strict Completion; never write PASS, Owner answers or plan records."""
import os
from pathlib import Path
from . import records


def observe(state,code,repo,plan=None,completions=None):
    from plan_evidence import TASKS
    source=Path(plan or os.environ.get('PILOT_PLAN',str(TASKS/'master-plan.json')))
    path=Path(completions or Path(os.environ.get('PILOT_EVIDENCE_TASKS',str(TASKS)))/'plan-completions.tsv')
    try:
        from plan_completion import live_completion
        engine=live_completion(source,state,repo,completions=path,context={})
        # A fresh Provider uses the actual supplied source tree's agreements,
        # rather than a historical fixed installation in private fixtures.
        engine.provider.agreements=source.parent/'packet-agreements'
        done=engine.done(code)
        return dict(done=done,reasons=dict(engine.problems),inputs={str(source):engine.plan.get('_source_sha256'),
                    str(path):records.digest(path.read_text() if path.exists() else '')})
    except Exception as error:
        return dict(done=False,reasons={code:type(error).__name__+': '+str(error)},inputs={str(source):None})
