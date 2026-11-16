"""Publication overlay plus the real merge_enforcement merge entry point.

Only the selected PR and simulated comments are overlaid. CI, Git graph, packet,
owner chain and all other completion evidence use the production readers.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch


def copy_state(source,destination):
    """Copy only completion inputs; never preserve absolute live archive paths."""
    source=Path(source);destination=Path(destination)
    destination.mkdir(parents=True,exist_ok=True)
    from queue_registry import NAME
    names=[NAME,'deferred','priority-task.md','heavy-gate-pass.tsv','gate-logs','sup-reviewed','no-light-gate-codes',
           'priority-queue','dedicated-queue','plan-packets','merge-assessments','author-assessments',
           'enforcement-plan-installed','plan-locks.json','plan-next-locks.json',
           'lock-decisions','plan-splits','plan-scopes','plan-amendments','audit-binding-invalid','plan-progress.json',
           'review-publications','review-deployments','review-output-blocks']
    paths=[source/name for name in names]
    paths+=list(source.glob('priority-task.taken-*.md'))+list(source.glob('priority-task.inflight-*.md'))+list(source.glob('owner-approved-github-*'))
    paths+=list(source.glob('postmerge-heavy-*.attempt.json'))
    for pattern in ('ci-contract-*.json','ready-head-*.json','timeout-rerun-*','required-*.txt','evidence-*.md','guidance-*.md'):
        paths+=list(source.glob(pattern))
    for path in paths:
        if path.is_symlink():raise ValueError('symlinked probe evidence')
        if path.is_dir():shutil.copytree(path,destination/path.name,dirs_exist_ok=True,symlinks=True)
        elif path.is_file():shutil.copy2(path,destination/path.name)
    records=destination/'heavy-gate-pass.tsv'
    if records.exists():
        import csv,io
        rows=list(csv.reader(io.StringIO(records.read_text()),delimiter='\t',strict=True))
        for row in rows:
            if len(row)==6:row[5]=str(destination/'gate-logs'/Path(row[5]).name)
        out=io.StringIO();csv.writer(out,delimiter='\t',lineterminator='\n').writerows(rows)
        records.write_text(out.getvalue())


@contextmanager
def overlay(dry):
    import merge_record as writer
    import merge_enforcement as checker
    from plan_evidence import Provider
    original_api=Provider.api;original_run=checker.run
    def api(p,path,pages=False,fresh=False):
        base=path.split('?')[0]
        if not pages and (base in dry.comments or base in dry.prs):return dry(base)
        data=original_api(p,path,pages,fresh=fresh)
        if pages and base.startswith('issues/') and base.endswith('/comments'):
            n=base.split('/')[1]
            data=list(data)+[c for c in dry.comments.values() if c['issue_url'].endswith('/issues/'+n)]
        return data
    def run(argv):
        # candidate() reads via run(), while Completion reads via Provider.api().
        if len(argv)==3 and argv[:2]==['gh','api']:
            prefix='repos/Khalid9814/baloot-platform/'
            path=str(argv[2]).removeprefix(prefix)
            if path in dry.prs:return json.dumps(dry(path))
        return original_run(argv)
    with patch.object(writer,'api',dry),patch.object(Provider,'api',api),patch.object(checker,'run',run):
        yield


def preflight(state,n,head,repo,plan,produce=True):
    import merge_record as writer
    import merge_enforcement as checker
    from merge_producer import produce as producer
    with tempfile.TemporaryDirectory(prefix='merge-preflight-') as directory:
        copied=Path(directory)/'state';copy_state(state,copied)
        dry=writer.DryRun(writer.api)
        with overlay(dry):
            if produce:producer(copied,n,head,plan_path=plan,repo=repo)
            writer.write_record(copied,n,head,repo,plan)
            # This is the actual CLI entry point, including Completion.merge_ready.
            args=['merge','--repo',str(repo),'--state',str(copied),'--pr',str(n),
                  '--plan',str(plan),'--require-completion']
            if checker.main(args)!=0:raise ValueError('real merge_ready preflight refused; no evidence published')
        print('DRY-RUN producer -> writer -> merge_enforcement.py merge (Completion.merge_ready) PASS; GitHub writes: 0')
