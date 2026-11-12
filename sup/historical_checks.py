"""Effective required-check contract frozen in a published exact-head receipt."""
from required_checks import context,valid
import re

def contract(pr,sid,required,task):
    row=dict(version=1,pr=pr['number'],head=pr['head']['sha'],slice_id=sid,required=required,task_required_contexts=task)
    verify(row,pr,sid);return row

def verify(row,pr,sid):
    if (not isinstance(row,dict) or row.get('version')!=1 or type(row.get('pr')) is not int or row.get('pr')!=pr['number'] or row.get('head')!=pr['head']['sha'] or row.get('slice_id')!=sid or
        not isinstance(row.get('head'),str) or not re.fullmatch('[0-9a-f]{40}',row['head']) or not valid(row.get('required')) or not isinstance(row.get('task_required_contexts'),list) or
        not all(isinstance(x,str) and x for x in row['task_required_contexts'])):raise ValueError('historical CI contract differs/missing')
    names=[context(x) for x in row['required']]
    if not all(names) or len(names)!=len(set(names)):raise ValueError('historical CI context malformed/duplicate')
    return row['required']
