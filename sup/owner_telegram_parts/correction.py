"""Single-use correction binding for the A3-07 owner question."""
# LIBRARY_ADMISSION: correction hash | stdlib hashlib 3.12 | sha256/encode | docs receipt 2026-11-24 | correction.py
import hashlib

INSTRUCTION = 'إذا كان ردك السابق غير صالح، صحّحه بالرد على هذه الرسالة.'
INSTRUCTION_SHA256 = 'e16f17e7bfd3b92e64b8e27a74f0aa8bcfadaf36501280d0ba1eb82f5cb16f53'


def target(q):
    if 'clarification' in q:
        return False
    if q.get('pending', {}).get('kind') != 'text':
        return False
    clarification = q.get('clarification_parent')
    if clarification:
        return (isinstance(clarification, dict) and q.get('status') == 'answered' and
                q.get('key') == clarification.get('child_key') and
                q.get('question') == clarification.get('child_question') and
                q.get('question_sha256') == clarification.get('child_question_sha256'))
    from agreement_inputs import question_key
    question = q.get('question', '')
    return (question.startswith('LR119-F0: [missing-primary-source] ') and
            q.get('key') == question_key('LR119-F0', question))


def unusable(bridge, q):
    if not q.get('receipt'):
        return False
    try:
        if q.get('clarification_parent'):
            if not target(q):
                return False
            data = bridge.load()
            parent_rows = [row for row in data.get('questions', {}).values()
                           if row.get('id') == q['clarification_parent'].get('parent_id')]
            if len(parent_rows) != 1:
                return False
            binding = parent_rows[0].get('clarification', {})
            if (parent_rows[0].get('status') != 'answered' or
                    binding.get('child_key') != q.get('key') or
                    binding.get('parent_question_sha256') !=
                    q['clarification_parent'].get('parent_question_sha256')):
                return False
            from owner_telegram_parts.clarification import arabic_line
            return not arabic_line(q.get('pending', {}).get('answer', ''))
        if not target(q):
            return False
        from agreement_inputs import answered_inputs
        from plan_owner import Owner
        import json
        owner = Owner(json.loads(bridge.plan.read_text()), bridge.ledger.read_text,
                      bridge.chain.read_text, state=bridge.state)
        result = answered_inputs('LR119-F0', dict(open_questions=[q['question']], owner_instructions=[]), owner)
        return result['open_questions'] == [q['question']]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return False


def recovery_eligible(bridge, q, *, retry=False):
    """One-time bounded upgrade for an already answered target text question."""
    return (q.get('status') == 'answered' and q.get('pending', {}).get('kind') == 'text' and
            bool(q.get('receipt')) and not q.get('correction_used') and
            (retry or not q.get('correction_binding')) and target(q) and unusable(bridge, q))


def binding(bridge, q, sent_text):
    if INSTRUCTION not in sent_text or hashlib.sha256(INSTRUCTION.encode()).hexdigest() != INSTRUCTION_SHA256:
        raise bridge._owner_api.Refused('correction-instruction')
    return dict(id=q['id'], key=q['key'], question_sha256=q['question_sha256'],
                message_id=q['message_id'], chat_id=q['chat_id'],
                correction_text_sha256=hashlib.sha256(sent_text.encode()).hexdigest())


def accepts(bridge, q, reply, displayed):
    bound = q.get('correction_binding')
    if (not bound or q.get('correction_used') or not target(q) or
            (q.get('clarification_parent') and not unusable(bridge, q)) or
            bridge._owner_api.callback_answers(q['question'])):
        return False
    return (bound.get('id') == q.get('id') and bound.get('key') == q.get('key') and
            bound.get('question_sha256') == q.get('question_sha256') and
            bound.get('message_id') == q.get('message_id') == reply.get('message_id') and
            bound.get('chat_id') == q.get('chat_id') == reply.get('chat', {}).get('id') == bridge.chat and
            hashlib.sha256(displayed.encode()).hexdigest() == bound.get('correction_text_sha256') and
            displayed == reply.get('text'))
