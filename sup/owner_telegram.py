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

# LIBRARY_ADMISSION: CLI origin choices | argparse |
#     ArgumentParser.add_argument(choices=...) | Python 3.12 argparse docs checked 2026-11-27 |
#     sup/owner_telegram.py

from owner_record import atomic, locked, record, safe_fields, syncdir
from owner_channel import state_root, callback_answers, question_message_matches, text_answer, TEXT_REPLY_HINT

CONFIG = Path('/home/khalid/.config/baloot-autopilot/telegram.env')
TASKS = Path('/home/khalid/work/codex-tasks')
SUP = Path(__file__).resolve().parent
# This is the only state sup/unhold.sh releases against.
RELEASE_STATE = Path('/home/khalid/work/baloot-autopilot3/baloot-state')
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


def github_approval_question(question):
    match = re.fullmatch(
        r'توافق على تعديل \.github في #([1-9][0-9]*) head=([0-9a-f]{12}) diff=([0-9a-f]{12})؟',
        question,
    )
    if not match:
        return None
    return dict(pr=int(match[1]), head_prefix=match[2], diff_prefix=match[3])


# Only canonical question bytes select an applier. Keys and typed replies do not.
APPLIERS = ((pr_scope, 'apply_scope'), (continue_grant, 'apply_continue'),
            (github_approval_question, 'apply_github_approval'))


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
    fields = continue_grant(q['question']) or pr_scope(q['question']) or github_approval_question(q['question'])
    prefix = f"PR #{fields['pr']} — " if fields else ''
    application = q.get('application')
    if application == 'github-approved':
        return prefix+'تم تسجيل اعتماد .github للنسخة والفرق المحددين.'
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


from owner_telegram_parts.state import StateMethods
from owner_telegram_parts.delivery import DeliveryMethods
from owner_telegram_parts.application import ApplicationMethods
from owner_telegram_parts.recovery import RecoveryMethods
from owner_telegram_parts.continuation import ContinuationMethods
from owner_telegram_parts.consumption import ConsumptionMethods
from owner_telegram_parts.polling import PollingMethods


class Bridge(StateMethods, DeliveryMethods, ApplicationMethods, RecoveryMethods, ContinuationMethods, ConsumptionMethods, PollingMethods):
    _owner_api = sys.modules[__name__]
    def __init__(self, state, ledger, chain, plan, config_path=CONFIG, transport=None, sleep=time.sleep,
                 origin=None):
        self.state = Path(state); self.ledger = Path(ledger); self.chain = Path(chain); self.plan = Path(plan)
        self.config_path = Path(config_path); self.injected_transport = transport; self.sleep = sleep
        self.origin = origin
        self.store = self.state/'owner-telegram-state.json'
        self.operation = threading.local()
        self.executor = None
        self.futures = {}
        if self.state.is_symlink(): raise Refused('symlinked owner Telegram state')
        self.state.mkdir(parents=True, exist_ok=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--origin', choices=['central', 'worker'], default='central')
    p.add_argument('--state', type=Path, default=state_root())
    p.add_argument('--ledger', type=Path, default=TASKS/'claude-ledger.md')
    p.add_argument('--chain', type=Path, default=TASKS/'owner-answers.chain.tsv')
    p.add_argument('--plan', type=Path, default=TASKS/'master-plan-v53.json')
    p.add_argument('--config', type=Path, default=CONFIG)
    sub = p.add_subparsers(dest='command', required=True)
    ask = sub.add_parser('ask'); ask.add_argument('key'); ask.add_argument('question')
    ask.add_argument('--attempt', default='1')
    poll = sub.add_parser('poll'); poll.add_argument('--once', action='store_true')
    mode = sub.add_parser('mode'); mode.add_argument('value', choices=['both', 'telegram-only'])
    retry = sub.add_parser('retry-release', help='operator only; quiesce original unhold first; requires unchanged held labels')
    retry.add_argument('pr', type=int); retry.add_argument('--grant', required=True)
    a = p.parse_args()
    if a.origin == 'worker':
        print('worker origin polling is disabled until its receipt path is admitted', file=sys.stderr)
        return 1
    bridge = Bridge(a.state, a.ledger, a.chain, a.plan, a.config, origin=a.origin)
    try:
        if a.command == 'ask':
            if not re.fullmatch(r'[1-9][0-9]*', a.attempt):
                raise Refused('invalid owner ask attempt')
            q = bridge.ask(a.key, a.question, attempt=int(a.attempt))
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
