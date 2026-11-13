#!/usr/bin/env python3
"""Fetch an exact-head comment with immutable source coordinates; no keys."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import argparse
import json
import subprocess
import sys
from merge_slot import REPO,run,review_verdict,review_pass,review_reference,threads_resolved


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--state',required=True);ap.add_argument('--pr',type=int,required=True);ap.add_argument('--head',required=True);ap.add_argument('--verdict-only',action='store_true');ap.add_argument('--reference',action='store_true')
    ap.add_argument('--terminal',action='store_true');ap.add_argument('--attempt');ap.add_argument('--input');ap.add_argument('--session');ap.add_argument('--cursor',type=int,default=0)
    a=ap.parse_args()
    try:
        if a.terminal:
            from review_terminal import collect
            pages=json.load(sys.stdin)
            if not isinstance(pages,list) or any(not isinstance(p,list) for p in pages):raise ValueError('malformed terminal pages')
            collect(a.state,a.pr,a.head,a.attempt,a.input,a.session,[c for page in pages for c in page],a.cursor)
            return 0
        pages=json.loads(run(['gh','api',f'repos/{REPO}/issues/{a.pr}/comments?per_page=100','--paginate','--slurp']))
        if not isinstance(pages,list) or any(not isinstance(p,list) for p in pages):raise ValueError('incomplete review pages')
        comments=[c for page in pages for c in page]
        verdict,url=review_verdict(comments,a.head,a.pr)
        if a.reference:
            from review_contract import accepted
            if verdict!='PASS' or not threads_resolved(a.pr):return 1
            c=next(c for c in comments if c.get('html_url')==url)
            if not accepted(a.state,a.pr,a.head,c,comments):return 1
            print(' '.join(str(x) for x in review_reference(c,a.pr)));return 0
        print(verdict+' '+url)
        return 0 if (a.verdict_only and verdict!='none') or review_pass(a.state,a.pr,a.head,comments) else 1
    except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError) as e:
        print('review evidence refused: '+str(e),file=sys.stderr);return 1


if __name__=='__main__':sys.exit(main())
