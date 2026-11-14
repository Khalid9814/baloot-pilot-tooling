"""Read-only evidence provider; every consumed byte is inventoried for audit replay."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import csv
from datetime import datetime,timezone
from email.utils import parsedate_to_datetime
import gzip
import hashlib
from http.client import parse_headers,HTTPException
import importlib.util
import io
import json
import os
import stat
from pathlib import Path
import re
import subprocess
import tempfile
import time
import zlib
import sys
from urllib.parse import urlparse
from plan_owner import Owner, CHAIN
from plan_records import sha,HEX40
from plan_heavy import gate_rows
from merge_slot import required_green,review_pass

SUP=Path(__file__).resolve().parent
TASKS=Path('/home/khalid/work/codex-tasks')
REPO='Khalid9814/baloot-platform'


def stderr_excerpt(stderr):
    text=stderr.decode('utf-8','replace') if isinstance(stderr,bytes) else (stderr or '')
    text=re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]','',text)
    text=re.sub(r'(?im)(authorization\s*:\s*|(?:token|password|secret)\s*[=:]\s*)[^\r\n]+',r'\1[redacted]',text)
    text=re.sub(r'(?i)\b(?:gh[pousr]_[A-Za-z0-9_]+|github_pat_[A-Za-z0-9_]+|bearer\s+\S+)', '[redacted]',text)
    text=re.sub(r'https?://\S+','[url]',text)
    return ' '.join(''.join(c if c.isprintable() else ' ' for c in text).split())[:240] or '(no stderr)'


def retry_delay(stderr,attempt):
    text=stderr.decode('utf-8','replace') if isinstance(stderr,bytes) else (stderr or '')
    status=re.search(r'\bHTTP(?:/\d(?:\.\d)?)?\s+(\d{3})\b',text,re.I)
    code=int(status[1]) if status else None
    rate=bool(re.search(r'\b(?:secondary rate limit|rate limit exceeded|abuse detection)\b',text,re.I))
    # An explicit non-retryable HTTP status takes precedence over incidental text.
    if code is not None:
        transient=500<=code<=599 or code==429 or (code==403 and rate)
    else:transient=rate or bool(re.search(r'connection reset|timed? out|timeout',text,re.I))
    if not transient:return None
    delay=min(5,2**(attempt-1))
    after=re.search(r'(?im)^\s*Retry-After:\s*([^\r\n]+)',text)
    if after:
        try:
            value=after[1].strip()
            delay=int(value) if value.isdecimal() else (parsedate_to_datetime(value)-datetime.now(timezone.utc)).total_seconds()
        except (ValueError,TypeError,OverflowError):pass
    return max(0,min(5,delay))


from plan_evidence_parts.transport import TransportMethods
from plan_evidence_parts.sources import SourcesMethods
from plan_evidence_parts.history import HistoryMethods
from plan_evidence_parts.authority import AuthorityMethods
from plan_evidence_parts.agreements import AgreementsMethods


class Provider(TransportMethods, SourcesMethods, HistoryMethods, AuthorityMethods, AgreementsMethods):
    _evidence_api = sys.modules[__name__]
    def __init__(self,plan,state,repo,merged=None,open_prs=None):
        self.plan=plan;self.state=Path(state);self.repo=Path(repo);self.inputs={};self.memo={};self.known_prs={}
        self.owner=Owner(plan,lambda:self.file(Path(os.environ.get('PILOT_EVIDENCE_TASKS',str(TASKS)))/'claude-ledger.md').decode(),
                         lambda:self.file(Path(os.environ.get('PILOT_EVIDENCE_TASKS',str(TASKS)))/'owner-answers.chain.tsv').decode(),
                         expected_head=lambda:CHAIN.checkpoint_head(CHAIN.checkpoint_path(Path(os.environ.get('PILOT_EVIDENCE_TASKS',str(TASKS)))/'owner-answers.chain.tsv'),self.file),
                         state=self.state,read_file=self.file)
        self.merged=merged if merged is not None else self.all_merged()
        self.open_prs=open_prs if open_prs is not None else self.api('pulls?state=open&per_page=100',pages=True)
        self.no_light_codes=self.exclusion_policy()
        self.gate_problems=[]
        self.gate_rows=gate_rows(self.file(self.state/'heavy-gate-pass.tsv',missing=b'').decode(),self.archive,self.gate_problems)

    @staticmethod
    def merged_binding(pr):
        if not isinstance(pr,dict) or not pr.get('merged_at'):return None
        merge=pr.get('merge_commit_sha');head=pr.get('head')
        head=head.get('sha') if isinstance(head,dict) else None
        if all(isinstance(s,str) and HEX40.fullmatch(s) for s in (merge,head)):return [merge,head]
