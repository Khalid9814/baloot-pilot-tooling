"""Actual notification adapters; receipt bytes, never wrapper exit0, confirm."""
import json
import os
import re
import shlex
import subprocess
from .notification_delivery import read,save,sha
from .notification_paths import pilot_root,state_root


class Adapter:
    def __init__(self,pilot,channel):self.pilot=pilot_root(pilot);self.state=state_root(self.pilot);self.channel=channel

    def prepare(self,event):
        if self.channel=='telegram':
            if os.environ.get('BALOOT_NOTIFY','0')!='1':return dict(status='disabled',reason='optional Telegram not enabled')
            raw=read(self.pilot/'baloot.sh').decode();match=re.search(r'^tg\(\)\s*\{.*?\n\}',raw,re.M|re.S)
            if not match:return dict(status='waiting',reason='qualified Telegram sender unavailable')
            config=re.search(r'\blocal f=([^\n]+)',match[0])
            if not config:return dict(status='waiting',reason='Telegram configuration reference unavailable')
            fields=shlex.split(config[1])
            if len(fields)!=1:return dict(status='waiting',reason='Telegram configuration reference ambiguous')
            if not os.access(fields[0],os.R_OK):return dict(status='disabled',reason='optional Telegram configuration unreadable')
            if len(('Baloot: '+event['message']).encode('utf-16-le'))//2>4096:return dict(status='waiting',reason='Telegram message exceeds existing channel bound')
        else:
            state=self.state
            try:session=read(state/'supervisor-session').decode().strip()
            except OSError:session=''
            if not session:return dict(status='waiting',reason='supervisor session missing')
            if not re.fullmatch(r'([1-9]|1[0-9]|20)',os.environ.get('WAKE_TIMEOUT','20')):
                return dict(status='waiting',reason='invalid wake deadline')
        return dict(status='ready')

    def send(self,event,record,directory):
        attempt=directory/record['attempt'];attempt.mkdir(mode=0o700,exist_ok=True)
        if self.channel=='wake':
            command=['bash',str(self.pilot/'sup/wake-supervisor.sh'),'crit-'+event['id'],event['message'],
                '--receipt',str(attempt/'terminal.json'),'--attempt',record['attempt']]
        else:
            raw=read(self.pilot/'baloot.sh').decode();sender=re.search(r'^tg\(\)\s*\{.*?\n\}',raw,re.M|re.S)[0]
            # Execute the same source/credential/disabled policy as tg(). Never
            # persist argv or stderr: the curl URL contains the bot credential.
            capture=r'''umask 077
if declare -F curl >/dev/null; then
 eval "$(declare -f curl | sed '1s/^curl /notification_original_curl /')"
else notification_original_curl() { command curl "$@"; }
fi
curl() {
 local arg rc
 for arg in "$@"; do case "$arg" in chat_id=*) printf '%s' "${arg#chat_id=}" > "$2/chat" ;; esac; done
 notification_original_curl "$@" | head -c 65537 > "$2/response.tmp"; rc=${PIPESTATUS[0]}
 mv "$2/response.tmp" "$2/response"
 cat "$2/response"; return "$rc"
}
'''
            # The nested function has its own positional arguments; bind only
            # the owned output directory outside it, never a credential value.
            capture=capture.replace('"$2/', '"$NOTIFICATION_ATTEMPT/')
            command=['bash','-c','NOTIFICATION_ATTEMPT=$2\n'+capture+sender+'\ntg "$1"','notification',event['message'],str(attempt)]
        try:subprocess.run(command,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=22)
        except (OSError,subprocess.TimeoutExpired):pass  # unknown, never a resend token

    def reconcile(self,event,record,directory):
        attempt=directory/record['attempt'];message_hash=event['message_sha256']
        if self.channel=='wake':
            receipt=attempt/'terminal.json'
            try:value=json.loads(read(receipt))
            except (OSError,ValueError):value={}
            if not isinstance(value,dict):value={}
            key='crit-'+event['id']
            if (value.get('attempt')==record['attempt'] and value.get('key')==key and
                    value.get('message_sha256')==message_hash and value.get('status')=='success'):
                return dict(status='confirmed',receipt='actual-wake-terminal',completed_at=value.get('completed_at'))
            stamp=self.state/'wake'/key
            try:
                if read(stamp).decode().strip()==message_hash and stamp.stat().st_mtime>=record['started']:
                    return dict(status='confirmed',receipt='actual-wake-success-stamp')
            except (OSError,ValueError):pass
            return None  # client failure/timeout may follow remote acceptance
        path=attempt/'response'
        if not path.exists():path=attempt/'response.tmp'
        try:
            captured=read(path)
            if len(captured)>65536:return None
            raw=captured.decode();body,sep,status=raw.rpartition('\n');value=json.loads(body)
            target_bytes=read(attempt/'chat');target=target_bytes.decode()
        except (OSError,ValueError):return None
        if not sep or not re.fullmatch('[0-9]{3}',status) or not isinstance(value,dict):return None
        identity=dict(event=event['id'],channel='telegram',attempt=record['attempt'],message_sha256=message_hash,
            response_sha256=sha(captured),target_sha256=sha(target_bytes))
        terminal=attempt/'terminal.json'
        if terminal.exists():
            try:cached=json.loads(read(terminal))
            except (OSError,ValueError):return None
            return cached if isinstance(cached,dict) and all(cached.get(k)==v for k,v in identity.items()) and cached.get('status') in ('confirmed','rejected') else None
        code=int(status);result=value.get('result')
        if (200<=code<300 and value.get('ok') is True and isinstance(result,dict) and
                type(result.get('message_id')) is int and result['message_id']>0 and
                result.get('text')=='Baloot: '+event['message'] and isinstance(result.get('chat'),dict)):
            chat=result['chat']
            if type(chat.get('id')) is not int or chat['id']==0:return None
            matching=(str(chat.get('id'))==target if re.fullmatch('-?[0-9]+',target)
                else target.startswith('@') and str(chat.get('username','')).lower()==target[1:].lower())
            if matching:
                receipt=dict(identity,status='confirmed',message_id=result['message_id'],chat_id=chat.get('id'))
                save(terminal,receipt);return receipt
        if (400<=code<500 and value.get('ok') is False and type(value.get('error_code')) is int and
                value['error_code']==code and isinstance(value.get('description'),str) and value['description'] and 'result' not in value):
            parameters=value.get('parameters',{})
            if not isinstance(parameters,dict):return None
            delay=parameters.get('retry_after',60)
            delay=delay if type(delay) is int and delay>0 else 60
            received=max(record['started'],path.stat().st_mtime)
            receipt=dict(identity,status='rejected',retryable=True,response_received_at=received,
                retry_at=received+max(60,delay),http_status=code)
            save(terminal,receipt);return receipt
        return None
