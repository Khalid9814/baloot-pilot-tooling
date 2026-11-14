"""Complete assertion identities using the pilot's qualified TAP census."""
import json,re
from collections import Counter
import yaml

def tap_failures(text):
    lines = text.splitlines()
    if not lines or lines[0] != 'TAP version 13':
        return None
    parents, failed, results = {}, [], 0
    i = 1
    while i < len(lines):
        line = lines[i]
        sub = re.fullmatch(r'( *)# Subtest: (.+)', line)
        if sub:
            depth = len(sub[1])
            parents = {k:v for k,v in parents.items() if k < depth}
            parents[depth] = sub[2]
        result = re.fullmatch(r'( *)(not ok|ok) (\d+) - (.+)', line)
        if result:
            results += 1
            depth = len(result[1])
            if result[2] == 'not ok':
                if i+1 >= len(lines) or lines[i+1].strip() != '---':
                    return None
                j = i+2
                while j < len(lines) and lines[j].strip() != '...':
                    j += 1
                if j == len(lines):
                    return None
                diagnostic = yaml.safe_load('\n'.join(lines[i+2:j]))
                if not isinstance(diagnostic, dict) or diagnostic.get('failureType') not in ('testCodeFailure', 'subtestsFailed'):
                    return None
                if diagnostic.get('code') in ('ERR_MODULE_NOT_FOUND', 'MODULE_NOT_FOUND'):
                    return None
                # Timing, checkout path and runtime stack are execution details, not assertion identity.
                diagnostic = {k:v for k,v in diagnostic.items() if k not in ('duration_ms', 'location', 'stack')}
                name = [v for k,v in sorted(parents.items()) if k < depth] + [result[4]]
                failed.append((name, diagnostic))
                i = j
        elif re.search(r'^(?:Error|SyntaxError|ReferenceError|TypeError):|Bail out!|^\s*not ok ', line):
            return None
        i += 1
    text = '\n'.join(lines)
    def summary(key):
        values = re.findall(r'^# '+key+r' (\d+)$', text, re.M)
        return int(values[0]) if len(values) == 1 else None
    if (not failed or summary('fail') != sum(d.get('type') != 'suite' for _,d in failed)
            or summary('tests') is None or summary('suites') is None
            or summary('tests') + summary('suites') != results
            or summary('cancelled') != 0 or not re.search(r'^1\.\.\d+$', text, re.M)):
        return None
    # Aggregating parents report a changing count of failed children. Their
    # completeness is checked above; compare the fully qualified assertions.
    assertions=[]
    for name, diagnostic in failed:
        if diagnostic.get('failureType')=='subtestsFailed':
            if not any(len(child)>len(name) and child[:len(name)]==name for child,_ in failed):return None
        else:assertions.append(json.dumps([name,diagnostic],sort_keys=True))
    return Counter(assertions) or None
