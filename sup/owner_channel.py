"""Read-only Telegram receipt and approval-mode enforcement for every Owner gate."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import hashlib
import json
import os
from pathlib import Path
import re
import stat

# LIBRARY_ADMISSION: Binding schema validation | jsonschema@4.10.3 | Draft202012Validator |
#     installed validators.py receipt and versioned validate docs checked 2026-11-25 | sup/owner_channel.py
# LIBRARY_ADMISSION: Evidence JSON parsing | Python 3.12 stdlib | json.loads(object_pairs_hook=...) |
#     Python 3.12 json docs checked 2026-11-25 | sup/owner_channel.py
# LIBRARY_ADMISSION: Evidence digest verification | hashlib@3.12 | sha256 |
#     Python 3.12 hashlib docs checked 2026-11-25 | sup/owner_channel.py

MARKER = re.compile(r' TELEGRAM update_id=([0-9]+) message_id=([1-9][0-9]*) from=([1-9][0-9]*) raw_sha256=([0-9a-f]{64}) question_sha256=([0-9a-f]{64})(?= Question:)')
TEXT_REPLY_HINT = 'رُدّ على هذه الرسالة بنص جوابك'
MAX_TEXT_ANSWER = 2000
_MISSING = object()


def callback_answers(question):
    if re.fullmatch(r'Choose packet for [A-Za-z0-9][A-Za-z0-9._-]*: A \(Codex\) or B \(Claude\)\?', question):
        return {'A': 'A', 'B': 'B'}
    # Authority prompts are button questions only when their complete canonical
    # identity is present. Their consumers still independently verify authority.
    if re.fullmatch(r'توافق على تعديل \.github في #[1-9][0-9]* head=[0-9a-f]{12} diff=[0-9a-f]{12}؟', question):
        return {'a': 'اعتمد', 'r': 'لا'}
    if re.fullmatch(r'Squash published history for [A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]* #[1-9][0-9]* head=[0-9a-f]{40}\?', question):
        return {'a': 'اعتمد', 'r': 'لا'}
    # Closed answer forms come from the question, never its routing key.
    if (re.fullmatch(r'(?:Approve |Authorize |Add to EXPECTED_FILES for |Continue repairs for |Merge #|تدمج #).+[?؟]', question) or
        re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]* (?:approve|authorize action)\?', question) or
        question.endswith('؟ (نعم / لا)')):
        return {'a': 'اعتمد', 'r': 'لا'}
    return {}


def question_message_matches(question, text):
    # Pre-upgrade free-text requests were sent without the hint (with buttons).
    if not isinstance(question, str) or not question: return False
    return text == question or (not callback_answers(question) and text == question+'\n\n'+TEXT_REPLY_HINT)


def correction_message_matches(root, pair, uid, mid, sender, text, block, read_file=None):
    """Accept only the consumed correction bound to this exact Telegram receipt."""
    path = root/'owner-telegram-state.json'
    try:
        if read_file is None:
            if path.is_symlink(): return False
            data = path.read_bytes()
        else:
            data = read_file(path)
        state = json.loads(data)
        from owner_telegram_parts.correction import INSTRUCTION
        key = pair[1].split(' TELEGRAM ', 1)[0]
        for q in state.get('questions', {}).values():
            bound = q.get('correction_binding', {})
            if (q.get('correction_used') is True and q.get('key') == key and
                    q.get('question') == pair[2] and q.get('message_id') == int(mid) and
                    q.get('chat_id') == int(sender) and bound.get('id') == q.get('id') and
                    bound.get('key') == key and bound.get('question_sha256') == q.get('question_sha256') and
                    bound.get('message_id') == int(mid) and bound.get('chat_id') == int(sender) and
                    q.get('correction_text_sha256') == bound.get('correction_text_sha256') and
                    hashlib.sha256(text.encode()).hexdigest() == bound.get('correction_text_sha256') and
                    INSTRUCTION in text and q.get('pending', {}).get('update_id') == int(uid) and
                    q.get('receipt', {}).get('block') == block):
                return True
    except (OSError, ValueError, TypeError, KeyError):
        return False
    return False


def text_answer(key, question, answer):
    from owner_record import safe_fields
    if callback_answers(question): raise ValueError('typed authority/choice answer refused')
    safe_fields(key, question, answer)
    # Acknowledgements are not substantive answers to a domain question. All
    # affirmative authority must use the exact callback contract shown with it.
    from plan_owner import AFFIRM
    non_substantive = AFFIRM | {'لا', 'no', 'nope', 'ok', 'okay', 'sure', 'fine', 'got it',
                                'sounds good', 'تمام', 'حسنا', 'حسنًا', 'اوكي', 'أوكي',
                                'لا بأس', 'لا شكرا', 'لا شكرًا', 'ماشي', 'بالضبط'}
    if answer.strip().rstrip('.!؟،').casefold() in non_substantive:
        raise ValueError('typed conversational answer refused')
    if len(answer.encode('utf-16-le'))//2 > MAX_TEXT_ANSWER:
        raise ValueError('typed answer too long')
    return answer


def state_root(state=None):
    return Path(state if state is not None else os.environ.get('OWNER_APPROVAL_STATE', Path(__file__).resolve().parent.parent/'baloot-state'))


def read(path):
    if path.is_symlink(): raise ValueError('symlinked owner channel evidence')
    return path.read_bytes()


def require(block, rows, state=None, read_file=None, selected_span=None):
    root = state_root(state)
    # Provider readers include mode, cutover and archives in admission snapshots.
    def raw(path, missing=_MISSING):
        if read_file is not None:
            return read_file(path, missing=None if missing is _MISSING else missing)
        if path.is_symlink(): raise ValueError('symlinked owner channel evidence')
        if not path.exists() and missing is not _MISSING:
            return missing
        return read(path)
    evidence_reader = read_file
    sidecar_raw = None
    binding_raw = None
    try:
        sidecar_path = root/'decision-owner-evidence.json'
        binding_path = root/'decision-owner-evidence.binding.json'
        if read_file is None:
            worker_publication = any(
                path.exists() or path.is_symlink() for path in (sidecar_path, binding_path))
        else:
            def probe_stores():
                stores = []
                provider = getattr(read_file, '__self__', None)
                inputs = getattr(provider, 'inputs', None)
                if isinstance(inputs, dict):
                    stores.append(inputs)
                for cell in getattr(read_file, '__closure__', ()) or ():
                    try:
                        value = cell.cell_contents
                    except ValueError:
                        continue
                    if isinstance(value, dict):
                        stores.append(value)
                return stores

            def probe(path):
                key = str(path)
                previous = [(store, key in store) for store in probe_stores()]

                def discard_absent_probe():
                    for store, existed in previous:
                        if not existed:
                            store.pop(key, None)

                try:
                    value = raw(path)
                except FileNotFoundError:
                    discard_absent_probe()
                    return None
                except KeyError as error:
                    if error.args == (key,):
                        discard_absent_probe()
                        return None
                    raise
                except ValueError as error:
                    if str(error) == f'input missing from snapshots: {path}':
                        discard_absent_probe()
                        return None
                    raise
                if value is None:
                    discard_absent_probe()
                return value
            sidecar_raw = probe(sidecar_path)
            binding_raw = probe(binding_path)
            worker_publication = sidecar_raw is not None or binding_raw is not None
        if worker_publication:
            if read_file is None:
                try:
                    sidecar_raw = raw(sidecar_path, missing=None)
                except (FileNotFoundError, KeyError):
                    sidecar_raw = None
                try:
                    binding_raw = raw(binding_path, missing=None)
                except (FileNotFoundError, KeyError):
                    binding_raw = None
            from decision_inventory import read_worker_evidence
            inventory_raw = raw(root/'decision-inventory.json', missing=None)
            if (not isinstance(sidecar_raw, bytes) or not isinstance(binding_raw, bytes) or
                    not isinstance(inventory_raw, bytes) or len(sidecar_raw) > 18 * 1024 * 1024 or
                    len(binding_raw) > 4096 or len(inventory_raw) > 1024 * 1024):
                raise ValueError('worker owner evidence invalid')
            from decision_inventory import _unique_json_object, _reject_json_constant
            from jsonschema import Draft202012Validator
            binding = json.loads(binding_raw, object_pairs_hook=_unique_json_object,
                                 parse_constant=_reject_json_constant)
            inventory = json.loads(inventory_raw, object_pairs_hook=_unique_json_object,
                                   parse_constant=_reject_json_constant)
            evidence = json.loads(sidecar_raw, object_pairs_hook=_unique_json_object,
                                  parse_constant=_reject_json_constant)
            binding_schema = {
                'type': 'object',
                'required': ['inventory_sha256', 'evidence_sha256'],
                'additionalProperties': False,
                'properties': {
                    'inventory_sha256': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
                    'evidence_sha256': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
                },
            }
            if (list(Draft202012Validator(binding_schema).iter_errors(binding)) or
                    binding['inventory_sha256'] != hashlib.sha256(inventory_raw).hexdigest() or
                    binding['evidence_sha256'] != hashlib.sha256(sidecar_raw).hexdigest()):
                raise ValueError('worker owner evidence invalid')
            record = dict(version=inventory.get('version'), generation=inventory.get('generation'),
                          files=inventory.get('files'), owner_evidence=evidence)
            validated = read_worker_evidence(root, record, read_file=read_file, locked=True)
            if validated['chain_rows'] != rows:
                raise ValueError('worker owner evidence invalid')
            receipts = validated['receipts']
            def evidence_reader(path, missing=None):
                if path.parent.name == 'owner-telegram':
                    return receipts.get(path.stem, missing)
                return raw(path, missing=missing)
        else:
            validated = None
    except (ImportError, OSError, ValueError, TypeError, KeyError, AttributeError,
            RecursionError) as error:
        if 'worker owner evidence invalid' in str(error):
            raise ValueError('worker owner evidence invalid') from error
        if sidecar_raw is not None or binding_raw is not None:
            raise ValueError('worker owner evidence invalid') from error
        raise
    mode = raw(root/'owner-approval-mode', b'both\n').decode().strip()
    if mode not in ('both', 'telegram-only'): raise ValueError('invalid owner approval mode')
    grandfathered = False
    if mode == 'telegram-only':
        boundary = json.loads(raw(root/'owner-approval-cutover.json'))
        n = boundary['rows']
        if type(n) is not int or n < 14 or n > len(rows) or rows[n-1][3] != boundary['head']:
            raise ValueError('invalid owner approval cutover anchor')
        grandfathered = any(r[1] == selected_span and json.loads(r[4]) == block for r in rows[:n])
    marker = MARKER.search(block)
    if not marker:
        if validated is not None:
            raise ValueError('worker owner evidence invalid')
        if ' TELEGRAM ' in block.split(' Question:', 1)[0]: raise ValueError('malformed TELEGRAM marker')
        if mode == 'telegram-only' and not grandfathered: raise ValueError('new owner block requires TELEGRAM channel')
        return
    uid, mid, sender, digest, qhash = marker.groups()
    path = root/'owner-telegram'/f'{uid}.json'
    if validated is None and read_file is None and path.parent.is_symlink():
        raise ValueError('symlinked Telegram archive directory')
    data = evidence_reader(path) if validated is not None else raw(path)
    if validated is None and read_file is None and (
            stat.S_IMODE(path.stat().st_mode) != 0o600 or path.stat().st_uid != os.getuid()):
        raise ValueError('unsafe Telegram archive permissions/owner')
    if hashlib.sha256(data).hexdigest() != digest: raise ValueError('Telegram archive sha256 mismatch')
    update = json.loads(data)
    typed = 'callback_query' not in update
    c = update['message'] if typed else update['callback_query']
    message = c['reply_to_message'] if typed else c['message']
    if (type(update['update_id']) is not int or update['update_id'] != int(uid) or
        type(c['from']['id']) is not int or c['from']['id'] != int(sender) or
        (typed and (type(c['chat']['id']) is not int or c['chat']['id'] != int(sender) or
                    type(c['message_id']) is not int or c['message_id'] <= int(mid))) or
        type(message['chat']['id']) is not int or message['chat']['id'] != int(sender) or
        type(message['message_id']) is not int or message['message_id'] != int(mid)):
        raise ValueError('Telegram archive identity mismatch')
    from plan_owner import PAIR
    pair = PAIR.fullmatch(block)
    question_ok = pair and question_message_matches(pair[2], message.get('text'))
    correction_ok = (pair and typed and correction_message_matches(
        root, pair, uid, mid, sender, message.get('text'), block, read_file=read_file))
    if not pair or hashlib.sha256(pair[2].encode()).hexdigest() != qhash or not (question_ok or correction_ok):
        raise ValueError('Telegram archived question mismatch')
    if typed:
        answer = text_answer(pair[1].split(' TELEGRAM ', 1)[0], pair[2], c['text'])
        if pair[3] != answer: raise ValueError('Telegram archived answer mismatch')
        return
    callback = re.fullmatch(r'ot:([0-9a-f]{32}):([arAB])', c['data'])
    answers = callback_answers(pair[2])
    if not callback or callback[2] not in answers or pair[3] != answers[callback[2]]:
        raise ValueError('Telegram archived answer mismatch')
