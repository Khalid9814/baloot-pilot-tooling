"""v53 completion function shared by chooser, merge slot and audit replay.

Legacy v5 fixtures stay in plan-next; a v53 plan never takes that permissive path.
All input access is through the provider so audit snapshots can replay it exactly.
"""
import json
import re
from pathlib import Path
from plan_records import artifact, independent, sha, utc
from plan_owner import other_branch
from plan_pr import identifies, complete, ready


STAGING = {
    'OWN-LR062-STAGING-RUN': 'LR062-STAGING-RUN',
    'OWN-LR087-FCM-LIVE-CHECK-STAGING-AUTH': 'LR087-FCM-LIVE-CHECK',
    'OWN-LR164-EMAIL-STAGING-AUTH': 'LR164-EMAIL-STAGING-CHECK',
    'OWN-LR184-CAPACITY-QUAL-STAGING-AUTH': 'LR184-CAPACITY-QUAL',
}


def staging_choice(sid, answer):
    # These are branch choices, never interchangeable grants of agent access.
    return re.fullmatch(r'(authorize|أفوّض|افوض|أوافق|اوافق|اعتمد|اسمح|owner runs)\s+' +
                        re.escape(STAGING[sid]) + r'\s+(?:at\s+)?([0-9a-f]{40})', answer, re.I)


def identity_ext(sid,slices):
    """Pre-plan slices and external tasks use the external PR identity rules."""
    return sid not in slices or slices[sid].get('packet_state')=='PRE_PLAN_OPEN'


class Completion:
    def __init__(self,plan,records,provider):
        self.plan=plan;self.records=records;self.provider=provider
        self.slices={s['slice_id']:s for s in plan['slices']}
        self.merged=provider.merged
        self.scope_receipts={}
        self.problems={r.get('sid','?'):r['invalid'] for r in records if r.get('invalid')};self.visiting=set();self.cache={}

    def deciding(self,sid,kind=None):
        rows=[r for r in self.records if r.get('sid',r.get('slice_id'))==sid]
        if any(r.get('invalid') for r in rows):raise ValueError('malformed attempt for '+sid)
        if kind:rows=[r for r in rows if r['kind']==kind]
        return max(rows,key=lambda r:int(r['attempt'])) if rows else None

    def answer(self,sid):
        try:
            r=self.deciding(sid)
            if not r or r['outcome'] not in ('PASS','DEFERRED','DISPOSITIONED'):return None
            return self.provider.owner.answer(sid,r)
        except (ValueError,KeyError,TypeError,OSError) as e:
            self.problems[sid]=str(e);return None

    def point_answer(self,sid,point):
        a=self.answer(sid)
        if not a:return None
        # The point must have its own answer, not an unrelated yes elsewhere.
        pairs=re.findall(r'\('+str(point)+r'\)\s*[:=-]\s*(yes|no|نعم|لا)(?=\s|/|$)',a['answer'])
        if len(pairs)!=1:return None
        return dict(**{'class':'a'},answer='yes' if pairs[0] in ('yes','نعم') else 'no')

    def branch_answers(self,s):
        names=[s.get('conditional_on'),*(s.get('conditional_on_also') or [])]
        return {name:self.answer(name) for name in names if name and name in self.slices and self.done(name)}

    def not_needed(self,s):
        if not s.get('conditional_on'):return False
        answers=self.branch_answers(s)
        return other_branch(s['slice_id'],answers)

    def deferred_owners(self):
        out=set()
        for sid,s in self.slices.items():
            if s['kind']!='OWNER' or not s.get('optional'):continue
            try:r=self.deciding(sid)
            except ValueError as e:self.problems[sid]=str(e);continue
            if r and r['outcome']=='DEFERRED':
                a=self.answer(sid)
                if a and a['answer'] in ('DEFER','defer','أجل','أجله','تأجيل','نعم أجل') or (a and a['answer'] in ('DEFER '+sid,'defer '+sid)):out.add(sid)
        return out

    def deferred(self):
        # Only the adopted plan's named set may move after an optional deferral.
        # Boundary edges remain live until a separately approved replan cuts them.
        owners = self.deferred_owners(); result = set(owners)
        sets = self.plan.get('deferral_sets', {})
        for owner in owners:
            declared = sets.get(owner, {}).get('deferred', [owner, owner + '-EXECUTED'])
            result.update(sid for sid in declared if sid in self.slices)
        return result

    def deferral_effects(self):
        return {sid:v for sid,v in self.plan.get('execution_policy',{}).get('deferral_effects',{}).items() if sid in self.deferred_owners()}

    def dependencies(self,s):
        from owner_requests import conditional_dependencies
        return conditional_dependencies(s,self.point_answer)

    def check(self,s,row):
        kind=s.get('evidence_type','').upper();sid=s['slice_id']
        if not all(self.dependency(d,sid) for d in self.dependencies(s)):return False
        if kind=='DERIVED':
            inputs=s.get('derived_from') or self.dependencies(s)
            if not inputs or not all(self.dependency(d,sid) for d in inputs):return False
        else:
            a=artifact(row,self.provider.read)
            if a.get('slice_id')!=sid or a.get('outcome')!='PASS':return False
            if kind=='COMMAND':
                if (not isinstance(a.get('command'),str) or not s.get('check_command') or a['command']!=s['check_command'] or
                    not isinstance(a.get('run_id'),str) or not a['run_id'] or type(a.get('exit_code')) is not int or
                    a['exit_code']!=0 or not isinstance(a.get('output'),str) or not a['output'] or
                    not isinstance(a.get('output_sha256'),str) or a['output_sha256']!=sha(a['output'].encode())):
                    raise ValueError('invalid COMMAND evidence fields or output digest')
            elif kind=='REVIEWED_RECORD':
                review=json.loads(self.provider.read(a['review_url']))
                if not independent(review,a.get('author'),sid,row['evidence_sha256']):return False
                if review.get('acceptance')!=s.get('acceptance'):return False
            else:return False
        owner_sid=sid.removesuffix('-EXECUTED')
        if sid.endswith('-EXECUTED') and owner_sid in STAGING:
            owner_row=self.deciding(owner_sid)
            choice=staging_choice(owner_sid,self.provider.owner.answer(owner_sid,owner_row)['answer'])
            if not choice:return False
            if choice[1].lower()=='owner runs':
                # The DERIVED row must carry the cited owner-run artifact in
                # branch (b), with a non-author review accepting this action.
                a=artifact(row,self.provider.read)
                if (a.get('slice_id')!=sid or a.get('outcome')!='PASS' or
                    a.get('action')!=STAGING[owner_sid] or a.get('target_sha')!=choice[2] or
                    a.get('owner_evidence_url')!=owner_row['evidence_url'] or
                    a.get('owner_evidence_sha256')!=owner_row['evidence_sha256'] or
                    not isinstance(a.get('record'),str) or not a['record'].strip()):return False
                utc(a['run_utc'])
                review=json.loads(self.provider.read(a['review_url']))
                if (not independent(review,a.get('author'),sid,row['evidence_sha256']) or
                    review.get('acceptance')!=s.get('acceptance')):return False
        if s.get('closure'):
            # Census closure is always all generated children, never a verdict line.
            children=[x for x in self.slices.values() if x.get('generated_by')==sid or x.get('mini_replan')==sid]
            if not children or not all(self.done(x['slice_id']) for x in children):return False
        if s.get('split_children') and not all(self.done(x) for x in s['split_children']):return False
        if sid.startswith('OWN-MERGE-') and sid.endswith('-EXECUTED'):
            target=sid[len('OWN-MERGE-'):-len('-EXECUTED')]
            return self.done(target)
        return True

    def done(self,sid):
        if sid not in self.slices:return self.ext_done(sid)
        if sid in self.cache:return self.cache[sid]
        if sid in self.visiting:return False
        self.visiting.add(sid)
        try:
            s=self.slices.get(sid)
            if s is None:return False
            row=self.deciding(sid)
            if self.not_needed(s):result=True
            elif row and row['outcome']=='NOT_NEEDED':result=False
            elif s.get('split_children'):result=all(self.done(child) for child in s['split_children'])
            elif s['kind']=='PR':
                ext=identity_ext(sid,self.slices)
                hits=[p for p in self.merged if identifies(p,sid,ext,p.get('task_marker')) and not self.provider.reverted(p['number'])]
                if len(hits)>1:raise ValueError('ambiguous merged PRs for '+sid)
                result=len(hits)==1 and self.identity_for(hits[0]['number'])==sid and complete(self.provider.pr(hits[0]['number']),s,self,ext=ext)
            elif not row or row['outcome'] not in ('PASS','DISPOSITIONED','DEFERRED'):result=False
            elif s['kind']=='OWNER':
                if row['kind']!='OWNER':return False
                if row['outcome']=='DEFERRED':result=sid in self.deferred_owners()
                elif sid.startswith('OWN-MERGE-'):
                    # Historical owner execution already proves its exact PR,
                    # head, main ancestry and approval. The PR is no longer open
                    # for a live READY_FOR_OWNER_MERGE query after that squash.
                    result=(all(self.dependency(d,sid) for d in self.dependencies(s)
                                if s.get('dependency_kinds',{}).get(d)!='READY_FOR_OWNER_MERGE') and
                            self.provider.owner_merge_gate(sid,row))
                elif not all(self.dependency(d,sid) for d in self.dependencies(s)):result=False
                elif sid.startswith('OWN-GH-'):result=self.provider.owner_gate(sid,row)
                else:
                    a=self.provider.owner.answer(sid,row)
                    from plan_owner import AFFIRM
                    choices = self.provider.allowed_answers(sid)
                    if sid in STAGING:
                        # Branch (a) permits credential-free work; branch (b)
                        # admits only recording the owner's independently reviewed run.
                        result=bool(staging_choice(sid, a['answer']))
                    elif sid in ('OWN-BETA-ENV','OWN-SANDBOX-POLICY') or s.get('owner_gate_stage')=='decision':
                        result=a['answer'].lower() in choices if choices else a['answer'] in AFFIRM
                    else:
                        result=a['answer'] in AFFIRM or a['answer'].lower() in choices
            else:result=row['kind']=='CHECK' and row['outcome']=='PASS' and self.check(s,row)
            self.cache[sid]=bool(result);return bool(result)
        except Exception as e:
            # An unexpected evidence shape is unresolved for this slice. Keep
            # scanning independent slices and retain the diagnostic for action.
            self.problems[sid]=type(e).__name__+': '+str(e);self.cache[sid]=False;return False
        finally:self.visiting.discard(sid)

    def dependency(self,dep,consumer=None):
        if self.slices.get(consumer,{}).get('dependency_kinds',{}).get(dep)=='READY_FOR_OWNER_MERGE':
            return self.ready_for_owner(dep)
        if dep.startswith('merged:#'):
            pr=self.provider.pr(int(dep[8:]))
            if self.provider.reverted(pr['number']):return False
            if not pr.get('merged_at') or not self.provider.on_main(pr['merge_commit_sha']):return False
            if self.provider.before_base(pr['merge_commit_sha']):return True
            code=self.identity_for(pr['number'])
            return self.ext_done(code,pr=pr)
        if dep.startswith('EXT:'):
            code=dep[4:];ext=identity_ext(code,self.slices)
            hits=[p for p in self.merged if identifies(p,code,ext,p.get('task_marker'))]
            # Historical queue prerequisites predate admitted packets/records.
            # Only a unique, non-reverted identity on main before the plan base
            # gets the same ancestry rule as merged:#N. Never recurse through
            # those historical packets or manufacture a completion identity.
            if len(hits)==1 and not self.provider.reverted(hits[0]['number']):
                pr=self.provider.pr(hits[0]['number'])
                if (identifies(pr,code,ext,pr.get('task_marker')) and pr.get('merged_at') and
                    self.provider.on_main(pr['merge_commit_sha']) and self.provider.before_base(pr['merge_commit_sha'])):return True
            return self.ext_done(code)
        if dep in self.deferred():return consumer in self.deferred()
        return self.done(dep)

    def queue_tasks(self):
        # Test providers without a filesystem have no overlay. Live and replay
        # providers both use the same byte-inventoried verification operation.
        return getattr(self.provider,'queue_tasks',lambda:{})()

    def task_for(self,code):
        registered=self.queue_tasks()
        if code in self.slices:return self.slices[code]
        if code not in self.plan.get('ext_sources',{}) and code not in registered:
            raise ValueError('missing task identity for '+code)
        if code in registered:return registered[code]
        return dict(slice_id=code,objective=code,expected_files=self.provider.packet_paths(code))

    def ext_done(self,code,pr=None):
        key=('EXT',code)
        if key in self.visiting:return False
        self.visiting.add(key)
        try:
            s=self.task_for(code)
            ext=identity_ext(code,self.slices)
            hits=[p for p in ([pr] if pr else self.merged) if identifies(p,code,ext,p.get('task_marker')) and not self.provider.reverted(p['number'])]
            if len(hits)!=1 or self.identity_for(hits[0]['number'])!=code:return False
            return complete(self.provider.pr(hits[0]['number']),s,self,ext=ext)
        except (ValueError,KeyError,TypeError,OSError) as e:
            self.problems[code]=str(e);return False
        finally:self.visiting.discard(key)

    def identity_for(self,n):
        pr=self.provider.pr(n)
        return resolve_identity(pr,self.plan,self.queue_tasks())

    def ready_for_owner(self,sid):
        # Hydrate full PRs for the same title/body/branch/marker identity contract.
        try:
            hits=[self.provider.pr(p['number']) for p in self.provider.open_prs]
            hits=[p for p in hits if identifies(p,sid,identity_ext(sid,self.slices),p.get('task_marker'))]
            return (len(hits)==1 and resolve_identity(hits[0],self.plan,self.queue_tasks())==sid and
                    ready(hits[0],self.provider))
        except (ValueError,KeyError,TypeError,OSError):return False

    def local_exception(self,code,pr):
        r=self.deciding(code)
        if not r or r['kind']!='LOCAL-GATE-EXCEPTION' or r['outcome']!='PASS':return False
        a=self.provider.owner.approved('#'+str(pr['number']),r)
        return 'LOCAL-GATE-EXCEPTION' in a['block']

    def local_disposition(self,code,pr):
        r=self.deciding(code)
        if not r or r['kind']!='LOCAL-GATE-DISPOSITION' or r['outcome']!='PASS':return False
        a=self.provider.owner.approved('#'+str(pr['number']),r)
        return ('#'+str(pr['number'])) in a['question'] and pr['merge_commit_sha'] in a['question'] and self.provider.postmerge_attempted(pr['number'])

    def merge_checks(self,s,pr):
        def refuse(detail):
            self.problems[s['slice_id']]='merge_checks: '+detail
            return False
        if self.provider.reverted(pr['number']):return refuse('PR has been reverted')
        for dep in self.dependencies(s):
            if not self.dependency(dep,s['slice_id']):return refuse('dependency incomplete: '+dep)
        problem=self.admission_problem(s)
        if problem:return refuse('admission: '+problem)
        if not self.generated(s):return refuse('generated slice admission incomplete')
        name=s.get('merge_gate_check') or self.plan.get('ext_merge_gate_checks',{}).get(s['slice_id'])
        if name:
            row=self.deciding(name)
            if not row or not self.done(name):return refuse('merge gate check incomplete: '+name)
            a=artifact(row,self.provider.read)
            if a.get('head')!=pr['head']['sha']:
                self.problems[name]='scope check failed/stale: route exact diff to owner'
                return refuse('merge gate check stale: '+name)
        item=s.get('owner_gate_item')
        if s.get('owner_gate') and not item and s.get('owner_gate_stage') not in ('decided','conditional'):return refuse('owner_gate has no owner_gate_item')
        if s.get('owner_gate_stage')=='merge' and (not item or not self.done(item)):return refuse('owner merge gate incomplete: '+str(item))
        if s.get('owner_gate_stage')=='merge' and item.startswith('OWN-GH-'):
            if not self.provider.owner_gate(item,self.deciding(item),pr['number']):return refuse('exact GitHub owner gate refused: '+item)
        return True

    def merge_ready(self,n):
        key='PR #'+str(n)
        try:
            sid=self.identity_for(n);key=sid;s=self.task_for(sid)
            result=complete(self.provider.pr(n),s,self,ext=identity_ext(sid,self.slices),require_merged=False)
            if not result:self.problems.setdefault(key,'merge_ready: completion refused without a condition')
            return result
        except Exception as exc:
            # Detection only: preserve the original exception and caller policy.
            self.problems[key]='merge_ready: '+type(exc).__name__+': '+str(exc)
            raise

    def admission_problem(self,s):
        try:return self._admission_problem(s)
        except (ValueError,KeyError,TypeError,OSError) as e:return 'evidence unresolved: '+str(e)

    def _admission_problem(self,s):
        if s['slice_id'] in self.deferred():return 'DEFERRED_BY_OWNER'
        if self.not_needed(s):return 'NOT_NEEDED: owner selected the other branch'
        if s.get('owner_gate') or s.get('owner_gate_item'):
            stage=s.get('owner_gate_stage','admission');item=s.get('owner_gate_item')
            if stage not in ('decided','conditional') and not item:return 'owner_gate has no owner_gate_item'
            if stage=='admission' and not self.done(item):return 'owner_gate_item is not done'
        if s['slice_id']=='LR106-GO-PACKET':
            try:self.provider.audit_binding(self.provider.git('rev-parse','origin/main').stdout.strip())
            except (ValueError,OSError,KeyError,TypeError) as e:return 'new re-audit required: '+str(e)
        if re.fullmatch(r'LR130-(?:AUDIT|REAUDIT)(?:-[2-3])?',s['slice_id']):
            missing=[x for x in self.audit_scope(s['slice_id']) if not self.done(x)]
            if missing:return 'audit scope not complete: '+', '.join(missing)
        return None

    def audit_scope(self,sid):
        boundary=self.slices[sid]['order'];deferred=self.deferred()
        return [x for x,s in self.slices.items() if s['order']<boundary and x not in deferred and
                not s.get('recurring') and s.get('kind')!='RECURRING' and
                not re.match(r'^LR130-(?:AUDIT|REMEDIATE|REAUDIT)(?:-|$)',x)]

    def generated(self,s):
        try:return self._generated(s)
        except (ValueError,KeyError,TypeError,OSError) as e:
            self.problems[s['slice_id']]=str(e);return False

    def _generated(self,s):
        gen=s.get('mini_replan') or s.get('generated_by')
        if not gen:return True
        row=self.deciding(gen,'MINI-REPLAN-APPROVED')
        if not row:return self.provider.pure_split(s)
        a=artifact(row,self.provider.read);bundle=a.get('slices',[])
        digest=sha(json.dumps(bundle,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode())
        if s not in bundle or a.get('digest')!=digest:return False
        owner=self.provider.owner.approved(gen,a['owner'])
        if digest not in owner['question']:return False
        reviews=[artifact(r,self.provider.read) for r in a.get('reviews',[])]
        return {r.get('reviewer',{}).get('agent') for r in reviews}=={'Claude','Codex'} and all(independent(r,a.get('author'),gen,digest) for r in reviews)

    def freeze_exception(self,pr_or_sid):
        try:
            if isinstance(pr_or_sid,int):pr=self.provider.pr(pr_or_sid)
            else:
                hits=[p for p in self.provider.open_prs if identifies(p,pr_or_sid,identity_ext(pr_or_sid,self.slices),p.get('task_marker'))]
                if len(hits)!=1:return False
                pr=self.provider.pr(hits[0]['number'])
            from plan_pr import merge_record
            item=merge_record(pr,self.provider).get('freeze_exception_item')
            if item not in self.slices or self.slices[item]['kind']!='OWNER' or not self.done(item):return False
            a=self.answer(item)
            return bool(a and '#'+str(pr['number']) in a['question'] and pr['head']['sha'] in a['question'])
        except (ValueError,KeyError,TypeError,OSError):return False

    def ruleset_execution(self):
        sid='OWN-RULESET-PRE-EXECUTED'
        if not self.done(sid):return None
        a=artifact(self.deciding(sid),self.provider.read)
        if not self.provider.ruleset_proof(a):return None
        from plan_records import utc
        return dict(pr=a['pr'],head=a['head'],recorded_at=utc(self.deciding(sid)['utc_date']))


def resolve_identity(pr,plan,registered):
    slices={s['slice_id']:s for s in plan['slices']}
    adopted=set(slices)|set(plan.get('ext_sources',{}))
    hits=[sid for sid in [*adopted,*registered] if identifies(pr,sid,identity_ext(sid,slices),pr.get('task_marker'))]
    if len(hits)!=1:raise ValueError('missing/ambiguous task identity for #'+str(pr['number']))
    return hits[0]


def identity_ids(plan,provider):
    return ({s['slice_id'] for s in plan['slices']}|set(plan.get('ext_sources',{}))|
            set(getattr(provider,'queue_tasks',lambda:{})()))


def live_completion(plan,state,repo):
    from plan_evidence import Provider
    from plan_records import read_records
    obj=json.loads(Path(plan).read_text()) if isinstance(plan,(str,Path)) else plan
    p=Provider(obj,state,repo)
    path=Path('/home/khalid/work/codex-tasks/plan-completions.tsv')
    text=path.read_text() if path.exists() else ''
    return Completion(obj,read_records(text,identity_ids(obj,p)),p)
