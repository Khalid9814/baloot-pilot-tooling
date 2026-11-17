"""Observe real deterministic preflight calls; never replace their decisions."""
from contextlib import ExitStack,redirect_stdout,redirect_stderr
import csv
import io
import os
from pathlib import Path
from unittest.mock import patch
from health_parts.merge_rollout_contract import encoded,digest
from health_parts.merge_probe_snapshot import publish,diagnostic
from health_parts.merge_probe_transport import guarded


def execute(workspace,source,binding,routes):
    import merge_probe,merge_producer
    import merge_record as writer
    import merge_enforcement as checker
    from plan_completion import Completion
    from plan_evidence import Provider
    workspace=Path(workspace);state=workspace/'state';tasks=workspace/'tasks';repo=workspace/'repo'
    events=[];inputs={};dry_class=writer.DryRun;complete=Completion.merge_ready;read=Provider.file
    # Source log paths are data routing, not permission to reopen host state.
    path=state/'heavy-gate-pass.tsv'
    if path.exists():
        rows=list(csv.reader(io.StringIO(path.read_text()),delimiter='\t',strict=True))
        for row in rows:
            if len(row)==6:row[5]=str(state/'gate-logs'/Path(row[5]).name)
        out=io.StringIO();csv.writer(out,delimiter='\t',lineterminator='\n').writerows(rows);path.write_text(out.getvalue())
    class ObservedDryRun(dry_class):
        def __call__(self,path,method='GET',value=None,headers=None):
            result=super().__call__(path,method,value,headers)
            events.append(dict(kind='dry-run',path=path,method=method,request_sha256=digest(encoded(value)),response_sha256=digest(encoded(result))));return result
    def full(engine,n):
        event=dict(kind='completion',pr=n);events.append(event)
        try:
            result=complete(engine,n);event['accepted']=result is True;return result
        finally:
            event['problems_sha256']=digest(encoded(dict(engine.problems)))
            for key,raw in engine.provider.inputs.items():inputs[key]=digest(raw if isinstance(raw,bytes) else encoded(raw))
    def file(provider,path,missing=None):
        original=Path(path).absolute();selected=original
        for name in ('state','tasks'):
            old=Path(routes[name])
            if original==old or old in original.parents:selected=workspace/name/original.relative_to(old);break
        if workspace not in selected.parents and selected!=workspace:
            trusted=Path(__file__).resolve().parents[2]
            if trusted not in selected.parents:raise ValueError('probe evidence outside captured roots')
        raw=read(provider,selected,missing=missing);inputs[str(original)]=digest(raw);return raw
    old_environment=checker.plan_environment
    def environment(args,plan,pn=None):
        import importlib.util
        args.receipt=str(tasks/'plan-enforcement-receipt.md')
        if pn is None:
            spec=importlib.util.spec_from_file_location('probe_plan_environment',source/'plan-next.py')
            pn=importlib.util.module_from_spec(spec);spec.loader.exec_module(pn)
        # Rebind actual source readers, never a verifier result or permission.
        # Keep the canonical installed path when it really names this attested
        # generation; private hosted landings use their actual qualified root.
        original_pilot=pn.PILOT;landed=Path(__file__).resolve().parents[2]
        pilot=original_pilot if original_pilot.exists() and os.path.samefile(original_pilot,landed) else landed
        pn.RECEIPT_FILES=[pilot/path.relative_to(original_pilot) if original_pilot in path.parents else path
                          for path in pn.RECEIPT_FILES]
        pn.PILOT=pilot;pn.TASKS=tasks
        pn.DEF=dict(pn.DEF,repo=repo,state=state,plan=tasks/'master-plan.json',
                    completions=tasks/'plan-completions.tsv',receipt=Path(args.receipt))
        executable=pn.executable_problems;real_environment=pn.real_env
        def check(plan,receipt,files=None,**kwargs):
            problems=executable(plan,receipt,files,context=args)
            events.append(dict(kind='installed-executable',accepted=not problems,
                               plan_sha256=plan.get('_source_sha256'),
                               problems_sha256=digest(encoded(problems))))
            return problems
        def real(ns):
            for name in ('authority_inputs','authority_file_defaults'):
                if hasattr(args,name):setattr(ns,name,getattr(args,name))
            return real_environment(ns)
        pn.executable_problems=check;pn.real_env=real
        result=old_environment(args,plan,pn)
        events.append(dict(kind='installed-environment',
                           has_completion=isinstance(result.completion,Completion)))
        return result
    env=dict(PILOT_EVIDENCE_TASKS=str(tasks),PILOT_PLAN=str(tasks/'master-plan.json'),
        LEDGER=str(tasks/'claude-ledger.md'),BALOOT_OWNER_LEDGER=str(tasks/'claude-ledger.md'),
        OWNER_CHAIN=str(tasks/'owner-answers.chain.tsv'),OWNER_CHAIN_CHECKPOINT=str(tasks/'owner-answers.chain.tsv.checkpoint.json'),
        OWNER_CHAIN_PLAN=str(tasks/'seed-plan.json'),OWNER_APPROVAL_STATE=str(state),BALOOT_STATE=str(state),
        HOME=str(workspace/'home'),TMPDIR=str(workspace/'tmp'),BALOOT2_SHADOW='1')
    result=dict(status='refused',events=events,inputs=inputs);os.chdir(repo)
    with (workspace/'stdout.txt').open('x') as stdout,(workspace/'stderr.txt').open('x') as stderr:
        try:
            with ExitStack() as stack:
                stack.enter_context(redirect_stdout(stdout));stack.enter_context(redirect_stderr(stderr))
                stack.enter_context(patch.dict(os.environ,env))
                for obj,name,value in ((writer,'DryRun',ObservedDryRun),(Completion,'merge_ready',full),
                    (Provider,'file',file),(checker,'TASKS',tasks),(checker,'plan_environment',environment)):
                    stack.enter_context(patch.object(obj,name,value))
                import tempfile
                from health_parts.merge_probe_io import confined
                stack.enter_context(patch.object(tempfile,'tempdir',str(workspace/'tmp')))
                stack.enter_context(guarded(workspace,source,repo,binding))
                stack.enter_context(confined(workspace,Path(__file__).resolve().parents[2]))
                dry=writer.DryRun(writer.api)
                with merge_probe.overlay(dry):
                    merge_producer.produce(state,binding['pr'],binding['head'],plan_path=tasks/'master-plan.json',repo=repo)
                    events.append(dict(kind='producer-returned'))
                    writer.write_record(state,binding['pr'],binding['head'],repo,tasks/'master-plan.json')
                    events.append(dict(kind='writer-returned'))
                    args=['merge','--repo',str(repo),'--state',str(state),'--pr',str(binding['pr']),
                          '--plan',str(tasks/'master-plan.json'),'--require-completion']
                    rc=checker.main(args);events.append(dict(kind='merge-entry',args=args,rc=rc))
                    if rc or not any(e['kind']=='completion' and e.get('accepted') is True for e in events):
                        raise ValueError('real full-completion preflight refused')
                result.update(status='completed',overlay_sha256=digest(encoded(dict(comments=dry.comments,prs=dry.prs))))
        except BaseException as error:
            result['failure']=diagnostic(error)
        finally:
            stdout.flush();stderr.flush();os.fsync(stdout.fileno());os.fsync(stderr.fileno())
            publish(workspace,'execution.json',encoded(result))
    return result['status']=='completed'
