#!/usr/bin/env python3
"""Durable Telegram owner-question outbox/poller. Transport is injectable for tests."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys
import time
import urllib.error
import urllib.request

from owner_record import atomic, locked, record, safe_fields, syncdir
from owner_channel import state_root, callback_answers

CONFIG = Path('/home/khalid/.config/baloot-autopilot/telegram.env')
TASKS = Path('/home/khalid/work/codex-tasks')


class Refused(ValueError): pass


class HTTPFailure(Exception):
    def __init__(self, status, retry_after=0):
        self.status = status
        self.retry_after = retry_after
        super().__init__('Telegram HTTP '+str(status))


def config(path):
    """No shell evaluation, redirects, symlinks, or diagnostics containing secrets."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'r') as f:
            st = os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or stat.S_IMODE(st.st_mode) != 0o600 or st.st_uid != os.getuid():
                raise Refused('config must be a regular mode 600 file owned by the service user')
            values = {}
            for line in f:
                line = line.strip()
                if not line or line.startswith('#'): continue
                key, sep, value = line.partition('=')
                if not sep or key not in ('TELEGRAM_BOT_TOKEN', 'TELEGRAM_CHAT_ID') or key in values:
                    raise Refused('invalid Telegram config fields')
                if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'": value = value[1:-1]
                values[key] = value
            token = values['TELEGRAM_BOT_TOKEN']; chat = values['TELEGRAM_CHAT_ID']
            if not re.fullmatch(r'[A-Za-z0-9_:-]+', token) or not re.fullmatch(r'[1-9][0-9]*', chat):
                raise Refused('invalid Telegram token or private owner id')
            return token, int(chat)
    except (OSError, KeyError, UnicodeError) as e:
        raise Refused('Telegram config unavailable or invalid') from None


class RawUpdate(dict):
    def __init__(self, data, raw):
        super().__init__(data); self.raw = raw


def raw_updates(raw):
    """Preserve each exact JSON object substring from the getUpdates response."""
    text = raw.decode('utf-8'); decoder = json.JSONDecoder()
    i = text.index('{')+1
    def space(n):
        while n < len(text) and text[n].isspace(): n += 1
        return n
    while True:
        i = space(i)
        key, i = decoder.raw_decode(text, i)
        i = space(i)
        if text[i] != ':': raise Refused('invalid updates envelope')
        i = space(i+1)
        if key == 'result':
            if text[i] != '[': raise Refused('invalid updates result')
            result = []; i = space(i+1)
            while text[i] != ']':
                start = i; value, i = decoder.raw_decode(text, i)
                result.append(RawUpdate(value, text[start:i].encode('utf-8')))
                i = space(i)
                if text[i] != ',': break
                i = space(i+1)
            return result
        _, i = decoder.raw_decode(text, i)
        i = space(i)
        if text[i] != ',': raise Refused('missing updates result')
        i += 1


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs): return None


class Transport:
    def __init__(self, token):
        self.token = token
        self.opener = urllib.request.build_opener(NoRedirect())

    def __call__(self, method, payload):
        # URLs and underlying urllib exception strings are never emitted.
        request = urllib.request.Request('https://api.telegram.org/bot'+self.token+'/'+method,
            data=json.dumps(payload, ensure_ascii=False).encode(), headers={'Content-Type': 'application/json'})
        try:
            with self.opener.open(request, timeout=40) as r: raw = r.read()
        except urllib.error.HTTPError as e:
            delay = 0
            try: delay = json.loads(e.read()).get('parameters', {}).get('retry_after', 0)
            except (ValueError, OSError): pass
            raise HTTPFailure(e.code, delay) from None
        except (OSError, urllib.error.URLError):
            raise Refused('Telegram transport outcome unknown') from None
        result = json.loads(raw)
        if result.get('ok') is not True:
            raise HTTPFailure(result.get('error_code', 400), result.get('parameters', {}).get('retry_after', 0))
        return raw_updates(raw) if method == 'getUpdates' else result['result']


def set_mode(state, mode, owner):
    """Explicit operator action; first switch permanently pins the existing prefix."""
    if mode not in ('both', 'telegram-only'): raise Refused('invalid owner approval mode')
    root = state_root(state); root.mkdir(parents=True, exist_ok=True)
    with locked(root/'.owner-telegram.lock'):
        if mode == 'telegram-only':
            owner.blocks()  # verify before pinning anything
            from plan_owner import CHAIN
            rows = CHAIN.decode(owner.chain())
            boundary = root/'owner-approval-cutover.json'
            if boundary.is_symlink(): raise Refused('symlinked mode cutover')
            if not boundary.exists():
                atomic(boundary, json.dumps(dict(rows=len(rows), head=rows[-1][3])).encode())
        atomic(root/'owner-approval-mode', (mode+'\n').encode())


class Bridge:
    def __init__(self, state, ledger, chain, plan, config_path=CONFIG, transport=None, sleep=time.sleep):
        self.state = Path(state); self.ledger = Path(ledger); self.chain = Path(chain); self.plan = Path(plan)
        self.config_path = Path(config_path); self.injected_transport = transport; self.sleep = sleep
        self.store = self.state/'owner-telegram-state.json'
        if self.state.is_symlink(): raise Refused('symlinked owner Telegram state')
        self.state.mkdir(parents=True, exist_ok=True)

    def audit(self, event, **fields):
        # Deliberately omit raw exceptions, request/response bodies, URLs and config values.
        path = self.state/'owner-telegram.audit.jsonl'
        fd = os.open(path, os.O_APPEND | os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'a') as f:
            f.write(json.dumps(dict(event=event, **fields), sort_keys=True)+'\n'); f.flush(); os.fsync(f.fileno())

    def connect(self):
        try: token, self.chat = config(self.config_path)
        except Refused:
            self.audit('refused', reason='config'); raise
        self.transport = self.injected_transport if self.injected_transport is not None else Transport(token)

    def load(self):
        if self.store.is_symlink(): raise Refused('symlinked owner Telegram state')
        return json.loads(self.store.read_bytes()) if self.store.exists() else dict(offset=0, questions={})

    def save(self, data): atomic(self.store, json.dumps(data, ensure_ascii=False, sort_keys=True).encode())

    def call(self, method, payload):
        for attempt in range(4):
            try: return self.transport(method, payload)
            except HTTPFailure as e:
                transient = e.status == 429 or 500 <= e.status <= 599
                self.audit('http-failure', method=method, status=e.status)
                if not transient or attempt == 3: raise Refused('Telegram HTTP request refused') from None
                delay = e.retry_after if type(e.retry_after) in (int, float) and e.retry_after > 0 else 2**attempt
                # Respect retry_after without one uninterruptible long sleep.
                while delay > 0:
                    chunk = min(30, delay); self.sleep(chunk); delay -= chunk
            except Exception:
                self.audit('transport-failure', method=method)
                raise Refused('Telegram transport outcome unknown') from None

    def ask(self, key, question):
        safe_fields(key, question, 'اعتمد')
        if len(question.encode('utf-16-le'))//2 > 3900: raise Refused('question too long for Telegram and receipt')
        self.connect()
        with locked(self.state/'.owner-telegram.lock'):
            data = self.load()
            qid = hashlib.sha256(key.encode()).hexdigest()
            qhash = hashlib.sha256(question.encode()).hexdigest()
            q = data['questions'].get(qid)
            if q:
                if q['key'] != key or q['question_sha256'] != qhash or q['question'] != question:
                    raise Refused('question id already binds different exact bytes; use a fresh key')
                if q['status'] in ('sent', 'recording', 'answered'): return q
                raise Refused('delivery blocked after failed/uncertain attempt; operator reconciliation required')
            q = dict(id=qid, key=key, question=question, question_sha256=qhash,
                     nonce=secrets.token_hex(16), chat_id=self.chat, status='sending')
            data['questions'][qid] = q; self.save(data)  # durable intent BEFORE sending
            try:
                response = self.call('sendMessage', dict(chat_id=self.chat, text=question,
                    reply_markup=dict(inline_keyboard=[[dict(text=({'A':'A (Codex)', 'B':'B (Claude)'}.get(code, text)),
                        callback_data='ot:'+q['nonce']+':'+code) for code, text in callback_answers(question).items()]])))
                if (type(response.get('message_id')) is not int or response['message_id'] <= 0 or
                    response.get('chat', {}).get('id') != self.chat or response.get('text') != question):
                    raise Refused('unexpected sent message identity/bytes')
            except Exception:
                q['status'] = 'uncertain'; self.save(data)
                self.audit('refused', reason='delivery-uncertain', question_id=qid)
                raise Refused('delivery failed/uncertain; automatic resend disabled') from None
            q.update(status='sent', message_id=response['message_id']); self.save(data)
            self.audit('sent', question_id=qid, message_id=q['message_id'])
            return q

    def archive(self, uid, raw):
        root = self.state/'owner-telegram'
        if root.is_symlink(): raise Refused('symlinked Telegram archive')
        root.mkdir(mode=0o700, exist_ok=True)
        path = root/(str(uid)+'.json')
        try: fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            if path.is_symlink() or path.read_bytes() != raw or stat.S_IMODE(path.stat().st_mode) != 0o600:
                raise Refused('Telegram archive collision')
            return
        with os.fdopen(fd, 'wb') as f: f.write(raw); f.flush(); os.fsync(f.fileno())
        syncdir(root)

    def finish(self, data, q):
        pending = q['pending']; raw = pending['raw'].encode('utf-8'); uid = pending['update_id']
        self.archive(uid, raw)
        marker = (f"TELEGRAM update_id={uid} message_id={q['message_id']} from={q['chat_id']} "
                  f"raw_sha256={hashlib.sha256(raw).hexdigest()} question_sha256={q['question_sha256']}")
        receipt = record(self.ledger, self.chain, self.plan, q['key'], q['question'], pending['answer'], marker)
        q.update(status='answered', receipt=receipt, notification_pending=True)
        self.save(data)
        self.audit('recorded', update_id=uid, line=receipt['line'])
        self.notify(data, q)

    def notify(self, data, q):
        pending = q['pending']
        text = f"{q['question']}\n\nسُجّل: {pending['answer']}\nledger line {q['receipt']['line']}"
        # The ledger is already durable. Notification failure never rolls it back.
        failed = False
        for method, payload in [
            ('answerCallbackQuery', dict(callback_query_id=pending['callback_id'], text=f"سُجّل: {pending['answer']}")),
            ('editMessageText', dict(chat_id=q['chat_id'], message_id=q['message_id'], text=text,
                                     reply_markup=dict(inline_keyboard=[])))]:
            try: self.call(method, payload)
            except Refused:
                failed = True; self.audit('notification-failed', method=method, update_id=pending['update_id'])
        q['notification_pending'] = failed; self.save(data)

    def poll_once(self):
        self.connect()
        with locked(self.state/'.owner-telegram.lock'):
            data = self.load()
            for q in data['questions'].values():
                if q['status'] == 'recording': self.finish(data, q)
                elif q.get('notification_pending'): self.notify(data, q)
            updates = self.call('getUpdates', dict(offset=data['offset'], timeout=25,
                                allowed_updates=['callback_query', 'message']))
            for update in updates:
                uid = update.get('update_id')
                if type(uid) is not int or uid < 0:
                    self.audit('refused', reason='invalid-update-id'); continue
                if uid < data['offset']:
                    self.audit('refused', reason='replay', update_id=uid); continue
                try:
                    c = update['callback_query']; message = c['message']
                    match = re.fullmatch(r'ot:([0-9a-f]{32}):([arAB])', c['data'])
                    if not match: raise Refused('nonce')
                    matches = [q for q in data['questions'].values() if q['nonce'] == match[1]]
                    if len(matches) != 1: raise Refused('nonce')
                    q = matches[0]
                    if match[2] not in callback_answers(q['question']): raise Refused('answer-contract')
                    if (type(c['from']['id']) is not int or c['from']['id'] != self.chat or
                        type(message['chat']['id']) is not int or message['chat']['id'] != self.chat or q['chat_id'] != self.chat):
                        raise Refused('owner-or-chat')
                    if q['status'] != 'sent': raise Refused('already-answered-or-not-sent')
                    if type(message['message_id']) is not int or message['message_id'] != q['message_id']: raise Refused('message-id')
                    if hashlib.sha256(q['question'].encode()).hexdigest() != q['question_sha256'] or message.get('text') != q['question']:
                        raise Refused('question-bytes')
                    if not isinstance(c['id'], str) or not c['id']: raise Refused('callback-id')
                except (KeyError, TypeError, ValueError):
                    self.audit('refused', reason='callback-validation', update_id=uid)
                else:
                    raw = getattr(update, 'raw', json.dumps(update, ensure_ascii=False, separators=(',', ':')).encode())
                    q['pending'] = dict(raw=raw.decode('utf-8'), update_id=uid,
                                        callback_id=c['id'], answer=callback_answers(q['question'])[match[2]])
                    q['status'] = 'recording'; self.save(data)
                    self.finish(data, q)
                data['offset'] = uid+1; self.save(data)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--state', type=Path, default=state_root())
    p.add_argument('--ledger', type=Path, default=TASKS/'claude-ledger.md')
    p.add_argument('--chain', type=Path, default=TASKS/'owner-answers.chain.tsv')
    p.add_argument('--plan', type=Path, default=TASKS/'master-plan-v53.json')
    p.add_argument('--config', type=Path, default=CONFIG)
    sub = p.add_subparsers(dest='command', required=True)
    ask = sub.add_parser('ask'); ask.add_argument('key'); ask.add_argument('question')
    poll = sub.add_parser('poll'); poll.add_argument('--once', action='store_true')
    mode = sub.add_parser('mode'); mode.add_argument('value', choices=['both', 'telegram-only'])
    a = p.parse_args()
    bridge = Bridge(a.state, a.ledger, a.chain, a.plan, a.config)
    try:
        if a.command == 'ask':
            q = bridge.ask(a.key, a.question)
            print(json.dumps(dict(question_id=q['id'], message_id=q['message_id']), sort_keys=True))
        elif a.command == 'mode':
            from plan_owner import Owner
            owner = Owner(json.loads(a.plan.read_text()) if a.plan.exists() else {},
                          lambda: a.ledger.read_text(), lambda: a.chain.read_text(), state=a.state)
            set_mode(a.state, a.value, owner)
        else:
            while True:
                try: bridge.poll_once()
                except (OSError, ValueError, KeyError, TypeError):
                    bridge.audit('refused', reason='poll-cycle')
                    if a.once: raise
                    time.sleep(5)
                if a.once: break
    except (OSError, ValueError, KeyError, TypeError):
        # Never print a urllib exception, URL, token or configuration contents.
        bridge.audit('refused', reason='command')
        print('owner Telegram command refused; see protected audit log', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__': sys.exit(main())
