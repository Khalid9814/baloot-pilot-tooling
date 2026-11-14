"""Plan chooser observations; explicit call-time context preserves public dependency seams."""


def sh(_module_context, /, cmd):
    remaining = _module_context['external_deadline']-_module_context['time'].monotonic()
    if remaining <= 0:
        raise TimeoutError('watchdog external observation budget exhausted; local detectors continue')
    result = _module_context['subprocess'].run('set -o pipefail; '+cmd, shell=True, executable='/bin/bash',
                            capture_output=True, text=True, timeout=min(10, remaining))
    if result.returncode:
        raise RuntimeError('external observation/action failed rc='+str(result.returncode)+': '+result.stderr.strip()[:160])
    return result.stdout.strip()


def gh_status(_module_context, /):
    remaining = _module_context['external_deadline']-_module_context['time'].monotonic()
    if remaining <= 0:
        raise TimeoutError('watchdog external observation budget exhausted; local detectors continue')
    result = _module_context['subprocess'].run(['bash', _module_context['A'] + '/sup/gh-status.sh'], capture_output=True, text=True, timeout=min(15, remaining))
    if result.returncode not in (0, 1):
        raise RuntimeError('gh-status failed rc='+str(result.returncode)+': '+result.stderr.strip()[:160])
    return result.stdout.strip()


def gh_rows(_module_context, /, cmd, limit):
    rows = _module_context['json'].loads(_module_context['sh'](cmd))
    if (not isinstance(rows, list) or len(rows) >= limit or
            any(not isinstance(row, dict) or type(row.get('number')) is not int or
                not isinstance(row.get('labels'), list) or
                any(not isinstance(label, dict) or not isinstance(label.get('name'), str)
                    for label in row['labels']) for row in rows)):
        raise ValueError('GitHub PR observation malformed or truncated')
    return rows


def tail_lines(_module_context, /, path, limit, max_bytes):
    """Bound disk IO as well as retained memory; histories are observations only."""
    with open(path, 'rb') as source:
        size = source.seek(0, _module_context['os'].SEEK_END)
        offset = max(0, size-max_bytes)
        source.seek(offset)
        data = source.read(max_bytes)
    rows = data.decode('utf-8', errors='replace').splitlines(keepends=True)
    if offset and rows:
        rows.pop(0)  # the first line may have been cut mid-record
    return rows[-limit:]
