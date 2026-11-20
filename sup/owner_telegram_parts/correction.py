"""Single-use correction binding for the A3-07 owner question."""
import hashlib

INSTRUCTION = 'إذا كان ردك السابق غير صالح، صحّحه بالرد على هذه الرسالة.'
INSTRUCTION_SHA256 = 'e16f17e7bfd3b92e64b8e27a74f0aa8bcfadaf36501280d0ba1eb82f5cb16f53'


def target(q):
    if q.get('pending', {}).get('kind') != 'text':
        return False
    from agreement_inputs import question_key
    question = q.get('question', '')
    return (question.startswith('LR119-F0: [missing-primary-source] ') and
            q.get('key') == question_key('LR119-F0', question))


def unusable(bridge, q):
    if not target(q) or not q.get('receipt'):
        return False
    try:
        from agreement_inputs import answered_inputs
        from plan_owner import Owner
        import json
        owner = Owner(json.loads(bridge.plan.read_text()), bridge.ledger.read_text,
                      bridge.chain.read_text, state=bridge.state)
        result = answered_inputs('LR119-F0', dict(open_questions=[q['question']], owner_instructions=[]), owner)
        return result['open_questions'] == [q['question']]
    except (OSError, ValueError, KeyError, TypeError):
        return False


def recovery_eligible(bridge, q):
    """One-time bounded upgrade for an already answered target text question."""
    return (q.get('status') == 'answered' and q.get('pending', {}).get('kind') == 'text' and
            bool(q.get('receipt')) and not q.get('correction_used') and
            not q.get('correction_binding') and target(q) and unusable(bridge, q))


def binding(bridge, q, sent_text):
    if INSTRUCTION not in sent_text or hashlib.sha256(INSTRUCTION.encode()).hexdigest() != INSTRUCTION_SHA256:
        raise bridge._owner_api.Refused('correction-instruction')
    return dict(id=q['id'], key=q['key'], question_sha256=q['question_sha256'],
                message_id=q['message_id'], chat_id=q['chat_id'],
                correction_text_sha256=hashlib.sha256(sent_text.encode()).hexdigest())


def accepts(bridge, q, reply, displayed):
    bound = q.get('correction_binding')
    if (not bound or q.get('correction_used') or not target(q) or
            bridge._owner_api.callback_answers(q['question'])):
        return False
    return (bound.get('id') == q.get('id') and bound.get('key') == q.get('key') and
            bound.get('question_sha256') == q.get('question_sha256') and
            bound.get('message_id') == q.get('message_id') == reply.get('message_id') and
            bound.get('chat_id') == q.get('chat_id') == reply.get('chat', {}).get('id') == bridge.chat and
            hashlib.sha256(displayed.encode()).hexdigest() == bound.get('correction_text_sha256') and
            displayed == reply.get('text'))
