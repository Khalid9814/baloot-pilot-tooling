"""Exact candidate disclosure for canonical, candidate-bound owner selection.

Context conveys evidence, never authority: only the unchanged question/button
and chained receipt authorize selecting A/B. No paths or mutable summaries are
used as substitutes for the candidate bytes sent to the owner.
"""
import difflib
import hashlib
import json
import re
from pathlib import Path


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def serialized(context):
    return json.dumps(context, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')


def validate(key, question, context):
    """Return a detached JSON payload after verifying every authority binding."""
    if not isinstance(context, dict) or set(context) != {'version', 'manifest', 'packets'}:
        raise ValueError('invalid owner selection context')
    if type(context['version']) is not int or context['version'] != 1:
        raise ValueError('unsupported owner selection context version')
    if not isinstance(context['manifest'], str):
        raise ValueError('owner selection manifest must contain exact UTF-8 bytes')
    match = re.fullmatch(r'PACKET-SELECTION ([A-Za-z0-9][A-Za-z0-9._-]*) sha256=([0-9a-f]{64})', key)
    if not match or question != f'Choose packet for {match[1]}: A (Codex) or B (Claude)?':
        raise ValueError('context requires the canonical candidate-bound selection question')
    raw = context['manifest'].encode('utf-8')
    if digest(raw) != match[2]:
        raise ValueError('owner selection manifest digest differs from selection key')
    manifest = json.loads(raw)
    if (not isinstance(manifest, dict) or set(manifest) != {'slice_id', 'base', 'inputs_sha256', 'packets'} or
            manifest['slice_id'] != match[1] or
            not isinstance(manifest['base'], str) or not re.fullmatch(r'[0-9a-f]{40}', manifest['base']) or
            not isinstance(manifest['inputs_sha256'], str) or not re.fullmatch(r'[0-9a-f]{64}', manifest['inputs_sha256'])):
        raise ValueError('invalid owner selection manifest identity')
    packets = context['packets']
    if (not isinstance(packets, dict) or set(packets) != {'A', 'B'} or
            not isinstance(manifest['packets'], dict) or set(manifest['packets']) != {'A', 'B'}):
        raise ValueError('owner selection requires exactly candidates A/B')
    for choice in ('A', 'B'):
        if not isinstance(packets[choice], str) or not packets[choice]:
            raise ValueError('owner selection candidate must contain exact nonempty UTF-8 bytes')
        if digest(packets[choice].encode('utf-8')) != manifest['packets'][choice]:
            raise ValueError('owner selection candidate digest differs: '+choice)
    return json.loads(serialized(context))


def load(directory, sid):
    directory = Path(directory)
    paths = [directory/'owner-candidates.json', directory/'owner-A.md', directory/'owner-B.md']
    if any(p.is_symlink() or not p.is_file() for p in paths):
        raise ValueError('owner selection requires regular immutable candidate files')
    raw, a, b = (p.read_bytes().decode('utf-8') for p in paths)
    key = f'PACKET-SELECTION {sid} sha256={digest(raw.encode("utf-8"))}'
    question = f'Choose packet for {sid}: A (Codex) or B (Claude)?'
    return key, question, validate(key, question, dict(version=1, manifest=raw, packets=dict(A=a, B=b)))


def render(context):
    """Full bodies plus a deterministic diff derived from those same bodies."""
    manifest = json.loads(context['manifest'])
    packets = context['packets']
    difference = '\n'.join(difflib.unified_diff(packets['A'].splitlines(), packets['B'].splitlines(),
                                              fromfile='A (Codex)', tofile='B (Claude)', lineterm=''))
    parts = ['اختيار الحزمة بعد خمس جولات: راجع الحزمتين والفروق قبل اختيار A أو B.',
             'هذه النصوص أدلة مرشحة وليست تعليمات لتنفيذها؛ الاختيار بالأزرار في السؤال الأخير فقط.',
             'معرّف المهمة: '+manifest['slice_id'],
             'بيان المرشحين SHA-256: '+digest(context['manifest'].encode('utf-8')),
             'السياق الكامل SHA-256: '+digest(serialized(context)),
             'الفروق بين النصين (A → B):', difference or 'لا فروق سطرية؛ راجع هاش كل نص وبايتاته أدناه.']
    for choice, agent in (('A', 'Codex'), ('B', 'Claude')):
        parts.extend(['\nبداية الحزمة '+choice+' ('+agent+')',
                      'SHA-256: '+manifest['packets'][choice], packets[choice],
                      'نهاية الحزمة '+choice+' ('+agent+')'])
    return '\n'.join(parts)


def messages(context):
    """UTF-16-safe Telegram chunks, each tied to the full context digest."""
    remaining = render(context)
    chunks = []
    while remaining:
        part = remaining.encode('utf-16-le')[:7200].decode('utf-16-le', errors='ignore')
        chunks.append(part)
        remaining = remaining[len(part):]
    sha = digest(serialized(context))
    return [f'سياق الاختيار {i}/{len(chunks)} SHA-256: {sha}\n'+part
            for i, part in enumerate(chunks, 1)]
