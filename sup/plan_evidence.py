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


class Provider:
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

    def review_file(self,path):
        return TransportMethods.review_file(self, path, _module_context=globals())

    def exclusion_policy(self):
        return TransportMethods.exclusion_policy(self, _module_context=globals())

    def file(self,path,missing=None):
        return TransportMethods.file(self, path, missing, _module_context=globals())

    def api(self,path,pages=False,fresh=False):
        return TransportMethods.api(self, path, pages, fresh, _module_context=globals())

    def api_page(self,target):
        return TransportMethods.api_page(self, target, _module_context=globals())

    @staticmethod
    def merged_binding(pr):
        if not isinstance(pr,dict) or not pr.get('merged_at'):return None
        merge=pr.get('merge_commit_sha');head=pr.get('head')
        head=head.get('sha') if isinstance(head,dict) else None
        if all(isinstance(s,str) and HEX40.fullmatch(s) for s in (merge,head)):return [merge,head]

    def merged_memo(self,path,pages,key,write=False):
        return TransportMethods.merged_memo(self, path, pages, key, write, _module_context=globals())

    def git(self,*args):
        # Use the chooser/regate boundary, including its environment, replacement
        # and graft protection and local configuration inspection.
        return SourcesMethods.git(self, *args, _module_context=globals())

    def read(self,url):
        return SourcesMethods.read(self, url, _module_context=globals())

    def source_comment(self,ref):
        return SourcesMethods.source_comment(self, ref, _module_context=globals())

    def published(self,ref):
        return SourcesMethods.published(self, ref, _module_context=globals())

    def archive(self,path):
        return SourcesMethods.archive(self, path, _module_context=globals())

    def all_merged(self):
        return SourcesMethods.all_merged(self, _module_context=globals())

    def pr(self,n):
        return HistoryMethods.pr(self, n, _module_context=globals())

    def changed_files(self,n):return HistoryMethods.changed_files(self, n, _module_context=globals())

    def on_main(self,head):return HistoryMethods.on_main(self, head, _module_context=globals())

    def up_to_date(self,head):return HistoryMethods.up_to_date(self, head, _module_context=globals())

    def before_base(self,head):return HistoryMethods.before_base(self, head, _module_context=globals())

    def first_parent(self,head):return HistoryMethods.first_parent(self, head, _module_context=globals())

    def reverted(self,n):
        # Merged revert records are explicit; ambiguous/unparseable revert evidence keeps work open.
        return HistoryMethods.reverted(self, n, _module_context=globals())

    def ci_green(self,head):
        return HistoryMethods.ci_green(self, head, _module_context=globals())

    def current_check_contract(self,pr,record,code):
        return HistoryMethods.current_check_contract(self, pr, record, code, _module_context=globals())

    def historical_ci_green(self,pr,record,code):
        return HistoryMethods.historical_ci_green(self, pr, record, code, _module_context=globals())

    def independent_head(self,pr):
        return HistoryMethods.independent_head(self, pr, _module_context=globals())

    def github_diff(self,pr):
        # For merged PRs use its actual base parent, never today's main three-dot head.
        return HistoryMethods.github_diff(self, pr, _module_context=globals())

    def queue_tasks(self):
        return AuthorityMethods.queue_tasks(self, _module_context=globals())

    def packet_scopes(self,code,expected_digest=None,packet_raw=None):
        return AuthorityMethods.packet_scopes(self, code, expected_digest, packet_raw, _module_context=globals())

    def packet_paths(self,code,packet_raw=None):
        return AuthorityMethods.packet_paths(self, code, packet_raw, _module_context=globals())

    def allowed_answers(self,sid):
        # Branch-specific owners remain closed to other arbitrary words.
        return AuthorityMethods.allowed_answers(self, sid, _module_context=globals())

    def owner_gate(self,sid,row,intended_pr=None):
        return AuthorityMethods.owner_gate(self, sid, row, intended_pr, _module_context=globals())

    def owner_merge_gate(self,sid,row):
        # Completion only: no --merge parser is invoked before the owner's merge.
        return AuthorityMethods.owner_merge_gate(self, sid, row, _module_context=globals())

    def pure_split(self,s):
        return AgreementsMethods.pure_split(self, s, _module_context=globals())

    def postmerge_attempted(self,n):
        return AgreementsMethods.postmerge_attempted(self, n, _module_context=globals())

    def ruleset_proof(self,a):
        return AgreementsMethods.ruleset_proof(self, a, _module_context=globals())

    def resolve_citation(self,c,audited):
        return AgreementsMethods.resolve_citation(self, c, audited, _module_context=globals())

    def audit_binding(self,release):
        return AgreementsMethods.audit_binding(self, release, _module_context=globals())

    def verify_agreement(self,reference,code,pr):
        return AgreementsMethods.verify_agreement(self, reference, code, pr, _module_context=globals())

    def lock_decision(self,row):
        return AgreementsMethods.lock_decision(self, row, _module_context=globals())

    def agreement_directory(self):
        return AgreementsMethods.agreement_directory(self, _module_context=globals())

    def task_document(self,source,digest):
        return AgreementsMethods.task_document(self, source, digest, _module_context=globals())

    def check_agreement(self,s,path,base):
        return AgreementsMethods.check_agreement(self, s, path, base, _module_context=globals())

    def amendment_proposals(self):
        return AgreementsMethods.amendment_proposals(self, _module_context=globals())

    def queue_inventory(self):
        return AgreementsMethods.queue_inventory(self, _module_context=globals())

    def split_proposals(self):
        return AgreementsMethods.split_proposals(self, _module_context=globals())

    def scope_proposals(self):
        return AgreementsMethods.scope_proposals(self, _module_context=globals())

    def review_packet_inventory(self):
        return AgreementsMethods.review_packet_inventory(self, _module_context=globals())
