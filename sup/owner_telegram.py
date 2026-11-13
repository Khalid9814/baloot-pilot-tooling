#!/usr/bin/env python3
"""Durable Telegram owner-question outbox/poller. Transport is injectable for tests."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import argparse
from concurrent.futures import ThreadPoolExecutor
import fcntl
import threading
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request

from owner_record import atomic, locked, record, safe_fields, syncdir
from owner_channel import state_root, callback_answers, question_message_matches, text_answer, TEXT_REPLY_HINT

CONFIG = Path('/home/khalid/.config/baloot-autopilot/telegram.env')
TASKS = Path('/home/khalid/work/codex-tasks')
SUP = Path(__file__).resolve().parent
REPO = 'Khalid9814/baloot-platform'


def pr_scope(question):
    match = re.fullmatch(r'Add to EXPECTED_FILES for Khalid9814/baloot-platform #([1-9][0-9]*): (.+)\?', question)
    if not match: return None
    try: paths = json.loads(match[2])
    except ValueError: return None
    if not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths): return None
    # Byte equality with the gate's canonical serializer is mandatory.
    if question != f'Add to EXPECTED_FILES for {REPO} #{match[1]}: {json.dumps(sorted(paths))}?': return None
    return dict(pr=int(match[1]), paths=paths)


def continue_grant(text):
    from owner_continuation import question
    match = re.fullmatch(r'Continue repairs for '+re.escape(REPO)+r' #([1-9][0-9]*) after checkpoint=([0-9]+) for ([1-9][0-9]*) additional rounds(?: incident sha256=([0-9a-f]{64}))?\?', text)
    if not match: return None
    pr, checkpoint, allowance = map(int, match.group(1, 2, 3))
    incident = match[4] or ''
    if text != question(REPO, pr, checkpoint, allowance, incident): return None
    return dict(pr=pr, checkpoint=checkpoint, allowance=allowance, incident_sha256=incident)


# Only canonical question bytes select an applier. Keys and typed replies do not.
APPLIERS = ((pr_scope, 'apply_scope'), (continue_grant, 'apply_continue'))


def arabic_explanation(question):
    """Presentation only: authority and ledger bytes always use the original."""
    fields = continue_grant(question)
    if fields:
        return (f"طلب متابعة إصلاح PR #{fields['pr']} بعد نقطة التوقف {fields['checkpoint']} "
                f"لمدة {fields['allowance']} جولات إضافية.\n"
                '«اعتمد» يسمح بهذه الجولات بعد التحقق؛ «لا» يرفض المتابعة ويبقي التوقف.')
    fields = pr_scope(question)
    if fields:
        return (f"طلب توسيع الملفات المسموح تعديلها في PR #{fields['pr']}:\n"+
                '\n'.join(fields['paths'])+'\n'
                '«اعتمد» يسمح بإضافة هذه الملفات ومتابعة الإصلاح بعد التحقق؛ «لا» يبقي النطاق والتوقف.')
    packet = re.fullmatch(r'Choose packet for ([A-Za-z0-9][A-Za-z0-9._-]*): A \(Codex\) or B \(Claude\)\?', question)
    if packet:
        return (f'اختر حزمة العمل للشريحة {packet[1]}: الزر A يختار Codex، والزر B يختار Claude. '
                'يُسجّل اختيارك للحزمة؛ هذا السؤال لا يحتوي زر اعتماد أو رفض.')
    merge = re.fullmatch(r'(?:Merge|تدمج) #([1-9][0-9]*) head=([0-9a-f]+)[?؟]', question)
    if merge:
        return (f'طلب موافقة على دمج PR #{merge[1]} عند النسخة {merge[2]}. '
                '«اعتمد» يسجل إذن الدمج لهذه النسخة مع بقاء فحوص الدمج؛ «لا» يسجل الرفض.')
    scope = re.fullmatch(r'Approve plan scope for ([A-Za-z0-9][A-Za-z0-9._-]*) EXPECTED_FILES: (.+)\?', question)
    if scope:
        try: paths = json.loads(scope[2])
        except ValueError: paths = None
        if isinstance(paths, list) and paths and all(isinstance(p, str) for p in paths):
            return (f'طلب اعتماد نطاق الخطة للشريحة {scope[1]} والملفات التالية:\n'+'\n'.join(paths)+
                    '\n«اعتمد» يسجل الموافقة على هذا النطاق بعد التحقق؛ «لا» يرفض توسيع النطاق.')
    answers = callback_answers(question)
    if answers:
        slice_id = re.fullmatch(r'([A-Za-z0-9][A-Za-z0-9._-]*) (?:approve|authorize action)\?', question)
        framing = f'طلب قرار للشريحة {slice_id[1]}.' if slice_id else 'طلب قرار بشأن الإجراء في السؤال الأصلي التالي.'
        return (framing+' «اعتمد» يسجل موافقتك على هذا الطلب '
                'فقط، ويخضع التطبيق للتحقق؛ «لا» يسجل الرفض ولا يمنح إذنًا بالتغيير.')
    slice_id = re.match(r'([A-Za-z0-9][A-Za-z0-9._-]*): ', question)
    framing = f'سؤال اتفاق للشريحة {slice_id[1]}.' if slice_id else 'سؤال يحتاج جوابًا نصيًا منك.'
    return (framing+' المطلوب توضيح إجابتك على السؤال الأصلي في الرسالة التالية، '
            'مع معيار نجاح قابل للقياس أو مصدر إن كان السؤال يطلب ذلك.\n'
            'استخدم «رد» على رسالة السؤال الأصلي التالية واكتب جوابك في سطر واحد؛ '
            'سيُحفظ حرفيًا ولا يُعد اعتمادًا لتغيير أو متابعة إصلاح.')


def result_message(q):
    """Never forward raw command diagnostics (including legacy outbox text)."""
    fields = continue_grant(q['question']) or pr_scope(q['question'])
    prefix = f"PR #{fields['pr']} — " if fields else ''
    application = q.get('application')
    if application == 'applied':
        return prefix+'تم تطبيق الاعتماد وإرساله للإصلاح.'
    if application == 'refused':
        return prefix+'تم استلام الرفض؛ لم يُطبّق أي تغيير.'
    if application == 'release-unrelated':
        return prefix+'تم حفظ اعتماد المتابعة؛ يوجد تصعيد جديد مستقل يحتاج مراجعة المشرف، ولم يُطبّق الاعتماد عليه.'
    if application == 'release-unconfirmed':
        return prefix+'تم حفظ اعتماد المتابعة؛ جارٍ التحقق من حالة التحرير دون إعادة تطبيقه.'
    if application == 'release-deferred':
        text = ('تم حفظ الاعتماد؛ بقي التحرير مؤجلاً بعد ثلاث محاولات والتصعيد مفتوح.'
                if q.get('release_attempts', 0) >= 3 else
                'تم تسجيل الاعتماد؛ أُجّل التحرير وسيُعاد التحقق قبل متابعة الإصلاح.')
    else:
        text = 'تم استلام الاعتماد لكن تعذّر تطبيقه؛ يلزم فحص المشرف.'
    # Only allowlisted numeric diagnostics cross the owner-message boundary.
    # Full reasons remain available locally for reconciliation and retry logic.
    reason = q.get('release_error') or q.get('application_message', '')
    labels = dict(exit_code='رمز الخروج', expected_revision='النسخة المطلوبة',
                  received_revision='النسخة المستلمة', expected_generation='جيل الشيفرة المطلوب')
    seen = set()
    for match in re.finditer(r'\b(exit_code)=([0-9]{1,3})\b|\b(expected_revision|received_revision|expected_generation)=([0-9a-f]{64})\b', reason):
        key, value = (match[1], match[2]) if match[1] else (match[3], match[4])
        if key in seen: continue
        seen.add(key)
        text += f'\n{labels[key]}: {value}'
    return prefix+text


class Refused(ValueError): pass


class ConsumptionPending(ValueError):
    """A durable consumption intent must be recovered before reporting a result."""


class ReleaseDeferred(Refused): pass


class HTTPFailure(Exception):
    def __init__(self, status, retry_after=0, description=''):
        self.status = status
        self.retry_after = retry_after
        # Classify only; never retain or log a raw server description.
        self.not_modified = status == 400 and isinstance(description, str) and description.lower().startswith(
            'bad request: message is not modified')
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
            error = {}
            try: error = json.loads(e.read())
            except (ValueError, OSError): pass
            raise HTTPFailure(e.code, error.get('parameters', {}).get('retry_after', 0), error.get('description', '')) from None
        except (OSError, urllib.error.URLError):
            raise Refused('Telegram transport outcome unknown') from None
        result = json.loads(raw)
        if result.get('ok') is not True:
            raise HTTPFailure(result.get('error_code', 400), result.get('parameters', {}).get('retry_after', 0), result.get('description', ''))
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
        self.operation = threading.local()
        self.executor = None
        self.futures = {}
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

    def save(self, data):
        target = getattr(self.operation, 'target', None)
        if target:
            # A worker owns exactly one row. Intake owns offsets/acks and ask()
            # owns new questions; merge against their latest durable snapshot.
            section, key = target
            with locked(self.state/'.owner-telegram.lock'):
                latest = self.load()
                latest.setdefault(section, {})[key] = data[section][key]
                latest['callback_acks'] = list(dict.fromkeys(
                    latest.get('callback_acks', [])+data.get('callback_acks', [])))
                atomic(self.store, json.dumps(latest, ensure_ascii=False, sort_keys=True).encode())
        else:
            atomic(self.store, json.dumps(data, ensure_ascii=False, sort_keys=True).encode())

    def call(self, method, payload, attempts=4):
        for attempt in range(attempts):
            try: return self.transport(method, payload)
            except HTTPFailure as e:
                if method == 'editMessageText' and e.not_modified:
                    self.audit('edit-already-current'); return True
                transient = e.status == 429 or 500 <= e.status <= 599
                self.audit('http-failure', method=method, status=e.status)
                if not transient or attempt == attempts-1: raise Refused('Telegram HTTP request refused') from None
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
        scope_incident = ''
        fields = pr_scope(question)
        if fields:
            from pr_lifecycle import scope_blocker
            # Read an exact snapshot for the question; binding is checked again
            # under the release mutex before any mutation. Delivery never waits
            # behind a release's readback or worker/claim locks.
            escalation = self.state/f"ESCALATE-{fields['pr']}"
            if escalation.is_file() and not escalation.is_symlink():
                raw = escalation.read_bytes()
                if scope_blocker(raw, fields['pr'], fields['paths']):
                    scope_incident = hashlib.sha256(raw).hexdigest()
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
            if scope_incident: q['scope_incident_sha256'] = scope_incident
            data['questions'][qid] = q; self.save(data)  # durable intent BEFORE sending
            try:
                # Same durable intent covers both sends. An uncertain explanation
                # or question send blocks automatic replay, as before.
                explanation = arabic_explanation(question)
                while explanation:
                    part = explanation.encode('utf-16-le')[:7800].decode('utf-16-le', errors='ignore')
                    self.send_question(dict(chat_id=self.chat, text=part))
                    explanation = explanation[len(part):]
                answers = callback_answers(question)
                payload = dict(chat_id=self.chat, text=question)
                if answers:
                    payload['reply_markup'] = dict(inline_keyboard=[[dict(
                        text=({'A':'A (Codex)', 'B':'B (Claude)'}.get(code, text)),
                        callback_data='ot:'+q['nonce']+':'+code) for code, text in answers.items()]])
                response = self.send_question(payload)
            except Exception:
                q['status'] = 'uncertain'; self.save(data)
                self.audit('refused', reason='delivery-uncertain', question_id=qid)
                raise Refused('delivery failed/uncertain; automatic resend disabled') from None
            q.update(status='sent', message_id=response['message_id']); self.save(data)
            self.audit('sent', question_id=qid, message_id=q['message_id'])
            return q

    def send_question(self, payload):
        response = self.call('sendMessage', payload)
        if (type(response.get('message_id')) is not int or response['message_id'] <= 0 or
            response.get('chat', {}).get('id') != self.chat or response.get('text') != payload['text']):
            raise Refused('unexpected sent message identity/bytes')
        return response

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

    def acknowledge(self, data, callback_id, uid, accepted=False):
        if not isinstance(callback_id, str) or not callback_id: return
        done = data.setdefault('callback_acks', [])
        if callback_id in done: return
        # Reserve once before transport, including uncertain outcomes. Never put
        # expiring callback acknowledgements in the durable notification retry.
        done.append(callback_id); self.save(data)
        text = 'تم الاستلام، جارٍ التسجيل والتطبيق' if accepted else 'تعذّر قبول هذا الرد.'
        try: self.call('answerCallbackQuery', dict(callback_query_id=callback_id, text=text), attempts=1)
        except Refused: self.audit('notification-failed', method='answerCallbackQuery', update_id=uid)

    def finish(self, data, q):
        pending = q['pending']; raw = pending['raw'].encode('utf-8'); uid = pending['update_id']
        self.acknowledge(data, pending['callback_id'], uid, accepted=True)
        self.archive(uid, raw)
        marker = (f"TELEGRAM update_id={uid} message_id={q['message_id']} from={q['chat_id']} "
                  f"raw_sha256={hashlib.sha256(raw).hexdigest()} question_sha256={q['question_sha256']}")
        receipt = record(self.ledger, self.chain, self.plan, q['key'], q['question'], pending['answer'], marker)
        q.update(status='answered', receipt=receipt, notification_pending=True)
        if pending.get('kind') == 'text': q['text_ack_pending'] = True
        q.setdefault('completion_pending', True)
        self.save(data)
        self.audit('recorded', update_id=uid, line=receipt['line'])
        self.complete(data, q)
        self.notify(data, q)

    def failure(self, event, q, reason):
        self.audit(event, update_id=q['pending']['update_id'], line=q['receipt']['line'], reason=reason)
        path = self.state.parent/'baloot-log.txt'
        fd = os.open(path, os.O_APPEND | os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'a') as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} [owner-telegram] {event} ledger line {q['receipt']['line']}: {reason}\n")
            f.flush(); os.fsync(f.fileno())

    def command(self, args, **kwargs):
        env = dict(os.environ, OWNER_CHAIN_PLAN=str(self.plan),
                   OWNER_CHAIN_CHECKPOINT=str(self.checkpoint_path()))
        result = subprocess.run(args, env=env, capture_output=True, text=True, **kwargs)
        unhold = args[:2] == ['bash', str(SUP/'unhold.sh')]
        if unhold:
            # This fixed local script reads release state, never Telegram config
            # or credentials. Keep its diagnostic, including an empty stderr.
            self.audit('unhold-result', pr=int(args[2]), exit_code=result.returncode, stderr=result.stderr)
        if result.returncode:
            if unhold:
                reason = f'unhold.sh exit_code={result.returncode}; stderr={result.stderr or "<empty>"}'
                if result.returncode == 3: raise ReleaseDeferred(reason)
                raise Refused(reason)
            raise Refused(result.stderr.strip() or f'command failed rc={result.returncode}')
        return result.stdout

    def checkpoint_path(self):
        from plan_owner import CHAIN
        return CHAIN.checkpoint_path(self.chain)

    def echo_checkpoint(self, data, q):
        from plan_owner import CHAIN
        text = self.chain.read_text()
        plan = json.loads(self.plan.read_text()) if self.plan.exists() else CHAIN.seed_plan(text)
        head = CHAIN.verify(text, CHAIN.inventory(self.ledger.read_text(), plan))
        count = len(CHAIN.decode(text))
        echo = q.get('echo')
        if not echo or echo['head'] != head:
            message = f"سطر السجل {q['receipt']['line']}\nعدد الكتل {count}\nبصمة السلسلة {head}"
            response = self.call('sendMessage', dict(chat_id=q['chat_id'], text=message))
            if (type(response.get('message_id')) is not int or response['message_id'] <= 0 or
                response.get('chat', {}).get('id') != q['chat_id'] or response.get('text') != message):
                raise Refused('unexpected checkpoint echo identity/bytes')
            q['echo'] = dict(head=head, blocks=count, message_id=response['message_id'])
            self.save(data)  # a completed send can retry the checkpoint without resending
        self.command([sys.executable, str(SUP/'owner-ledger-chain.py'), 'checkpoint',
                      '--ledger', str(self.ledger), '--chain', str(self.chain), '--plan', str(self.plan),
                      '--checkpoint', str(self.checkpoint_path()), '--expected-head', head,
                      '--echo-reference', f"telegram message_id={q['echo']['message_id']}"], timeout=30)
        q['checkpoint_recorded'] = True; self.save(data)
        self.audit('checkpoint-recorded', line=q['receipt']['line'], head=head,
                   message_id=q['echo']['message_id'])

    def verify_scope(self, pr):
        # Execute the SAME Python used by prep.sh owner_grant. Never source the
        # live shell script (it starts work), and never maintain a second verifier.
        source = (SUP.parent/'prep.sh').read_text()
        start = "<<'PYGRANT'\n"; end = '\nPYGRANT\n'
        if source.count(start) != 1 or source.count(end) != 1:
            raise Refused('owner_grant Python boundary missing or ambiguous')
        code = source.split(start, 1)[1].split(end, 1)[0]
        self.command([sys.executable, '-', str(SUP), str(self.state), REPO, 'scope', str(pr), '', '',
                      str(self.ledger), str(self.chain), '', '', '', ''], input=code, timeout=30)

    def unhold(self, pr, binding=None):
        args = ['bash', str(SUP/'unhold.sh'), str(pr), 'needs-fix']
        if binding:
            args += [binding['grant'], str(binding['epoch']), binding['handled'], binding['escalation_sha256']]
            if binding.get('operation') == 'scope': args += ['scope']
        self.command(args, timeout=240)

    def apply_scope(self, data, q, fields):
        pr = fields['pr']
        marker = self.state/f'owner-scope-{pr}'
        grant = dict(evidence_url=q['receipt']['reference'], operation='scope',
                     paths=fields['paths'], pr=pr, repo=REPO)
        if marker.is_symlink(): raise Refused('symlink scope grant')
        previous = marker.read_bytes() if marker.exists() else None
        atomic(marker, json.dumps(grant, sort_keys=True).encode())
        try: self.verify_scope(pr)
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            if previous is None: marker.unlink(); syncdir(self.state)
            else: atomic(marker, previous)
            raise
        self.audit('scope-verified', pr=pr, line=q['receipt']['line'])
        identity = hashlib.sha256(q['receipt']['block'].encode()).hexdigest()
        q['release_binding'] = dict(grant=identity, epoch='', operation='scope', paths=fields['paths'],
            escalation_sha256=q.get('scope_incident_sha256', ''))
        self.save(data)
        self.release(data, q, pr, 'scope')

    def release(self, data, q, pr, operation):
        from pr_lifecycle import (release_record, save_release, release_incident,
                                  finish_release_locked)
        handled = self.state/f"ESCALATE-{pr}.handled-telegram-{q['pending']['update_id']}"
        with locked(self.state/'.claimlock.mutex'):
            if self.reconcile_release(data, q, pr): return
            binding = q.get('release_binding')
            if operation == 'continue':
                fresh = self.continue_release_binding(q, pr)
                if binding is not None and binding != fresh:
                    raise Refused('deferred continuation epoch/grant/escalation changed')
                binding = fresh
                q['release_binding'] = binding
            if q.get('handled', str(handled)) != str(handled):
                raise Refused('release handled destination changed')
            if handled.exists() or handled.is_symlink():
                raise Refused('handled destination must be absent before release')
            if not binding or not release_incident(self.state, pr, dict(binding, operation=operation)):
                q.update(application='release-unrelated', completion_pending=False)
                self.save(data); return
            journal = release_record(self.state, pr)
            expected = dict(binding, operation=operation, handled=handled.name)
            if journal and any(journal.get(k) != v for k, v in expected.items()):
                # Completed older operations do not own a later incident.
                if journal.get('phase') not in ('completed', 'unrelated'): raise Refused('another owner release is pending')
                journal = None
            if journal and journal['phase'] != 'prepared':
                raise Refused('uncertain release requires read-only reconciliation')
            generation = self.release_generation()
            generations = q.setdefault('release_generations', [])
            previous = self.attempt_generation(q)
            if previous and previous not in generations: generations.append(previous)
            if q.get('release_attempts', 0) >= 3:
                if not self.renewable_release(q):
                    raise ReleaseDeferred('owner release parked until its retry deadline')
                q.update(release_attempts=0)
            if generation not in generations: generations.append(generation)
            q['release_generation'] = generation
            # Pending custody comes first: even a crash before the outbox save
            # leaves proof that this operation has not attempted a label edit.
            journal = dict(expected, phase='prepared')
            save_release(self.state, pr, journal)
            q.update(application='releasing', handled=str(handled),
                     release_attempts=q.get('release_attempts', 0)+1)
            self.save(data)
            self.audit('release-attempt', line=q['receipt']['line'], update_id=q['pending']['update_id'],
                       generation=generation, attempt=q['release_attempts'])
        # The original escalation remains open. Only unhold's final locks can
        # cross the mutation boundary and mark the operation verified.
        try:
            self.unhold(pr, dict(binding, handled=handled.name))
        except ReleaseDeferred:
            # This caller did not mutate. A concurrent bound caller may have
            # crossed that boundary; never downgrade its mutating custody.
            raise
        except Exception:
            # Includes timeouts before/after the POST: preserve custody and force
            # a label read before any future edit, even for older shell versions.
            with locked(self.state/'.claimlock.mutex'):
                pending = release_record(self.state, pr)
                if (pending and pending['phase'] == 'prepared' and
                        all(pending.get(k) == v for k, v in expected.items())):
                    pending['phase'] = 'mutating'; save_release(self.state, pr, pending)
            raise
        with locked(self.state/'.claimlock.mutex'):
            journal = release_record(self.state, pr)
            if not journal or any(journal.get(k) != v for k, v in expected.items()):
                raise Refused('release operation changed after unhold')
            if journal['phase'] != 'completed':
                # Exit 0 is the unhold contract: final locked label readback succeeded.
                journal['phase'] = 'verified'; save_release(self.state, pr, journal)
                finish_release_locked(self.state, pr, journal)
        q['application'] = 'applied'; self.save(data)
        self.audit(operation+'-applied', pr=pr, line=q['receipt']['line'])

    def consumption_pending(self, q):
        fields = continue_grant(q['question'])
        if fields is None or not q.get('receipt'): return False
        path = self.state/f".owner-consume-{fields['pr']}.json"
        if path.is_symlink(): return False
        try: intent = json.loads(path.read_bytes())
        except (OSError, ValueError): return False
        # Several settled answers for this PR remain in the outbox. Recovery
        # belongs only to the receipt named by the intent, never to all of them.
        return isinstance(intent, dict) and intent.get('identity') == hashlib.sha256(q['receipt']['block'].encode()).hexdigest()

    def reconciliation_pending(self, q):
        if self.consumption_pending(q): return True
        if not q.get('release_binding'): return False
        fields = continue_grant(q['question']) or pr_scope(q['question'])
        if not fields: return False
        from pr_lifecycle import release_record
        journal = release_record(self.state, fields['pr'])
        # A crash may leave verified proof even if the row's last completion
        # flags no longer request work. Finish custody without another edit.
        if journal and journal['grant'] == q['release_binding']['grant'] and journal['phase'] == 'verified':
            return True
        return (q.get('application') in ('release-deferred', 'releasing', 'failed', 'release-unconfirmed')
                and (q.get('application') != 'release-unconfirmed' or
                     time.time() >= q.get('release_reconcile_after', 0)))

    def retry_release(self, pr, grant):
        """Operator only: re-arm one approved operation after unchanged-label proof.

        Stop/quiesce the original unhold process first. This command never edits
        labels or records an owner answer. Polling resumes the existing decision
        through all normal incident, epoch, sync and final worker checks.
        """
        from plan_owner import Owner, PAIR
        from pr_lifecycle import release_record, release_incident, save_release, load
        with locked(self.state.parent/'.prep-claim.lock'), locked(self.state/'.claimlock.mutex'), \
                locked(self.state/'.owner-telegram.lock'):
            journal = release_record(self.state, pr)
            if not journal or journal['phase'] != 'mutating' or journal.get('grant') != grant:
                raise Refused('reset requires the exact mutating owner release')
            before = journal.get('labels_before')
            if (not isinstance(before, list) or not all(isinstance(v, str) for v in before) or
                    not {'autopilot:hold', 'autopilot:escalated'}.intersection(before)):
                raise Refused('no held pre-edit label snapshot; manual investigation required')
            if not release_incident(self.state, pr, journal): raise Refused('release incident changed')
            if journal['operation'] == 'continue':
                row = load(self.state, pr)
                if row['stopped'] or row['grant'] != grant or row['epoch'] != journal['epoch']:
                    raise Refused('continuation epoch changed')
            data = self.load()
            candidates = list(data['questions'].values())+list(data.get('continue_backfills', {}).values())
            matches = [q for q in candidates if q.get('release_binding', {}).get('grant') == grant]
            if len(matches) != 1: raise Refused('unique approved outbox operation required')
            q = matches[0]
            binding = dict(q['release_binding'], handled=Path(q.get('handled', '')).name)
            if any(journal.get(k) != v for k, v in binding.items()): raise Refused('release binding changed')
            owner = Owner({}, self.ledger.read_text, self.chain.read_text, state=self.state)
            block = owner.block(q['receipt']['reference']); pair = PAIR.fullmatch(block)
            if (block != q['receipt']['block'] or hashlib.sha256(block.encode()).hexdigest() != grant or
                    not pair or pair[2] != q['question'] or pair[3] != 'اعتمد' or q['pending']['answer'] != 'اعتمد'):
                raise Refused('approved receipt changed')
            labels = json.loads(self.command(['gh', 'pr', 'view', str(pr), '-R', REPO,
                                             '--json', 'labels'], timeout=30))['labels']
            if (not isinstance(labels, list) or
                    any(not isinstance(v, dict) or not isinstance(v.get('name'), str) for v in labels) or
                    sorted({v['name'] for v in labels}) != before):
                raise Refused('labels changed or unknown; reset refused')
            # Save scheduling first. A crash before the journal reset still
            # leaves mutating custody, which cannot replay the label mutation.
            q.update(application='release-deferred', release_exit_code=3, release_attempts=0,
                     release_exhausted_notice=False, completion_pending=True,
                     release_reconcile_after=0, release_reconcile_attempts=0, release_retry_after=0)
            self.save(data)
            journal['phase'] = 'prepared'; save_release(self.state, pr, journal)
            self.audit('operator-release-reset', pr=pr, grant=grant, labels_unchanged=True)

    def reconcile_release(self, data, q, pr):
        """Reconcile either operation read-only; an uncertain mutation is never replayed."""
        from plan_owner import Owner, PAIR
        from pr_lifecycle import (load, release_record, release_incident,
                                  save_release, finish_release_locked)
        binding = q.get('release_binding')
        if not binding or q['pending']['answer'] != 'اعتمد': return False
        fields = continue_grant(q['question']) or pr_scope(q['question'])
        operation = 'continue' if continue_grant(q['question']) else 'scope'
        handled = self.state/f"ESCALATE-{pr}.handled-telegram-{q['pending']['update_id']}"
        if q.get('handled', str(handled)) != str(handled): return False
        escalation = self.state/f'ESCALATE-{pr}'
        if escalation.is_symlink() or handled.is_symlink(): return False
        original_open = release_incident(self.state, pr, dict(binding, operation=operation))
        unrelated = not original_open and (escalation.exists() or not handled.exists())
        completed = (handled.is_file() and
                     hashlib.sha256(handled.read_bytes()).hexdigest() == binding['escalation_sha256'])
        journal = release_record(self.state, pr)
        if journal and any(journal.get(k) != v for k, v in dict(binding, operation=operation, handled=handled.name).items()):
            if unrelated:
                journal = None
            else: return False
        if completed and original_open: return False  # conflicting duplicate custody
        if journal and journal['phase'] == 'prepared' and operation == 'continue' and original_open and not completed:
            row = load(self.state, pr)
            unrelated |= (row['stopped'] or row['grant'] != binding['grant'] or row['epoch'] != binding['epoch'])
        ambiguous = q.get('application') in ('releasing', 'failed', 'release-unconfirmed')
        if original_open and not completed and not unrelated and (not journal or journal['phase'] == 'prepared'):
            if not ambiguous: return False
            if journal and journal['phase'] == 'prepared': return False  # proven before mutation
        elif not (original_open or completed or unrelated): return False
        identity = hashlib.sha256(q['receipt']['block'].encode()).hexdigest()
        if binding['grant'] != identity: return False
        resumed = True
        if operation == 'continue':
            row = load(self.state, pr)
            resumed = row['grant'] == identity and row['epoch'] == binding['epoch'] and not row['stopped']
            if not resumed and not unrelated: return False
        receipt = self.state/'owner-grants'/f'{operation}-{pr}-{identity}.json'
        if receipt.parent.is_symlink() or receipt.is_symlink(): return False
        grant = json.loads(receipt.read_bytes())
        expected = dict(operation=operation, repo=REPO, pr=pr, evidence_url=q['receipt']['reference'])
        if operation == 'continue':
            expected.update(checkpoint=fields['checkpoint'], allowance=fields['allowance'])
            if fields['incident_sha256']: expected['incident_sha256'] = fields['incident_sha256']
        else: expected['paths'] = fields['paths']
        if grant != expected: return False
        owner = Owner({}, self.ledger.read_text, self.chain.read_text, state=self.state)
        if owner.block(q['receipt']['reference']) != q['receipt']['block']: return False
        pair = PAIR.fullmatch(q['receipt']['block'])
        if not pair or pair[2] != q['question'] or pair[3] != q['pending']['answer']: return False
        application = 'release-unrelated' if unrelated else 'release-unconfirmed'
        if unrelated and journal and journal['phase'] not in ('completed', 'unrelated'):
            # Preserve the old operation as a terminal disposition; it must not
            # hold custody over a later, separately authorized owner operation.
            journal['phase'] = 'unrelated'; save_release(self.state, pr, journal)
        proven = journal and journal['phase'] in ('verified', 'completed')
        if not unrelated and resumed and proven:
            if original_open: finish_release_locked(self.state, pr, journal)
            application = 'applied'
        elif not unrelated and resumed:
            # Durable exponential backoff: at most one read per minute initially,
            # rising to one per hour. Restarting the poller cannot reset it.
            if time.time() < q.get('release_reconcile_after', 0): return True
            attempts = q.get('release_reconcile_attempts', 0)
            q.update(release_reconcile_attempts=attempts+1,
                     release_reconcile_after=time.time()+min(3600, 60*2**min(attempts, 6)))
            self.save(data)
            try:
                labels = json.loads(self.command(['gh', 'pr', 'view', str(pr), '-R', REPO,
                                                 '--json', 'labels'], timeout=30))['labels']
                if (not isinstance(labels, list) or
                        any(not isinstance(label, dict) or not isinstance(label.get('name'), str) for label in labels)):
                    raise ValueError('invalid label response')
                names = {label['name'] for label in labels}
                if not {'autopilot:hold', 'autopilot:escalated'} & names and 'autopilot:needs-fix' in names:
                    journal = dict(binding, operation=operation, handled=handled.name, phase='verified')
                    save_release(self.state, pr, journal); finish_release_locked(self.state, pr, journal)
                    application = 'applied'
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
                pass
        changed = q.get('application') != application
        q.update(application=application, completion_pending=False)
        self.save(data)
        if changed:
            q['application_message'] = result_message(q)
            q.update(result_notification_pending=True, notification_pending=True)
            self.save(data)
            self.audit(operation+'-applied' if application == 'applied' else application,
                       pr=pr, line=q['receipt']['line'])
        return True

    def continue_release_binding(self, q, pr):
        """Revalidate the already consumed grant; never transact another epoch."""
        from owner_continuation import verify_grant
        from pr_lifecycle import load
        row = load(self.state, pr)
        fields = continue_grant(q['question'])
        if fields is None or q['pending']['answer'] != 'اعتمد' or row['stopped']:
            raise Refused('deferred continuation is no longer authorized')
        identity = hashlib.sha256(q['receipt']['block'].encode()).hexdigest()
        marker = self.state/f'owner-continue-{pr}'
        receipt = self.state/'owner-grants'/f'continue-{pr}-{identity}.json'
        if (marker.is_symlink() or receipt.is_symlink() or receipt.parent.is_symlink() or
            row['grant'] != identity or receipt.read_bytes() != marker.read_bytes()):
            raise Refused('deferred continuation grant/receipt differs')
        grant = json.loads(marker.read_bytes())
        if grant['evidence_url'] != q['receipt']['reference']:
            raise Refused('deferred continuation belongs to another question')
        current = int((self.state/f'fixcount-{pr}').read_text())
        cap = self.state/'fix-round-limit'; cap = int(cap.read_text()) if cap.exists() else 5
        verified, _ = verify_grant(self.state, pr, current, cap, row.get('incident_sha256', ''),
                                   REPO, ledger=self.ledger, chain=self.chain)
        if verified != identity or current != fields['checkpoint']:
            raise Refused('deferred continuation checkpoint/grant differs')
        escalation = self.state/f'ESCALATE-{pr}'
        if escalation.is_symlink() or not escalation.is_file():
            raise Refused('regular open escalation required')
        return dict(grant=identity, epoch=row['epoch'], escalation_sha256=hashlib.sha256(escalation.read_bytes()).hexdigest())

    def release_generation(self):
        from code_generation import source_generation
        try: return source_generation(SUP.parent.parent)['generation']
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            raise ReleaseDeferred('tooling code generation unavailable; release deferred') from None

    def attempt_generation(self, q):
        if q.get('release_generation'): return q['release_generation']
        # Pre-upgrade exact-sync diagnostics include unhold.sh's source generation.
        match = re.search(r'expected_generation=([0-9a-f]{64})(?:;|\s|$)', q.get('release_error', ''))
        return match[1] if match else None

    def renewable_release(self, q):
        # Only explicit pre-mutation deferrals may renew. A code deployment is
        # diagnostic context, never a dependency recovery signal.
        return (q.get('application') == 'release-deferred' and q.get('release_exit_code', 3) == 3
                and bool(q.get('release_binding')) and bool(q.get('handled'))
                and bool(q.get('release_retry_after'))
                and time.time() >= q['release_retry_after'])

    def park_release(self, data, q):
        if (q.get('application') == 'release-deferred' and q.get('release_attempts', 0) >= 3
                and not q.get('release_retry_after')):
            parks = q.get('release_parks', 0)
            q.update(release_parks=parks+1,
                     release_retry_after=time.time()+min(3600, 60*2**min(parks, 6)))
            self.save(data)

    def deferred_release(self, q):
        if continue_grant(q['question']) is None and pr_scope(q['question']) is None: return False
        if q.get('application') == 'release-deferred':
            if q.get('release_exit_code', 3) != 3: return False
            if q.get('release_attempts', 0) < 3: return True
            return self.renewable_release(q)
        if q.get('application') in ('releasing', 'failed') and q.get('release_binding'):
            from pr_lifecycle import release_record
            fields = continue_grant(q['question']) or pr_scope(q['question'])
            journal = release_record(self.state, fields['pr'])
            if journal and journal.get('phase') == 'prepared': return True
        # Upgrade the old, explicitly deferred transaction (including L3000).
        # The release path still verifies chain, receipt, lifecycle and incident.
        fields = continue_grant(q['question'])
        if fields is None: return False
        expected = str(self.state/f"ESCALATE-{fields['pr']}.handled-telegram-{q['pending']['update_id']}")
        return (q.get('application') == 'failed' and q.get('handled') == expected and
                q.get('application_message') == 'تم استلام الاعتماد لكن تعذّر تطبيقه: PR state changed during sync; release deferred')

    def apply_continue(self, data, q, fields):
        try: self.consume_continue(data, q, fields)
        except ConsumptionPending: raise
        except (OSError, ValueError, KeyError, TypeError) as error:
            self.audit('continue-refused', pr=fields['pr'], line=q['receipt']['line'], reason=str(error))
            raise

    def consume_continue(self, data, q, fields):
        from owner_continuation import verify_grant, incident_digest, question
        from pr_lifecycle import load, apply_locked
        pr = fields['pr']; marker = self.state/f'owner-continue-{pr}'
        intent_path = self.state/f'.owner-consume-{pr}.json'
        identity = hashlib.sha256(q['receipt']['block'].encode()).hexdigest()
        if q.get('release_binding') and not intent_path.exists():
            expected = str(self.state/f"ESCALATE-{pr}.handled-telegram-{q['pending']['update_id']}")
            if q.get('handled') != expected: raise Refused('continuation replay refused: outbox identity differs')
            self.release(data, q, pr, 'continue'); return
        with locked(self.state/'.claimlock.mutex'):
            row = load(self.state, pr)
            current = int((self.state/f'fixcount-{pr}').read_text())
            cap = self.state/'fix-round-limit'; cap = int(cap.read_text()) if cap.exists() else 5
            if intent_path.is_symlink(): raise Refused('symlink consumption intent')
            intent = json.loads(intent_path.read_bytes()) if intent_path.exists() else None
            if intent is None:
                if q.get('application') is not None: raise Refused('continuation replay refused')
                incident = incident_digest(self.state, pr, row.get('incident_sha256', ''))
                if q['question'] != question(REPO, pr, fields['checkpoint'], fields['allowance'], incident):
                    raise Refused('non-canonical continuation: required incident hash missing or different')
                if not row['stopped'] or fields['checkpoint'] != current:
                    raise Refused('continuation replay or checkpoint differs')
                escalation = self.state/f'ESCALATE-{pr}'
                if escalation.is_symlink() or not escalation.is_file(): raise Refused('regular open escalation required')
                handled = self.state/f"ESCALATE-{pr}.handled-telegram-{q['pending']['update_id']}"
                if handled.exists() or handled.is_symlink(): raise Refused('continuation replay refused: handled escalation exists')
                receipts = self.state/'owner-grants'
                receipt = receipts/f'continue-{pr}-{identity}.json'
                if receipts.is_symlink() or receipt.exists() or receipt.is_symlink() or marker.is_symlink():
                    raise Refused('continuation replay refused')
                grant = dict(allowance=fields['allowance'], checkpoint=fields['checkpoint'],
                             evidence_url=q['receipt']['reference'], operation='continue', pr=pr, repo=REPO)
                if incident: grant['incident_sha256'] = incident
                target = dict(row, epoch=row['epoch']+1, count=0, signature='', regate='', stopped=False, grant=identity)
                intent = dict(grant=grant, identity=identity, old=row, target=target,
                              previous=marker.read_bytes().hex() if marker.exists() else None,
                              binding=dict(grant=identity, epoch=target['epoch'],
                                  escalation_sha256=hashlib.sha256(escalation.read_bytes()).hexdigest()))
                try: atomic(intent_path, json.dumps(intent, sort_keys=True).encode())
                except OSError as error: raise ConsumptionPending(str(error)) from error
            if (intent['identity'] != identity or intent['grant']['evidence_url'] != q['receipt']['reference'] or
                    row not in (intent['old'], intent['target']) or fields['checkpoint'] != current):
                raise Refused('consumption intent conflicts with current checkpoint/epoch')
            escalation = self.state/f'ESCALATE-{pr}'
            if (escalation.is_symlink() or not escalation.is_file() or
                    hashlib.sha256(escalation.read_bytes()).hexdigest() != intent['binding']['escalation_sha256']):
                raise Refused('consumption incident changed')
            try:
                raw = json.dumps(intent['grant'], sort_keys=True).encode()
                if not marker.exists() or marker.read_bytes() != raw: atomic(marker, raw)
                try:
                    verified, _ = verify_grant(self.state, pr, current, cap,
                        fields['incident_sha256'], REPO, ledger=self.ledger, chain=self.chain)
                    if verified != identity: raise Refused('continuation evidence differs')
                except ValueError:
                    # A refused authority check has not consumed anything.
                    if row == intent['old']:
                        if intent['previous'] is None: marker.unlink(missing_ok=True); syncdir(self.state)
                        else: atomic(marker, bytes.fromhex(intent['previous']))
                        intent_path.unlink(); syncdir(self.state)
                    raise
                receipts = self.state/'owner-grants'
                if receipts.is_symlink(): raise Refused('symlink grant receipts')
                receipts.mkdir(exist_ok=True); syncdir(self.state)
                receipt = receipts/f'continue-{pr}-{identity}.json'
                if receipt.is_symlink() or (receipt.exists() and receipt.read_bytes() != raw):
                    raise Refused('consumption receipt conflicts')
                if not receipt.exists(): atomic(receipt, raw)
                # A prior rename may be visible despite a failed directory fsync.
                # Reestablish receipt durability before making the epoch durable.
                syncdir(receipts)
                # Same grant repairs compatibility on replay without advancing epoch.
                resumed = apply_locked(self.state, pr, 'continue', grant=identity)
                if resumed != intent['target']: raise Refused('consumption target differs')
                q['release_binding'] = intent['binding']
                q['handled'] = str(self.state/f"ESCALATE-{pr}.handled-telegram-{q['pending']['update_id']}")
                self.save(data)
                intent_path.unlink(); syncdir(self.state)
            except OSError as error:
                raise ConsumptionPending(str(error)) from error
        self.release(data, q, pr, 'continue')

    def release_deferred(self, q, error):
        q.pop('release_retry_after', None)
        q.update(application='release-deferred', release_error=str(error), release_exit_code=3,
                 application_message=f'تم تسجيل الاعتماد؛ أُجّل التحرير وسيُعاد التحقق: {error}')
        self.failure('release-deferred', q, str(error))

    def exhausted_notice_pending(self, q):
        return (q.get('application') == 'release-deferred' and q.get('release_attempts', 0) >= 3
                and not q.get('release_exhausted_notice'))

    def deferred_reason(self, q):
        if q.get('release_error'): return q['release_error']
        # Older pollers discarded the final diagnostic from the outbox message.
        # Recover the last recorded reason for THIS decision, without a release.
        try:
            for line in reversed((self.state/'owner-telegram.audit.jsonl').read_text().splitlines()):
                try: row = json.loads(line)
                except ValueError: continue
                if not isinstance(row, dict): continue
                if (row.get('event') == 'release-deferred' and row.get('line') == q['receipt']['line']
                        and row.get('update_id') == q['pending']['update_id'] and isinstance(row.get('reason'), str)):
                    return row['reason']
        except OSError: pass
        return q.get('application_message', 'release diagnostic unavailable')

    def complete(self, data, q):
        self.park_release(data, q)
        if not q.get('checkpoint_recorded'):
            try: self.echo_checkpoint(data, q)
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
                self.failure('checkpoint-failed', q, str(error))
                return  # remains pending; no grant or release before completed echo
        if self.consumption_pending(q):
            q.pop('application', None)  # intent facts, not a partial outbox write, own recovery
            q['completion_pending'] = True
        if self.reconciliation_pending(q):
            try:
                with locked(self.state/'.claimlock.mutex'):
                    reconciled = self.reconcile_release(data, q, (continue_grant(q['question']) or pr_scope(q['question']))['pr'])
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
                reconciled = False
            if reconciled: return
            if not (q.get('completion_pending') or self.deferred_release(q) or self.exhausted_notice_pending(q)):
                return
        if q['pending'].get('kind') == 'text':
            q['application'] = 'recorded-only'
        elif self.deferred_release(q):
            fields = continue_grant(q['question']) or pr_scope(q['question'])
            try:
                self.release(data, q, fields['pr'], 'continue' if continue_grant(q['question']) else 'scope')
                q['application_message'] = result_message(q)
            except ReleaseDeferred as error:
                self.release_deferred(q, error)
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
                q.update(application='failed', application_message=f'تم استلام الاعتماد لكن تعذّر تطبيقه: {error}')
                self.failure('application-failed', q, str(error))
        elif q.get('application') is None:
            if q['pending']['answer'] == 'لا':
                q.update(application='refused', application_message='تم استلام الرفض؛ لم يُطبّق أي تغيير.')
            else:
                for recognize, method in APPLIERS:
                    fields = recognize(q['question'])
                    if fields is not None:
                        try:
                            getattr(self, method)(data, q, fields)
                            q['application_message'] = result_message(q)
                        except ConsumptionPending as error:
                            q.pop('application', None)
                            q['completion_pending'] = True
                            self.save(data)
                            self.failure('consumption-pending', q, str(error))
                            return
                        except ReleaseDeferred as error:
                            self.release_deferred(q, error)
                        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
                            q.update(application='failed', application_message=f'تم استلام الاعتماد لكن تعذّر تطبيقه: {error}')
                            self.failure('application-failed', q, str(error))
                        break
                else: q['application'] = 'recorded-only'
        elif q['application'] == 'releasing':
            reason = 'release interrupted; operator reconciliation required (automatic replay refused)'
            q.update(application='failed', application_message='تم استلام الاعتماد لكن تعذّر تأكيد تطبيقه: '+reason)
            self.failure('application-failed', q, reason)
        self.park_release(data, q)
        q['completion_pending'] = self.deferred_release(q)
        exhausted_notice = self.exhausted_notice_pending(q)
        if exhausted_notice and not q['completion_pending']:
            pr = (continue_grant(q['question']) or pr_scope(q['question']))['pr']
            reason = self.deferred_reason(q)
            q.update(release_error=reason, release_exhausted_notice=True)
            q['application_message'] = (f"PR #{pr} — ledger line {q['receipt']['line']}: "
                f'تم حفظ الاعتماد؛ بقي التحرير مؤجلاً بعد ثلاث محاولات والتصعيد مفتوح. السبب: {reason}')
            self.audit('release-exhausted', line=q['receipt']['line'], update_id=q['pending']['update_id'],
                       generation=q.get('release_generation'), reason=reason)
        q['result_notification_pending'] = (q.get('result_notification_pending', False) or
            ('application_message' in q and not q['completion_pending']
             and (q.get('application') != 'release-deferred' or exhausted_notice)))
        q['notification_pending'] = (q.get('notification_pending', False) or
            q.get('application') != 'release-deferred' or exhausted_notice)
        self.save(data)

    def notify_result(self, data, q):
        if q.get('result_notification_pending'):
            try:
                self.call('sendMessage', dict(chat_id=q['chat_id'], text=result_message(q)))
                q['result_notification_pending'] = False; self.save(data)
                self.audit('result-notified', line=q['receipt']['line'], update_id=q['pending']['update_id'],
                           application=q.get('application'), generation=q.get('release_generation'))
            except Refused:
                self.audit('notification-failed', method='sendMessage', update_id=q['pending']['update_id'])

    def notify(self, data, q):
        pending = q['pending']
        if q.get('text_ack_pending'):
            try:
                self.call('sendMessage', dict(chat_id=q['chat_id'], text='تم تسجيل جوابك.'))
                q['text_ack_pending'] = False; self.save(data)
            except Refused:
                self.audit('notification-failed', method='sendMessage', update_id=pending['update_id'])
        answer = 'تم تسجيل جوابك.' if pending.get('kind') == 'text' else f"سُجّل: {pending['answer']}"
        text = f"{q['question']}\n\n{answer}\nسطر السجل {q['receipt']['line']}"
        if q.get('application_message'): text += '\n'+result_message(q)
        self.notify_result(data, q)
        # The ledger is already durable. Notification failure never rolls it back.
        failed = False
        # Ack failure used to retry the already successful edit forever, yielding
        # Telegram's 400 "message is not modified". Track the edit independently.
        text_hash = hashlib.sha256(text.encode()).hexdigest()
        if q.get('notified_text_sha256') != text_hash:
            # Keep even a long application diagnostic inside Telegram's limit.
            text = text.encode('utf-16-le')[:8192].decode('utf-16-le', errors='ignore')
            try:
                self.call('editMessageText', dict(chat_id=q['chat_id'], message_id=q['message_id'], text=text,
                                                reply_markup=dict(inline_keyboard=[])))
                q['notified_text_sha256'] = text_hash; self.save(data)
            except Refused:
                failed = True; self.audit('notification-failed', method='editMessageText', update_id=pending['update_id'])
        q['notification_pending'] = failed or q.get('result_notification_pending', False) or q.get('text_ack_pending', False); self.save(data)

    def typed_reply(self, data, update):
        message = update.get('message')
        if not isinstance(message, dict): raise Refused('message-shape')
        reply = message.get('reply_to_message')
        if not isinstance(reply, dict): raise Refused('not-a-reply')
        if (type(message['from']['id']) is not int or message['from']['id'] != self.chat or
            type(message['chat']['id']) is not int or message['chat']['id'] != self.chat or
            type(reply['chat']['id']) is not int or reply['chat']['id'] != self.chat):
            raise Refused('owner-or-chat')
        mid = message['message_id']; reply_id = reply['message_id']
        if type(mid) is not int or mid <= 0: raise Refused('message-id')
        if type(reply_id) is not int or reply_id <= 0: raise Refused('reply-message-id')
        if mid <= reply_id: raise Refused('message-before-question')
        if mid in data.get('typed_message_ids', []): raise Refused('message-replay')
        matches = [q for q in data['questions'].values()
                   if q.get('message_id') == reply_id and q['chat_id'] == self.chat]
        if len(matches) != 1: raise Refused('reply-question')
        q = matches[0]
        if q['status'] == 'answered': raise Refused('already-answered')
        if q['status'] != 'sent': raise Refused('question-not-sent')
        if (hashlib.sha256(q['question'].encode()).hexdigest() != q['question_sha256'] or
            not question_message_matches(q['question'], reply.get('text'))):
            raise Refused('question-bytes')
        answer = text_answer(q['key'], q['question'], message['text'])
        return q, dict(callback_id='', kind='text', message_id=mid, answer=answer)

    def notify_typed_refusal(self, update, reason):
        message = update.get('message', {})
        if not isinstance(message, dict): return
        sender, chat = message.get('from'), message.get('chat')
        if (not isinstance(sender, dict) or not isinstance(chat, dict) or
                type(sender.get('id')) is not int or sender['id'] != self.chat or
                type(chat.get('id')) is not int or chat['id'] != self.chat): return
        text = {
            'not-a-reply': 'لم يُسجّل جوابك؛ استخدم «رد» على رسالة السؤال الأصلي الذي لم تُجب عنه، ثم أعد إرسال جوابك في سطر واحد.',
            'reply-question': 'لم يُسجّل جوابك؛ استخدم «رد» على رسالة السؤال الأصلي المرسلة من البوت، ثم أعد إرسال جوابك.',
            'question-bytes': 'لم يُسجّل جوابك؛ استخدم «رد» على رسالة السؤال الأصلي، ثم أعد إرسال جوابك.',
            'already-answered': 'لم يُسجّل جواب جديد؛ هذا السؤال أُجيب عنه بالفعل.',
            'question-not-sent': 'لم يُسجّل جوابك؛ لم يكتمل إرسال هذا السؤال، ويلزم فحص المشرف.',
            'typed authority/choice answer refused': 'لم يُسجّل اعتماد نصّي؛ استخدم أزرار القرار الموجودة على رسالة السؤال.',
            'Telegram owner fields must be single lines': 'لم يُسجّل جوابك؛ أعد إرساله في سطر واحد باستخدام «رد» على السؤال الأصلي.',
            'typed answer too long': 'لم يُسجّل جوابك؛ اختصره إلى ٢٠٠٠ وحدة نصية ثم أعد إرساله باستخدام «رد» على السؤال الأصلي.',
        }.get(reason)
        if text:
            try: self.call('sendMessage', dict(chat_id=self.chat, text=text))
            except Refused: self.audit('notification-failed', method='sendMessage', update_id=update['update_id'])

    def backfill_continuations(self, data, *, process=True):
        from plan_owner import CHAIN, PAIR
        from owner_record import receipt
        # Validate the inventory before considering ledger entries. complete()
        # still echoes/checkpoints it, and verify_grant enforces channel evidence.
        text = self.chain.read_text()
        plan = json.loads(self.plan.read_text()) if self.plan.exists() else CHAIN.seed_plan(text)
        inventory = CHAIN.inventory(self.ledger.read_text(), plan)
        CHAIN.verify(text, inventory)
        known = {q['receipt']['reference']: q for q in data['questions'].values() if 'receipt' in q}
        backfills = data.setdefault('continue_backfills', {})
        for row in inventory:
            block = json.loads(row[4]); pair = PAIR.fullmatch(block)
            if not pair or not pair[2].startswith('Continue repairs for '): continue
            r = receipt(int(row[1].split('-')[0]), block); ref = r['reference']
            # A recorder can have appended the ledger before saving its receipt.
            # Leave that row to its existing operation lease, not a new backfill.
            marker = re.search(r' TELEGRAM update_id=([0-9]+) ', block)
            if marker and any(q.get('status') == 'recording' and
                    str(q.get('pending', {}).get('update_id')) == marker[1]
                    for q in data['questions'].values()):
                continue
            q = known.get(ref)
            if q is not None:
                if q.get('application') != 'recorded-only': continue
                q.pop('application'); q['completion_pending'] = True
            else:
                if ref in backfills:
                    q = backfills[ref]
                    if process:
                        if self.operation_pending(q): self.complete(data, q)
                        self.notify_result(data, q)
                    continue
                q = dict(question=pair[2], receipt=r, chat_id=self.chat, completion_pending=True,
                         pending=dict(update_id='ledger-'+str(r['line']), answer=pair[3]))
                backfills[ref] = q
                self.save(data)
            # The applier is selected by bytes; a header such as CONTINUE-* is
            # deliberately irrelevant. Non-positive historical answers never act.
            from plan_owner import AFFIRM
            if pair[3].strip().rstrip('.!،').lower() not in AFFIRM:
                q.update(application='refused', completion_pending=False)
            elif continue_grant(pair[2]) is None:
                q.update(application='refused', completion_pending=False)
                self.audit('continue-refused', line=r['line'], reason='non-canonical-question')
            elif process:
                self.complete(data, q)
            if process: self.notify_result(data, q)
            self.save(data)

    def ask_stopped_continuations(self):
        from owner_continuation import ask_stopped
        for path in self.state.glob('pr-lifecycle-*.json'):
            match = re.fullmatch(r'pr-lifecycle-([1-9][0-9]*)\.json', path.name)
            if not match or path.is_symlink(): continue
            try: ask_stopped(self.state, int(match[1]))
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
                self.audit('continue-ask-refused', pr=int(match[1]))

    def operation_pending(self, q):
        if q.get('status') in ('sending', 'sent', 'uncertain'): return False
        return (q.get('completion_pending') or self.deferred_release(q)
                or self.exhausted_notice_pending(q) or self.reconciliation_pending(q))

    def run_operation(self, section, key):
        # Kernel lease: another poller cannot run the same row. Death releases
        # the lease; durable recording/consumption/release phases own recovery.
        name = hashlib.sha256((section+'\n'+key).encode()).hexdigest()
        fd = os.open(self.state/('.owner-operation-'+name+'.lock'),
                     os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError: return
            with locked(self.state/'.owner-telegram.lock'):
                data = self.load()
            q = data.get(section, {}).get(key)
            if q is None: return
            self.operation.target = (section, key)
            if q.get('status') == 'recording': self.finish(data, q)
            else:
                if self.operation_pending(q): self.complete(data, q)
                if section == 'questions':
                    if q.get('notification_pending'): self.notify(data, q)
                else: self.notify_result(data, q)
        finally:
            self.operation.target = None
            os.close(fd)

    def dispatch_operations(self, *, wait):
        for target, future in list(self.futures.items()):
            if future.done():
                del self.futures[target]
                try: future.result()
                except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
                    self.audit('refused', reason='operation-recovery')
        with locked(self.state/'.owner-telegram.lock'):
            data = self.load()
            targets = [(section, key) for section in ('questions', 'continue_backfills')
                       for key, q in data.get(section, {}).items()
                       if q.get('status') == 'recording' or self.operation_pending(q)
                       or q.get('notification_pending') or q.get('result_notification_pending')]
        if targets and self.executor is None:
            self.executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix='owner-operation')
        for target in targets:
            if target not in self.futures:
                self.futures[target] = self.executor.submit(self.run_operation, *target)
        if wait and self.executor:
            try:
                for future in self.futures.values(): future.result()
            finally:
                self.executor.shutdown(wait=True)
                self.executor = None; self.futures = {}

    def poll_once(self, *, wait=True):
        self.connect()
        # Only one intake owns getUpdates/offset at a time; long polling never
        # holds the outbox lock used by question delivery or operation saves.
        with locked(self.state/'.owner-intake.lock'):
            with locked(self.state/'.owner-telegram.lock'):
                offset = self.load()['offset']
            updates = self.call('getUpdates', dict(offset=offset, timeout=25,
                                allowed_updates=['callback_query', 'message']))
            with locked(self.state/'.owner-telegram.lock'):
                self.receive_updates(updates)
        with locked(self.state/'.owner-telegram.lock'):
            data = self.load()
            try: self.backfill_continuations(data, process=False)
            except (OSError, ValueError, KeyError, TypeError):
                self.audit('refused', reason='backfill-inventory')
        self.dispatch_operations(wait=wait)
        self.ask_stopped_continuations()

    def receive_updates(self, updates):
        data = self.load()
        for update in updates:
            uid = update.get('update_id')
            if type(uid) is not int or uid < 0:
                self.audit('refused', reason='invalid-update-id'); continue
            if uid < data['offset']:
                callback = update.get('callback_query')
                if isinstance(callback, dict): self.acknowledge(data, callback.get('id'), uid)
                self.audit('refused', reason='replay', update_id=uid); continue
            try:
                if 'callback_query' not in update:
                    q, pending = self.typed_reply(data, update)
                else:
                    q, pending = self.button_reply(data, update)
            except (KeyError, TypeError, ValueError) as error:
                callback = update.get('callback_query')
                if isinstance(callback, dict): self.acknowledge(data, callback.get('id'), uid)
                reasons = {'message-shape', 'not-a-reply', 'owner-or-chat', 'message-id', 'reply-message-id',
                           'message-before-question', 'message-replay', 'reply-question',
                           'already-answered', 'question-not-sent', 'question-bytes',
                           'typed authority/choice answer refused', 'typed answer too long',
                           'owner fields must be nonempty without guillemets/control characters',
                           'Telegram owner fields must be single lines',
                           'owner header must be a single line and continuations cannot introduce ledger entries',
                           'reserved owner header token', 'question must name PR, head and diff'}
                # Only static validation codes, never arbitrary exception text or message bytes.
                detail = str(error) if isinstance(error, ValueError) and str(error) in reasons else 'malformed-update'
                if isinstance(error, KeyError) and error.args[0] in ('message', 'reply_to_message', 'from', 'chat', 'id', 'message_id', 'text'):
                    detail = 'missing-field:'+error.args[0]
                self.audit('refused', reason='callback-validation' if 'callback_query' in update else 'typed-validation',
                           validation_reason=detail, update_id=uid)
                if 'callback_query' not in update: self.notify_typed_refusal(update, detail)
            else:
                raw = getattr(update, 'raw', json.dumps(update, ensure_ascii=False, separators=(',', ':')).encode())
                q['pending'] = dict(raw=raw.decode('utf-8'), update_id=uid, **pending)
                q['status'] = 'recording'
                if pending.get('kind') == 'text': data.setdefault('typed_message_ids', []).append(pending['message_id'])
                self.save(data)
                self.acknowledge(data, pending['callback_id'], uid, accepted=True)
            data['offset'] = uid+1; self.save(data)
        # All callbacks in the received batch are acknowledged before any
        # ledger/checkpoint/release can delay the next callback's spinner.
        # Completion runs under per-operation leases after releasing intake.

    def button_reply(self, data, update):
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
        if c['id'] in data.get('callback_acks', []): raise Refused('callback-replay')
        return q, dict(callback_id=c['id'], answer=callback_answers(q['question'])[match[2]])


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
    retry = sub.add_parser('retry-release', help='operator only; quiesce original unhold first; requires unchanged held labels')
    retry.add_argument('pr', type=int); retry.add_argument('--grant', required=True)
    a = p.parse_args()
    bridge = Bridge(a.state, a.ledger, a.chain, a.plan, a.config)
    try:
        if a.command == 'ask':
            q = bridge.ask(a.key, a.question)
            print(json.dumps(dict(question_id=q['id'], message_id=q['message_id']), sort_keys=True))
        elif a.command == 'retry-release':
            bridge.retry_release(a.pr, a.grant)
            print('owner release reset to prepared; normal polling may retry the existing decision')
        elif a.command == 'mode':
            from plan_owner import Owner
            owner = Owner(json.loads(a.plan.read_text()) if a.plan.exists() else {},
                          lambda: a.ledger.read_text(), lambda: a.chain.read_text(), state=a.state)
            set_mode(a.state, a.value, owner)
        else:
            while True:
                try: bridge.poll_once(wait=a.once)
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
