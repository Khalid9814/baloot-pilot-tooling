"""Compact immutable Task references retain the complete canonical code profile.

Profile bytes live only in protected central custody, never in a worker import
or a large environment/argv string. A digest is an index, not launch authority:
require() still verifies the full saved profile against the actual producer.
"""
import hashlib
import json
import re
from . import records,source_profile

SCHEMA='task-source-profile-reference/v1'
LIMIT=2*1024*1024


def _digest(profile):
    if (not isinstance(profile,dict) or set(profile)!={'schema','files','modes','types','digest'} or
            profile['schema']!=source_profile.SCHEMA):
        raise ValueError('complete source profile object required')
    body={k:v for k,v in profile.items() if k!='digest'}
    raw=json.dumps(body,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()
    if len(raw)>LIMIT or profile['digest']!=hashlib.sha256(raw).hexdigest():
        raise ValueError('complete source profile digest differs')
    return profile['digest']


def path(state,key):
    if not isinstance(key,str) or re.fullmatch('[0-9a-f]{64}',key) is None:
        raise ValueError('exact canonical source profile digest required')
    return records.member(state,'.task-close/source-profiles/'+key+'.json')


def retain(state,profile):
    key=_digest(profile);target=path(state,key);current=records.load(target)
    if current is not None and current!=profile:raise ValueError('immutable retained source profile conflict')
    if current is None:records.save(target,profile)
    return dict(schema=SCHEMA,digest=key)


def capture(state):
    return retain(state,source_profile.capture())


def load(state,row):
    value=row.get('source_profile_ref') if isinstance(row,dict) else None
    if (not isinstance(value,dict) or set(value)!={'schema','digest'} or value['schema']!=SCHEMA or
            'source_profile' in row):
        raise ValueError('immutable Task source profile reference required')
    profile=records.load(path(state,value['digest']))
    if profile is None or _digest(profile)!=value['digest']:
        raise ValueError('retained complete Task source profile unavailable')
    return profile


def require(state,row):
    profile=load(state,row)
    return source_profile.require(dict(row,source_profile=profile))
