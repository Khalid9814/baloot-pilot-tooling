"""Hash-verified heavy gate records and Git's update-branch merge proof."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import csv
import io
import json
from pathlib import Path
import re
import sys
from plan_records import sha,utc,HEX40,HEX64


def gate_rows(text,read,problems=None):
    rows=[]
    for row in csv.reader(io.StringIO(text),delimiter='\t',strict=True):
        if not row or row[0].startswith('#'):continue
        if len(row)!=6:raise ValueError('heavy gate record needs six columns')
        stamp,head,branch,digest,mode,path=row
        utc(stamp)
        if not HEX40.fullmatch(head) or not HEX64.fullmatch(digest) or mode not in ('heavy','light','post-merge-main'):
            raise ValueError('invalid heavy gate record')
        raw=read(path)
        if sha(raw)!=digest:raise ValueError('archived gate log missing or changed')
        from gate_manifest import validate
        try:
            validate(json.loads(read(str(Path(path).with_suffix('.manifest.json')))),head=head,mode=mode,log=raw)
        except (OSError,ValueError,UnicodeError,TypeError,KeyError) as error:
            # Historical records are not proof under the executing-manifest
            # contract. Refuse this evidence, without disabling unrelated gates.
            problem=f'unproven gate manifest for {head} at {path}: {error}'
            if callable(problems):problems(problem)
            elif problems is not None:problems.append(problem)
            else:print('WARN '+problem,file=sys.stderr)
            continue
        rows.append(dict(head=head,branch=branch,sha256=digest,mode=mode,path=path))
    return rows


def merge_only(git,base,head):
    if not HEX40.fullmatch(base or '') or not HEX40.fullmatch(head or ''):return False
    if git('merge-base','--is-ancestor',base,head).returncode:return False
    current=head;seen=set()
    while current!=base:
        if current in seen:return False
        seen.add(current)
        r=git('rev-list','--parents','-n','1',current)
        if r.returncode:return False
        parents=r.stdout.split()[1:]
        if len(parents)!=2:return False
        # Parent 2 must be main, not an arbitrary clean feature merge.
        if git('merge-base','--is-ancestor',parents[1],'origin/main').returncode:return False
        proof=git('merge-tree','--write-tree',*parents)
        tree=git('rev-parse',current+'^{tree}')
        if proof.returncode or tree.returncode or proof.stdout.splitlines()[0]!=tree.stdout.strip():return False
        current=parents[0]
    return True


# Exact chained owner standing merge-slot decision (2026-11-09T15:57:53Z).
CI_BASIS_SHA='7b5132ea491c800d6d4e72c6fc8126a0c3f739e5774ae323dcadc0720902cedd'


def light_basis(owner,pr,excluded):
    from light_gate_policy import authorized
    return authorized(owner,pr.get('user',{}).get('login',''),'',pr['title'],excluded)


def gate_pass(pr,rows,git,owner=None,excluded=(),disposition=False,exception=False):
    head=pr['head']['sha'];branch=pr['head']['ref']
    if any(r['mode']=='heavy' and r['branch']==branch and merge_only(git,r['head'],head) for r in rows):return True
    from light_gate_policy import excluded_task
    if exception and not excluded_task(excluded,'',pr['title']):return True
    if owner is not None:
        # Merge-slot CI authority does not waive completion/fix-round evidence.
        if light_basis(owner,pr,excluded):return True
    return bool(pr.get('merged_at') and (disposition or any(r['mode']=='post-merge-main' and r['branch']=='main' and r['head']==pr['merge_commit_sha'] for r in rows)))
