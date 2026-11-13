"""Account for every failed terminal command, not selected excerpt spellings."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import hashlib,json,re,os,importlib.util

def census(rows):
    if not isinstance(rows,list) or not rows:return None
    failed=[]
    for row in rows:
        if type(row.get('exit_code')) is not int or not row.get('command') or not isinstance(row.get('output'),str):return None
        if not row['exit_code']:continue
        if row['exit_code'] in (124,137,126,127):return None
        text=re.sub(r'\x1b\[[0-9;]*m','',row['output'])
        if re.search(r'MODULE_NOT_FOUND|Cannot find (?:module|package)|Bail out!|SyntaxError:|command not found',text):return None
        # Prefer structured TAP assertions, including complete terminal summary.
        if text.count('TAP version 13')==1 and not re.search(r'(?m)^\s*(?:✖|×|✗|FAIL\b)',text):
            try:
                try:from gate_failures import tap_failures
                except ImportError:
                    root=__import__('pathlib').Path(os.environ.get('CODEX_TASKS_DEVTOOLS',str(__import__('pathlib').Path(os.environ.get('PILOT_TEST_TOOLS_ROOT','/home/khalid/work/codex-tasks'))/'devtools')))
                    spec=importlib.util.spec_from_file_location('c2_terminal_tap',root/'gate_failures.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);tap_failures=module.tap_failures
                assertions=tap_failures(text[text.index('TAP version 13'):].strip())
            except (ImportError,ValueError):return None
            if not assertions:return None
            failed.extend(assertions.elements());continue
        # An unstructured excerpt cannot establish a complete assertion census.
        # Keep the command non-exempt rather than guess from a known substring.
        return None
    return failed or None

def read_rows(path):
    from pathlib import Path
    rows=[json.loads(line) for line in Path(path).read_text().splitlines()]
    for row in rows:
        raw=Path(row['output_path']).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=row['output_sha256']:return None
        row['output']=raw.decode(errors='replace')
    return rows

def child_rows(text):
    from pathlib import Path
    refs=re.findall(r'^COMMAND_CENSUS: (\S+) ([0-9a-f]{64})$',text,re.M)
    if len(refs)!=1:return None
    path,digest=refs[0];raw=Path(path+'.seal.json').read_bytes()
    if hashlib.sha256(raw).hexdigest()!=digest:return None
    meta=json.loads(raw);rows=read_rows(path)
    terminal=re.findall(r'^GATE EXIT CODE: ([01])$',text,re.M)
    if (not rows or meta.get('complete') is not True or meta.get('census_sha256')!=hashlib.sha256(Path(path).read_bytes()).hexdigest() or
        len(meta.get('inventory',[]))!=len(rows) or len(meta.get('results',[]))!=len(rows) or not terminal or int(terminal[-1])!=meta.get('exit_code')):return None
    for index,(row,result) in enumerate(zip(rows,meta['results'])):
        if result.get('index')!=index or result.get('command')!=row['command'] or result.get('exit_code')!=row['exit_code'] or result.get('output_sha256')!=row['output_sha256']:return None
    return rows

def terminal_rows(log):
    from pathlib import Path
    path=Path(str(log)+'.commands.jsonl')
    if not path.is_file():return child_rows(Path(log).read_text())
    seal=json.loads(Path(str(log)+'.commands.seal.json').read_text())
    if seal.get('log_sha256')!=hashlib.sha256(Path(log).read_bytes()).hexdigest() or seal.get('census_sha256')!=hashlib.sha256(path.read_bytes()).hexdigest():return None
    result=[]
    for row in read_rows(path) or []:
        if re.search(r'^COMMAND_CENSUS:',row['output'],re.M):
            children=child_rows(row['output'])
            if not children or (row['exit_code'] and not any(r.get('exit_code') for r in children)):return None
            result.extend(children)
        else:result.append(row)
    return result or None
