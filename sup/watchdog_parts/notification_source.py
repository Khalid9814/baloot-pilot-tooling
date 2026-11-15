"""Typed owned messages and identity-bound derived views; no newline stripping."""
import hashlib
import json
import re

MAGIC='@baloot-notification-v1 '
VIEW_MAGIC='@baloot-notification-view-v1 '


def frame(prefix,message,events=None):
    if not isinstance(message,str):raise ValueError('notification message is not text')
    row=dict(message=message,sha256=hashlib.sha256(message.encode()).hexdigest())
    if events is not None:row['events']=events
    return (prefix+json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n').encode()


def encode_message(message):return frame(MAGIC,message)
def encode_source(messages):return b''.join(encode_message(message) for message in messages)
def encode_projection(message,events):return frame(VIEW_MAGIC,message,events)


def records(raw,limit,view):
    if raw and not raw.endswith(b'\n') or b'\0' in raw or b'\r' in raw:
        raise ValueError('partial/noncanonical notification line retained')
    rows=raw.decode('utf-8').split('\n')[:-1];result=[]
    if limit is not None and len(rows)>limit:raise ValueError('notification batch bounds differ')
    for row in rows:
        events=None
        if row.startswith(VIEW_MAGIC):
            if not view:raise ValueError('derived notification view is not producer authority')
            value=json.loads(row[len(VIEW_MAGIC):]);expected={'message','sha256','events'}
            if not isinstance(value,dict):raise ValueError('notification view identity differs')
            events=value.get('events')
            if (not isinstance(events,list) or not events or len(events)>256 or
                    any(not isinstance(e,str) or not re.fullmatch('[0-9a-f]{64}',e) for e in events) or len(set(events))!=len(events)):
                raise ValueError('notification view event identity differs')
        elif row.startswith(MAGIC):value=json.loads(row[len(MAGIC):]);expected={'message','sha256'}
        elif row.startswith('@baloot-notification'):raise ValueError('unsupported notification frame retained')
        else:value=dict(message=row,sha256=hashlib.sha256(row.encode()).hexdigest());expected={'message','sha256'}
        if (not isinstance(value,dict) or set(value)!=expected or not isinstance(value['message'],str) or
                hashlib.sha256(value['message'].encode()).hexdigest()!=value['sha256']):
            raise ValueError('notification frame identity differs')
        message=value['message']
        if not message or '\0' in message or len(message.encode())>16384:raise ValueError('notification batch bounds differ')
        result.append(dict(message=message,events=events))
    return result


def decode_source(raw,*,limit=256):return [r['message'] for r in records(raw,limit,False)]
def decode_projection(raw):return records(raw,None,True)
