"""Account for every failed terminal command, not selected excerpt spellings."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import errno,hashlib,json,re,os,importlib.util,stat

MAX_LOG_BYTES = 8 * 1024 * 1024
MAX_CENSUS_BYTES = 8 * 1024 * 1024
MAX_SEAL_BYTES = 1 * 1024 * 1024
OBSERVED_MAX_OUTPUT_BYTES = 289_059
MAX_OUTPUT_BYTES = max(32 * 1024 * 1024, 8 * OBSERVED_MAX_OUTPUT_BYTES)
MIN_CENSUS_ROW_BYTES = 131
MAX_CENSUS_ROWS = 4_000
REJECTED_EVIDENCE = object()


def _read_regular(path, limit):
    """Read one bounded regular leaf without following a final symlink."""
    fd = os.open(os.fspath(path), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError('artifact is not a bounded regular file')
        raw = bytearray()
        while len(raw) <= limit:
            chunk = os.read(fd, min(65536, limit + 1 - len(raw)))
            if not chunk:
                break
            raw.extend(chunk)
        if len(raw) > limit:
            raise ValueError('artifact exceeds size limit')
        return bytes(raw)
    finally:
        os.close(fd)


def _json(raw):
    return json.loads(raw.decode('utf-8'))


def _rows(raw, census_path):
    if len(raw) > MAX_CENSUS_BYTES:
        raise ValueError('census too large')
    lines = raw.split(b'\n') if raw else []
    if lines and lines[-1] == b'':
        lines.pop()
    if len(lines) > MAX_CENSUS_ROWS:
        raise ValueError('too many census rows')
    if len(raw) < len(lines) * MIN_CENSUS_ROW_BYTES:
        raise ValueError('invalid census row count or size')
    separators = (b'\r', b'\v', b'\f', b'\x1c', b'\x1d', b'\x1e',
                  b'\x85', b'\xe2\x80\xa8', b'\xe2\x80\xa9')
    if any(any(separator in line for separator in separators) for line in lines):
        raise ValueError('invalid census row separator')
    rows = [_json(line) for line in lines]
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('output_path'), str):
            raise ValueError('malformed census row')
        output = _read_regular(row['output_path'], MAX_OUTPUT_BYTES)
        if hashlib.sha256(output).hexdigest() != row.get('output_sha256'):
            raise ValueError('output digest mismatch')
        row['output'] = output.decode('utf-8', errors='replace')
    return rows


def census(rows):
    if not isinstance(rows,list) or not rows:return None
    failed=[]
    for row in rows:
        if type(row.get('exit_code')) is not int or not row.get('command') or not isinstance(row.get('output'),str):return None
        if not row['exit_code']:continue
        if row['exit_code'] in (124,137,126,127):return None
        text=re.sub(r'\x1b\[[0-9;]*m','',row['output'])
        if re.search(r'MODULE_NOT_FOUND|Cannot find (?:module|package)|Bail out!|SyntaxError:|command not found',text):return None
        if text.count('TAP version 13')==1 and not re.search(r'(?m)^\s*(?:✖|×|✗|FAIL\b)',text):
            try:
                try:from gate_failures import tap_failures
                except ImportError:
                    root=__import__('pathlib').Path(os.environ.get('CODEX_TASKS_DEVTOOLS',str(__import__('pathlib').Path(os.environ.get('PILOT_TEST_TOOLS_ROOT','/home/khalid/work/codex-tasks'))/'devtools')))
                    spec=importlib.util.spec_from_file_location('c2_terminal_tap',root/'gate_failures.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);tap_failures=module.tap_failures
                assertions=tap_failures(text[text.index('TAP version 13'):].strip())
            except (ImportError,ValueError,OSError):return None
            if not assertions:return None
            failed.extend(assertions.elements());continue
        return None
    return failed or None


def read_rows(path):
    return _rows(_read_regular(path, MAX_CENSUS_BYTES), path)


def child_rows(text):
    import re
    markers=re.findall(r'^COMMAND_CENSUS:.*$',text,re.M)
    if not markers:return None
    refs=re.findall(r'^COMMAND_CENSUS: (\S+) ([0-9a-f]{64})$',text,re.M)
    if len(markers)!=1 or len(refs)!=1:return REJECTED_EVIDENCE
    path,digest=refs[0]
    try:
        seal_raw=_read_regular(path+'.seal.json', MAX_SEAL_BYTES)
        raw=_read_regular(path, MAX_CENSUS_BYTES)
        if hashlib.sha256(seal_raw).hexdigest()!=digest:return REJECTED_EVIDENCE
        meta=_json(seal_raw)
        if not isinstance(meta,dict):return REJECTED_EVIDENCE
        if meta.get('census_sha256')!=hashlib.sha256(raw).hexdigest():return REJECTED_EVIDENCE
        inventory,results=meta.get('inventory'),meta.get('results')
        if (not isinstance(inventory,list) or not isinstance(results,list) or
            any(not isinstance(result,dict) for result in results)):return REJECTED_EVIDENCE
        rows=_rows(raw,path)
        terminal=re.findall(r'^GATE EXIT CODE: ([01])$',text,re.M)
        if (not rows or meta.get('complete') is not True or
            len(inventory)!=len(rows) or len(results)!=len(rows) or not terminal or int(terminal[-1])!=meta.get('exit_code')):return REJECTED_EVIDENCE
        for index,(row,result) in enumerate(zip(rows,meta['results'])):
            if result.get('index')!=index or result.get('command')!=row['command'] or result.get('exit_code')!=row['exit_code'] or result.get('output_sha256')!=row['output_sha256']:return REJECTED_EVIDENCE
        return rows
    except (OSError,ValueError,TypeError,KeyError,UnicodeError,RecursionError):
        return REJECTED_EVIDENCE


def terminal_rows(log):
    path=str(log)+'.commands.jsonl'
    seal_path=str(log)+'.commands.seal.json'
    try:
        census_raw=_read_regular(path, MAX_CENSUS_BYTES)
    except OSError as error:
        if error.errno != errno.ENOENT or os.path.lexists(seal_path):return REJECTED_EVIDENCE
        try:
            log_raw=_read_regular(log, MAX_LOG_BYTES)
            return child_rows(log_raw.decode('utf-8'))
        except OSError as log_error:
            return None if log_error.errno == errno.ENOENT else REJECTED_EVIDENCE
        except (ValueError,UnicodeError):return REJECTED_EVIDENCE
    except (ValueError,UnicodeError):
        return REJECTED_EVIDENCE
    try:
        log_raw=_read_regular(log, MAX_LOG_BYTES)
        seal_raw=_read_regular(seal_path, MAX_SEAL_BYTES)
        seal=_json(seal_raw)
        if not isinstance(seal,dict):return REJECTED_EVIDENCE
        if seal.get('log_sha256')!=hashlib.sha256(log_raw).hexdigest() or seal.get('census_sha256')!=hashlib.sha256(census_raw).hexdigest():return REJECTED_EVIDENCE
        rows=_rows(census_raw,path)
        result=[]
        for row in rows:
            if re.search(r'^COMMAND_CENSUS:',row['output'],re.M):
                children=child_rows(row['output'])
                if children is REJECTED_EVIDENCE:return REJECTED_EVIDENCE
                if not children or (row['exit_code'] and not any(r.get('exit_code') for r in children)):return REJECTED_EVIDENCE
                result.extend(children)
            else:result.append(row)
        return result or REJECTED_EVIDENCE
    except (OSError,ValueError,TypeError,KeyError,UnicodeError,RecursionError):
        return REJECTED_EVIDENCE
