"""Hash-verified heavy gate records and Git's update-branch merge proof."""
import csv
import io
from pathlib import Path
import re
from plan_records import sha,utc,HEX40,HEX64


def gate_rows(text,read):
    rows=[]
    for row in csv.reader(io.StringIO(text),delimiter='\t',strict=True):
        if not row or row[0].startswith('#'):continue
        if len(row)!=6:raise ValueError('heavy gate record needs six columns')
        stamp,head,branch,digest,mode,path=row
        utc(stamp)
        if not HEX40.fullmatch(head) or not HEX64.fullmatch(digest) or mode not in ('heavy','light','post-merge-main'):
            raise ValueError('invalid heavy gate record')
        if sha(read(path))!=digest:raise ValueError('archived gate log missing or changed')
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
    if any(code and code in pr['title'] for code in excluded):return False
    for span,block in owner.blocks():
        if span=='2242-2242' and sha(block.encode())=='8ffd5bcc9a2e2b6b6566e280cfd41eca2d2337155cdfd1683149106623d20988' and pr.get('user',{}).get('login')=='dependabot[bot]':return True
        q=re.search(r' Question: «([^»]+)» Answer verbatim: «([^»]+)»',block)
        if not q:continue
        if q[2].strip() not in {'نعم','اعتمد','موافق','أوافق','نعم موافق'}:continue
        header=block.split(' Question:')[0]
        if re.fullmatch(r'- [0-9TZ:-]+ OWNER chat LIGHT-GATE(?: TELEGRAM [^\n]+)?',header) and '(20a)' in q[1] and '(20b)' not in q[1]:
            from plan_owner import CHAIN
            owner.block('ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0])
            return True
    return False


def gate_pass(pr,rows,git,owner=None,excluded=(),disposition=False,exception=False):
    head=pr['head']['sha'];branch=pr['head']['ref']
    if any(r['mode']=='heavy' and r['branch']==branch and merge_only(git,r['head'],head) for r in rows):return True
    if exception and not any(code and code in pr['title'] for code in excluded):return True
    if owner is not None:
        # Merge-slot CI authority does not waive completion/fix-round evidence.
        if light_basis(owner,pr,excluded):return True
    return bool(pr.get('merged_at') and (disposition or any(r['mode']=='post-merge-main' and r['branch']=='main' and r['head']==pr['merge_commit_sha'] for r in rows)))
