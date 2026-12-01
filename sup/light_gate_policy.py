"""Shared chain-backed latest light authority and regular exclusion policy."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import re
import stat
from dataclasses import dataclass
import json
from pathlib import Path
from plan_records import sha

QUESTION='سؤال (20a) بصيغة أبسط: كل ما تصلّح وكيلة الطيار طلب دمج، تفحص الكود على جهازنا قبل ما ترفعه. الفحص الثقيل (الحالي) يشغّل كل الاختبارات على جهازنا ويوخذ 25 إلى 40 دقيقة وطلب واحد بكل مرة. الفحص الخفيف فحص سريع على الجهاز والاختبارات الكاملة تشتغل على GitHub بعد الرفع؛ أسرع بكثير بس ممكن تزيد الجولات اللي تفشل على GitHub وتصرف من دقائقه. وافقت قبل على الخفيف لطلب واحد بس. تبيه لكل الطلبات؟ (نعم / لا)'


def parse_exclusions(raw):
    codes=raw.decode('utf-8').splitlines()
    if any(not re.fullmatch(r'[A-Za-z0-9._-]+',c) for c in codes) or len(set(codes))!=len(codes):
        raise ValueError('invalid exclusion policy')
    return codes


def load_exclusions(path,read=None):
    path=Path(path);before=path.lstat()
    if not stat.S_ISREG(before.st_mode) or not before.st_mode & 0o444:
        raise ValueError('exclusion policy must be a readable regular file')
    raw=(read or (lambda p:p.read_bytes()))(path)
    after=path.lstat()
    if (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns)!=(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns) or path.read_bytes()!=raw:
        raise ValueError('exclusion policy changed during authorization')
    return parse_exclusions(raw)


def excluded_task(codes,code,title):
    if codes is None:return True
    identities=[code,*re.findall(r'\(([A-Za-z0-9._-]+)\)',title)]
    return any(x==c or x.startswith(c+'-') for x in identities for c in codes if x)


def authorized(owner,author,code,title,codes):
    if excluded_task(codes,code,title):return False
    blocks=owner.blocks()  # complete chain and checkpoint are verified first
    allowed=any(author in ('app/dependabot','dependabot[bot]') and span=='2242-2242' and
                sha(block.encode())=='8ffd5bcc9a2e2b6b6566e280cfd41eca2d2337155cdfd1683149106623d20988' for span,block in blocks)
    latest=[block for _,block in blocks if re.match(r'- [0-9TZ:-]+ OWNER chat LIGHT-GATE(?: |$)',block)]
    if latest:
        from plan_owner import CHAIN
        span=next(span for span,block in reversed(blocks) if block==latest[-1])
        owner.block('ledger:'+CHAIN.OWNER.match(latest[-1])[1]+'#L'+span.split('-')[0])
        pair=re.fullmatch(r'- [0-9TZ:-]+ OWNER chat LIGHT-GATE(?: TELEGRAM [^\n]+)? Question: «([^«»]+)» Answer verbatim: «([^«»]+)»\s*',latest[-1])
        allowed=bool(pair and pair[1]==QUESTION and pair[2].strip() in {'نعم','اعتمد','اعتمده','موافق','نعم اعتمده','نعم عمّمه','عمّمه'})
    return allowed


@dataclass(frozen=True)
class LightGateReceipt:
    author: str
    code: str
    title: str
    exclusions: tuple[str, ...] | None
    exclusions_available: bool
    authorized: bool
    key: str


def resolve_receipt(owner, author, code, title, codes):
    decision = authorized(owner, author, code, title, codes)
    exclusions = None if codes is None else tuple(codes)
    value = {
        'author': author,
        'code': code,
        'title': title,
        'exclusions': exclusions,
        'authorized': decision,
    }
    raw = json.dumps(
        value,
        sort_keys=True,
        separators=(',', ':'),
        allow_nan=False,
    ).encode('utf-8')
    return LightGateReceipt(
        author,
        code,
        title,
        exclusions,
        codes is not None,
        decision,
        sha(raw),
    )
