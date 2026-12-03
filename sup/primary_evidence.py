"""Primary repair evidence is nonempty and producer-bound to exact run/head."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import errno,fcntl,json,os,re,subprocess,sys
import stat
from datetime import datetime, timezone
from pathlib import Path
from plan_records import sha
from pr_lifecycle import load,save,InstallRecoveryRefused

def tooling_generation():
    """Reuse the worker's content/commit identity, including installed devtools."""
    root=Path(__file__).resolve().parents[2]
    manifest=root/'generation.json'
    if manifest.exists():
        generation=json.loads(manifest.read_text())['generation']
    else:
        from code_generation import source_generation
        pilot=Path(__file__).resolve().parents[1]
        tasks=Path(os.environ.get('PILOT_TEST_TOOLS_ROOT',str(root/'codex-tasks')))
        generation=source_generation(root,pilot=pilot,tasks=tasks)['generation']
    if not re.fullmatch('[0-9a-f]{64}',generation):raise ValueError('invalid tooling generation')
    return generation

def failure_class(reason):
    # Availability/publication failures only. Unknown and PR/test failures cannot
    # earn another attempt merely because tooling changed.
    if reason in ('cannot allocate GitHub evidence snapshot',
                  'cannot read checked-out head',
                  'cannot publish passing gate transcript',
                  'cannot mirror passing gate evidence',
                  'cannot record collection completion'):
        return 'tooling'
    if reason=='npm ci failed: ENOSPC':return 'tooling'
    if re.search(r'(?i)assertion|test.*fail|compil.*error|analy[sz].*error',reason):return 'pr-failure'
    return 'unknown'

def flutter_helper():
    return Path(__file__).resolve().parents[2]/'codex-tasks/devtools/gate_flutter_outputs.py'

def escalation_text(pr,head,reason):
    return f'{pr} primary-evidence-collection head={head}: {reason}\n'

def escalation_identity(path):
    if path.is_symlink():raise ValueError('symlink escalation')
    stat=path.stat()
    return dict(sha256=sha(path.read_bytes()),mtime_ns=stat.st_mtime_ns,inode=stat.st_ino)

def seal(path,pr,head,run):
    path=Path(path);raw=path.read_bytes()
    if not raw.strip() or not re.fullmatch('[0-9a-f]{40}',head) or not run or path.is_symlink():raise ValueError('nonempty producer-bound evidence required')
    save(Path(str(path)+'.identity.json'),dict(version=1,pr=int(pr),head=head,run=str(run),sha256=sha(raw)))

def verify(path,pr,head):
    path=Path(path)
    if os.path.lexists(path.parent/f'.claim-install-{pr}.json'):raise ValueError('claim snapshot recovery required')
    def capture(target,limit,label):
        flags=os.O_RDONLY|os.O_NONBLOCK|getattr(os,'O_NOFOLLOW',0)
        try:fd=os.open(target,flags)
        except FileNotFoundError as exc:raise FileNotFoundError(f'{label} missing') from exc
        except OSError as exc:
            if exc.errno in (errno.ELOOP,errno.EMLINK):
                raise ValueError(f'{label} symlink refused') from exc
            raise
        try:
            info=os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):raise ValueError(f'{label} nonregular file refused')
            if info.st_size>limit:raise ValueError(f'{label} oversized')
            chunks=[];remaining=limit+1
            while remaining:
                chunk=os.read(fd,min(65536,remaining))
                if not chunk:break
                chunks.append(chunk);remaining-=len(chunk)
            raw=b''.join(chunks)
            if len(raw)>limit:raise ValueError(f'{label} oversized')
            return raw
        finally:os.close(fd)
    identity=Path(str(path)+'.identity.json')
    sidecar=capture(identity,4096,'identity sidecar')
    raw=capture(path,32*1024*1024,'primary evidence')
    return verify_bytes(path,pr,head,raw,sidecar)

def verify_bytes(path,pr,head,transcript,sidecar):
    path=Path(path)
    if os.path.lexists(path.parent / f'.claim-install-{pr}.json'):
        raise ValueError('claim snapshot recovery required')
    try:record=json.loads(sidecar)
    except (UnicodeDecodeError,json.JSONDecodeError) as exc:raise ValueError('identity sidecar malformed JSON') from exc
    if not isinstance(record,dict):raise ValueError('identity sidecar malformed schema')
    if (not transcript.strip() or record.get('version')!=1 or record.get('pr')!=int(pr) or
            record.get('head')!=head or not isinstance(record.get('run'),str) or not record.get('run') or
            not isinstance(record.get('sha256'),str) or record.get('sha256')!=sha(transcript)):
        raise ValueError('primary evidence missing/stale/unbound')
    return True

def read_transcript(stream):
    """Read a CLI transcript without consuming more than its accepted bound."""
    from primary_evidence_parts.evidence import TRANSCRIPT_LIMIT

    raw = stream.read(TRANSCRIPT_LIMIT + 1)
    if len(raw) > TRANSCRIPT_LIMIT:
        raise ValueError('transcript oversized')
    return raw

def collection(path,pr,head,op,reason=''):
    state=Path(path).parent
    from pr_lifecycle import claim_mutex
    with claim_mutex(state):
        return collection_locked(path,pr,head,op,reason)

def collection_locked(path,pr,head,op,reason=''):
    """One evidence-only attempt per head/repair epoch; never touch round counts."""
    state=Path(path).parent
    if not re.fullmatch('[0-9a-f]{40}',head):raise ValueError('invalid collection head')
    lifecycle=load(state,int(pr));epoch=lifecycle['epoch']
    from repair_lifecycle.regate import pending
    credits=sorted(item['credit'] for item in pending(lifecycle))
    dest=state/f'primary-evidence-collection-{int(pr)}.json'
    if dest.is_symlink():raise ValueError('symlink collection record')
    row=json.loads(dest.read_text()) if dest.exists() else {}
    same=row.get('head')==head and row.get('epoch')==epoch and row.get('credit_regate',[])==credits
    retries=row.get('retry_generations',[]) if row.get('head')==head else []
    if op=='begin':
        if same:
            if (row.get('status')!='retry-ready' or row.get('retry_generation')!=tooling_generation() or
                    (state/f'ESCALATE-{pr}').exists()):
                raise ValueError(row.get('reason') or 'previous collection interrupted before producing fresh evidence')
        row=dict(head=head,epoch=epoch,status='collecting',reason='',retry_generations=retries)
        if credits:
            import sqlite3
            import jsonschema
            from primary_evidence_parts.preserve import preserve_original
            try:
                reference=preserve_original(state,int(pr),pending(lifecycle))
            except (sqlite3.Error,jsonschema.ValidationError) as error:
                raise ValueError('original evidence archive failed') from error
            if reference is not None:
                row['original_evidence'] = reference
    elif op=='fail':
        if same and row.get('status')=='failed':return False
        row=dict(head=head,epoch=epoch,status='failed',reason=reason,
                 reason_class=failure_class(reason),generation=tooling_generation(),retry_generations=retries)
        if reason=='Flutter generated outputs unavailable' and not flutter_helper().exists():
            row.update(reason_class='tooling',missing_helper=str(flutter_helper()))
    elif op=='published':
        alert=state/f'ESCALATE-{pr}'
        if (not same or row.get('status')!='failed' or alert.read_text()!=
                escalation_text(pr,head,row['reason'])):raise ValueError('collection escalation changed')
        # A legacy failure may have been acknowledged before this publication.
        # Preserve its original failure/install ordering before save changes it.
        legacy_failure(row,dest,alert,publishing=True)
        row['escalation']=escalation_identity(alert)
    elif op=='done':
        if not same:raise ValueError('collection identity changed')
        row.update(status='complete',reason='collection already completed for this head/epoch; evidence invalidated again')
    else:raise ValueError('unknown collection operation')
    row['credit_regate']=credits
    save(dest,row)
    return True

def current_head(pr):
    result=subprocess.run(['gh','pr','view',str(pr),'-R','Khalid9814/baloot-platform',
                           '--json','headRefOid','--jq','.headRefOid'],
                          capture_output=True,text=True,timeout=10,check=True,
                          env=dict(os.environ,GH_NOCACHE='1'))
    head=result.stdout.strip()
    if not re.fullmatch('[0-9a-f]{40}',head):raise ValueError('PR head unavailable')
    return head

def release_escalation(pr):
    # Prep excludes this label independently of the local escalation file.
    subprocess.run(['gh','pr','edit',str(pr),'-R','Khalid9814/baloot-platform',
                    '--remove-label','autopilot:escalated'],
                   capture_output=True,text=True,timeout=10,check=True)

def legacy_failure(row,record,alert,publishing=False):
    """The pre-generation Flutter refusal can prove a subsequently installed tool.

    No blanket migration of unknown old failures: require the exact availability
    reason and a nonempty helper installed after both failure records.
    """
    if ('generation' in row or 'reason_class' in row or
            row.get('reason')!='Flutter generated outputs unavailable'):return False
    helper=flutter_helper()
    failed_ns=record.stat().st_mtime_ns
    if not publishing:failed_ns=max(failed_ns,alert.stat().st_mtime_ns)
    if (helper.is_symlink() or not helper.is_file() or not helper.stat().st_size or
            helper.stat().st_mtime_ns<=failed_ns):
        return False
    row.update(reason_class='tooling',generation=sha(b'legacy:missing:gate_flutter_outputs.py'),
               escalation=escalation_identity(alert),
               migration=dict(helper=str(helper),sha256=sha(helper.read_bytes()),
                              installed_ns=helper.stat().st_mtime_ns))
    return True

def reconcile(state,now):
    """Health tick grants one evidence-only retry per new tooling generation."""
    state=Path(state);alerts={};generation=None
    paths=[p for p in sorted(state.glob('ESCALATE-*')) if re.fullmatch(r'ESCALATE-[1-9][0-9]*',p.name)]
    if not paths:return alerts
    from pr_lifecycle import claim_mutex,InstallRecoveryRefused
    try:
        lock_context=claim_mutex(state,blocking=False)
        lock_context.__enter__()
    except BlockingIOError:return alerts
    except InstallRecoveryRefused as error:
        return {'state-install-recovery-refused':('CRIT','state install recovery refused: '+str(error))}
    try:
        for alert in paths:
            try:
                pr=int(alert.name.removeprefix('ESCALATE-'))
                record=state/f'primary-evidence-collection-{pr}.json'
                if record.is_symlink() or alert.is_symlink() or not record.is_file():continue
                row=json.loads(record.read_text());head=row.get('head','')
                if (not re.fullmatch('[0-9a-f]{40}',head) or row.get('status') not in ('failed','retry-ready') or
                        row.get('epoch')!=load(state,pr)['epoch'] or
                        alert.read_text()!=escalation_text(pr,head,row.get('reason',''))):continue
                migrated=legacy_failure(row,record,alert)
                tooling_reason=(failure_class(row['reason'])=='tooling' or
                    (row['reason']=='Flutter generated outputs unavailable' and
                     (row.get('missing_helper')==str(flutter_helper()) or row.get('migration'))))
                if (row.get('reason_class')!='tooling' or not tooling_reason or
                        row.get('escalation')!=escalation_identity(alert)):continue
                if (not re.fullmatch('[0-9a-f]{64}',row.get('generation','')) or
                        not isinstance(row.get('retry_generations',[]),list) or
                        any(not isinstance(g,str) or not re.fullmatch('[0-9a-f]{64}',g)
                            for g in row.get('retry_generations',[]))):continue
                if generation is None:generation=tooling_generation()
                retries=row.get('retry_generations',[])
                recovering=row['status']=='retry-ready' and row.get('retry_generation')==generation
                if (row.get('generation')==generation or (generation in retries and not recovering) or
                        current_head(pr)!=head):continue
                identity=row['escalation']
                stamp=datetime.fromtimestamp(now,timezone.utc).strftime('%Y%m%dT%H%M%SZ')
                handled=alert.with_name(alert.name+'.handled-tooling-'+stamp)
                if handled.exists():raise FileExistsError('handled receipt already exists')
                if migrated:save(record,row)
                if not recovering:
                    row.update(status='retry-ready',retry_generation=generation,
                               retry_generations=retries+[generation])
                    save(record,row)
                # Persist proof and allowance before retiring the alert. A crash
                # here can finish the rename, but cannot grant a second retry.
                with (state.parent/'baloot-log.txt').open('a') as log:
                    log.write(f'{stamp} [primary-evidence] {alert.name} handled-tooling '
                              f'head={head} old_generation={row["generation"]} generation={generation} '
                              f'evidence={record} escalation_sha256={identity["sha256"]} '
                              f'destination={handled.name}\n')
                if escalation_identity(alert)!=identity:raise ValueError('newer escalation exists')
                release_escalation(pr)
                if escalation_identity(alert)!=identity:raise ValueError('newer escalation exists')
                alert.rename(handled)
            except (OSError,ValueError,KeyError,TypeError,AttributeError,subprocess.SubprocessError) as error:
                alerts['primary-evidence-escalation-proof']=('WARN',
                    f'primary evidence escalation kept open: {alert.name}: {type(error).__name__}: {error}')
    finally:
        lock_context.__exit__(None,None,None)
    return alerts

if __name__=='__main__':
    if len(sys.argv) > 1 and sys.argv[1] in ('publish', 'resolve'):
        import argparse
        import sqlite3
        import jsonschema
        from primary_evidence_parts.evidence import publish, resolve

        # LIBRARY_ADMISSION: CLI parsing | Python@3.12 argparse | ArgumentParser, add_subparsers, parse_args |
        #   Python Library Reference checked 2026-11-26 | sup/primary_evidence.py
        # LIBRARY_ADMISSION: CLI output and canonical PR parsing | Python@3.12 json |
        #   dumps, loads after fullmatch | Python Library Reference checked 2026-11-26 | sup/primary_evidence.py
        # LIBRARY_ADMISSION: schema and database refusals | jsonschema@4.10.3, Python@3.12 sqlite3 |
        #   ValidationError, Error | pinned CI docs checked 2026-11-26 | sup/primary_evidence.py
        class EvidenceParser(argparse.ArgumentParser):
            def error(self, message):
                print(message, file=sys.stderr)
                self.exit(1)

        parser = EvidenceParser()
        commands = parser.add_subparsers(dest='command', required=True)
        publish_parser = commands.add_parser('publish')
        publish_parser.add_argument('state')
        publish_parser.add_argument('pr')
        publish_parser.add_argument('head')
        publish_parser.add_argument('run')
        publish_parser.add_argument('transcript')
        resolve_parser = commands.add_parser('resolve')
        resolve_parser.add_argument('state')
        resolve_parser.add_argument('pr')
        resolve_parser.add_argument('head')
        resolve_parser.add_argument('run')
        try:
            args = parser.parse_args()
            pr = json.loads(args.pr) if re.fullmatch(r'[1-9][0-9]*', args.pr) else args.pr
            if args.command == 'publish':
                if args.transcript == '-':
                    raw = read_transcript(sys.stdin.buffer)
                else:
                    with Path(args.transcript).open('rb') as stream:
                        raw = read_transcript(stream)
                result = publish(args.state, pr, args.head, args.run, raw)
            else:
                result = resolve(args.state, pr, args.head, args.run)
            print(json.dumps(result, sort_keys=True, separators=(',', ':')))
            sys.exit(0)
        except (OSError, ValueError, KeyError, IndexError,
                jsonschema.ValidationError, sqlite3.Error) as exc:
            print(str(exc), file=sys.stderr)
            sys.exit(1)
    try:
        op,path,pr,head,*run=sys.argv[1:]
        if op in ('begin','fail','done','published'):
            if not collection(path,int(pr),head,op,run[0] if run else ''):sys.exit(2)
        else:seal(path,int(pr),head,run[0]) if op=='seal' else verify(path,int(pr),head)
    except InstallRecoveryRefused as exc:print(str(exc),file=sys.stderr);sys.exit(1)
    except (OSError,ValueError,KeyError,IndexError) as exc:print(str(exc),file=sys.stderr);sys.exit(1)
