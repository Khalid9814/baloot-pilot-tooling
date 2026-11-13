#!/usr/bin/env python3
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
# Lesson 192 (owner 2026-11-10: "#1527 roadmap: I can't tell what is done and what remains; it should update first"): the old conductor
# generated the #1527 body and is stopped. This is the ONE generator of the #1527 roadmap body: source = codex-tasks/roadmap-current.json
# (verified statuses) + live GitHub (open PRs, today's merges). Rows whose task code / LR id appears in a merged PR title move to DONE.
# Usage: roadmap-body.py [--write]   (without --write: prints the body)
import json, subprocess, sys, datetime as dt, re, collections

R = "Khalid9814/baloot-platform"
RM = "/home/khalid/work/codex-tasks/roadmap-current.json"
TZ = dt.timezone(dt.timedelta(hours=3))

def gh(args):
    return subprocess.run(["gh"] + args, capture_output=True, text=True, check=True).stdout

rows = json.load(open(RM))
prs = json.loads(gh(["pr", "list", "-R", R, "--state", "all", "--limit", "400", "--json", "number,title,state,mergedAt,isDraft,labels"]))
merged = [p for p in prs if p["state"] == "MERGED"]
openp = [p for p in prs if p["state"] == "OPEN"]

# a row is DONE when a merged PR title names its id in parentheses or as a word (e.g. "(LR-141-RENEWAL-01)" counts only as progress)
def merged_for(rid):
    pat = re.compile(r"(?<![A-Za-z0-9-])" + re.escape(rid) + r"(?![A-Za-z0-9-])")
    return [p for p in merged if pat.search(p["title"])]

# Statuses come ONLY from roadmap-current.json (verified rows): many PR titles name a row id for a partial slice, so a merged PR
# naming an id is shown as progress, never auto-promoted to DONE (lesson 192 correction).
changed = False
progress = {r["id"]: merged_for(r["id"]) for r in rows}


# Owner 2026-11-10: the master plan is refreshed every 50 merges: after 50 merged PRs since the plan's base, raise ESCALATE-replan once.
try:
    S = "/home/khalid/work/baloot-autopilot3/baloot-state/"
    base = int(open(S + "master-plan.base-merged").read().strip() or 0)
    since = [p for p in merged if p["number"] > base]
    import os
    if len(since) >= 50 and not os.path.exists(S + "ESCALATE-replan") and not os.path.exists(S + f"replan-done-{base}"):
        open(S + "ESCALATE-replan", "w").write(f"replan master plan: {len(since)} merges since #{base} (owner rule: refresh every 50 merges)\n")
except Exception:
    pass

now = dt.datetime.now(TZ)
today = now.date()
mt = [p for p in merged if p.get("mergedAt") and dt.datetime.fromisoformat(p["mergedAt"].replace("Z", "+00:00")).astimezone(TZ).date() == today]
cnt = collections.Counter(r.get("new_status", "?") for r in rows)
AR = {"DONE": "منجز", "READY": "جاهز للتنفيذ", "BLOCKED": "ينتظر شرطاً", "OWNER": "قرار المالك", "SUPERSEDED": "مستبدل", "DUPLICATE": "مكرر", "UNVERIFIED": "غير متحقق"}
GROUPS = [("0-CI", "تخفيض CI"), ("1-#780", "سلسلة #780"), ("2-rules-v1.4", "قواعد v1.4"), ("3-design", "التصميم"), ("4-other", "البقية")]

L = []
L.append("# ROADMAP-LIVE — خارطة الإطلاق الحية")
L.append(f"**آخر تحديث:** {now:%Y-%m-%d %H:%M} الرياض · المصدر: `roadmap-current.json` (مراجعة 2026-11-10) + GitHub · يولّده `sup/roadmap-body.py` تلقائياً؛ لا تعدّل الجسم يدوياً. القرارات على التعليقات.")
L.append("")
L.append("## الملخص")
done = cnt.get("DONE", 0) + cnt.get("SUPERSEDED", 0) + cnt.get("DUPLICATE", 0)
L.append(f"- **منجز أو مغلق:** {done} من {len(rows)} · **جاهز للتنفيذ:** {cnt.get('READY',0)} · **ينتظر شرطاً:** {cnt.get('BLOCKED',0)} · **قرار المالك:** {cnt.get('OWNER',0)} · **غير متحقق:** {cnt.get('UNVERIFIED',0)}")
L.append(f"- **اندماجات اليوم:** {len(mt)}" + (" (" + ", ".join(f"#{p['number']}" for p in sorted(mt, key=lambda p: p['mergedAt'])) + ")" if mt else ""))
L.append("- **الأولوية:** تخفيض CI ← سلسلة #780 ← قواعد v1.4 ← التصميم ← البقية")
L.append("")
L.append("## يحتاج المالك الآن")
L.append("- **LR-134 — نص الشروط النهائي (عربي/إنجليزي):** Claude يجهّز قائمة ما بقي غير معتمد، ثم تعتمدها.")
L.append("- محجوز للمالك عند وصوله (لا سؤال الآن): تفعيل rules-v1.4 (محسوم: عند الاكتمال) · فروق .github القادمة بالفرق الدقيق · خطوات الإطلاق LR-059/061/063/064/065/102/133/164/166/183.")
L.append("")
L.append("## الطلبات المفتوحة الآن")
L.append("| PR | الحالة | العنوان |")
L.append("|---|---|---|")
for p in sorted(openp, key=lambda p: p["number"]):
    st = [l["name"].replace("autopilot:", "") for l in p["labels"] if l["name"].startswith("autopilot:")]
    L.append(f"| #{p['number']} | {'مسودة' if p['isDraft'] else 'جاهز'} · {', '.join(st) or '-'} | {p['title'][:90]} |")
L.append("")
for g, name in GROUPS:
    gr = [r for r in rows if r.get("priority_group") == g]
    if not gr: continue
    c = collections.Counter(r.get("new_status") for r in gr)
    gd = c.get("DONE", 0) + c.get("SUPERSEDED", 0) + c.get("DUPLICATE", 0)
    L.append(f"<details{' open' if g < '4' else ''}><summary><b>{name}</b> — منجز {gd} من {len(gr)} · جاهز {c.get('READY',0)} · ينتظر {c.get('BLOCKED',0)} · مالك {c.get('OWNER',0)}</summary>")
    L.append("")
    L.append("| البند | العنوان | الحالة | الدليل / الخطوة التالية |")
    L.append("|---|---|---|---|")
    order = {"READY": 0, "OWNER": 1, "BLOCKED": 2, "UNVERIFIED": 3, "DONE": 4, "SUPERSEDED": 5, "DUPLICATE": 6}
    for r in sorted(gr, key=lambda r: (order.get(r.get("new_status"), 9), r["id"])):
        ev = r.get("next_action") if r.get("new_status") not in ("DONE", "SUPERSEDED", "DUPLICATE") else "; ".join(r.get("evidence", [])[-1:])
        ev = (ev or "").replace("|", "/").replace("\n", " ")[:140]
        pr_ = progress.get(r["id"]) or []
        if pr_ and r.get("new_status") not in ("DONE", "SUPERSEDED", "DUPLICATE"): ev += " · PRs: " + ", ".join(f"#{p['number']}" for p in pr_[:4])
        L.append(f"| {r['id']} | {r.get('title','')[:70].replace('|','/')} | {AR.get(r.get('new_status'), r.get('new_status'))} | {ev} |")
    L.append("")
    L.append("</details>")
    L.append("")
body = "\n".join(L)
if "--write" in sys.argv:
    open("/tmp/roadmap-body.md", "w").write(body)
    subprocess.run(["gh", "issue", "edit", "1527", "-R", R, "--body-file", "/tmp/roadmap-body.md"], check=True, capture_output=True)
    print(f"written {len(body)} chars; rows moved to DONE: {changed}")
else:
    print(body)
