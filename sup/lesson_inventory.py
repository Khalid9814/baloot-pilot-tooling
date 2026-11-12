"""Canonical lessons with explicit indented continuations; historical 56 absent."""
import re

def body(text):
    if not isinstance(text,str):raise ValueError('lesson text required')
    substantive=re.sub(r'\s*\(\d{4}-\d{2}-\d{2}\)\s*$','',text).strip()
    if len(substantive)<40 or not any(c.isalpha() for c in substantive):
        raise ValueError('lesson text too short or without a textual body; refusing')
    return text

def encoded_lesson(text):
    body(text)
    # Every body line after the first is explicitly indented, including a
    # number which would otherwise look like a new top-level record.
    return '\n'.join(('    '+ln if i else ln) for i,ln in enumerate(text.splitlines()))

def inventory(text,validate_bodies=True):
    rows=[];current=None;top=0
    for line in text.splitlines():
        match=re.match(r'^(\d+)\.(?:\s+|$)(.*)$',line)
        if match:
            number=int(match[1])
            if number<=top:raise ValueError('lesson inventory has duplicate/out-of-order numbers')
            top=number;current=[number,[match[2]]];rows.append(current)
        elif current is not None:current[1].append(line)
    if not rows:raise ValueError('nonempty lesson inventory required')
    result=[(n,'\n'.join(lines).strip()) for n,lines in rows]
    if validate_bodies:
        for _,text in result:body(text)
    return result
