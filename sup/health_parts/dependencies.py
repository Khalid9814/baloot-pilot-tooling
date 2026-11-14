"""Plan chooser dependencies; explicit call-time context preserves public dependency seams."""


def expected_deps(_module_context, /):
    """Read the authoritative inventory, not another independently maintained list."""
    from host_prerequisites import TOOLS
    return set(TOOLS)


def parse_deps(_module_context, /, text):
    """Parse unique tool observations; malformed or duplicate lines are errors."""
    out = {}
    for ln in text.splitlines():
        if not ln.strip() or ln.lstrip().startswith('#'):continue
        m = _module_context['re'].fullmatch(r"([A-Za-z0-9._-]+) (present|missing)", ln.strip())
        if not m or m[1] in out:raise ValueError('invalid/duplicate host dependency observation')
        out[m[1]]=m[2]
    return out


def deps_alerts(_module_context, /, local_text, remote_text, remote_age_s):
    try:
        loc,rem=_module_context['parse_deps'](local_text),_module_context['parse_deps'](remote_text or '')
        expected=_module_context['expected_deps']()
    except (ValueError,OSError) as exc:
        return {'host-deps':('CRIT',str(exc))}
    problems=[]
    if set(loc)!=expected:
        problems.append('incomplete khalidWorks inventory: missing '+', '.join(sorted(expected-set(loc)))+
                        '; unexpected '+', '.join(sorted(set(loc)-expected)))
    missing=sorted(t for t,v in loc.items() if v=='missing')
    if missing:problems.append('required tool(s) missing on khalidWorks: '+', '.join(missing))
    if not rem:
        problems.append('sknana host dependency list missing; parity unknown')
        return {'host-deps':('CRIT' if missing or set(loc)!=expected else 'WARN','; '.join(problems))}
    if set(rem)!=expected:
        problems.append('incomplete sknana inventory: missing '+', '.join(sorted(expected-set(rem)))+
                        '; unexpected '+', '.join(sorted(set(rem)-expected)))
    diff=sorted(t for t in set(loc)|set(rem) if loc.get(t)!=rem.get(t))
    if diff:problems.append('host dependency parity broken: '+', '.join(
        f"{t} kW={loc.get(t,'unknown')} sknana={rem.get(t,'unknown')}" for t in diff))
    # Legacy status rows remain readable during rollout; structured reports
    # carry actual resolved paths and versions and are checked when published.
    from host_prerequisites import compatible
    for host,text in [('khalidWorks',local_text),('sknana',remote_text or '')]:
        records=_module_context['re'].findall(r'^# HOST-DEPS: (.+)$',text,_module_context['re'].M)
        if not records:problems.append(host+' structured dependency inventory missing')
        if records:
            try:
                report=_module_context['json'].loads(records[0])
                if len(records)!=1 or report.get('version')!=1 or set(report['tools'])!=expected:raise ValueError('inventory shape')
                for name,row in report['tools'].items():
                    if not isinstance(row,dict) or not row.get('path') or not compatible(name,row.get('version','')) or row.get('compatible') is not True or row.get('status')!=(loc if host=='khalidWorks' else rem).get(name):problems.append(host+' incompatible '+name)
            except (ValueError,KeyError,TypeError):problems.append(host+' malformed structured dependency inventory')
    if problems:return {'host-deps':('CRIT','; '.join(problems))}
    if remote_age_s is not None and remote_age_s>_module_context['SKNANA_STALE_S']:
        return {'host-deps':('WARN',f'sknana host dependency list is {remote_age_s//60:.0f} min old; parity unverified')}
    return {}
