#!/usr/bin/env python3
"""One-shot landing migration: re-fetch PASS for each open exact head, then mark."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
from merge_slot import pages, review_verdict, threads_resolved


def migrate(state, repo):
    failed=False
    env=dict(os.environ,REVIEW_STATE=str(state),REVIEW_REPO=str(repo))
    for pr in pages('pulls?state=open&base=main&per_page=100'):
        n=pr['number'];head=pr['head']['sha']
        try:
            comments=pages(f'issues/{n}/comments?per_page=100')
            if review_verdict(comments,head,n)[0]!='PASS' or not threads_resolved(n):continue
            # --mark fetches the head and verdict again; a race cannot mark stale evidence.
            result=subprocess.run(['bash',str(Path(__file__).with_name('review.sh')),str(n),'--mark'],env=env,check=False)
            if result.returncode:failed=True
        except (ValueError,KeyError,TypeError,OSError,subprocess.SubprocessError) as error:
            print(f'migration #{n} failed: {error}',file=sys.stderr);failed=True
    return int(failed)


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--state',required=True);ap.add_argument('--repo',required=True)
    a=ap.parse_args();sys.exit(migrate(a.state,a.repo))
