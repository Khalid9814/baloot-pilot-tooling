import shutil, time
p = "/home/khalid/work/baloot-autopilot3/mergegate.sh"; s = open(p).read()
start = s.index("  # 4. OWNER DECISION 2026-11-04 ~12:15Z")
end = s.index("  # 1a. Independent review on THIS exact sha")
new = """  # 4. (Aqar-only, removed for Baloot by the supervisor 2026-11-07) Aqar's owner decision 2026-11-04 blocks merges on its NIGHTLY
  #    Security Scans run. Baloot has no such owner decision and no security-scans.yml on main (the API answered 404, which held #1676).
  #    Baloot merges rely on AGENTS: every required check from the live ruleset plus every other check reported on the exact head.
"""
shutil.copy(p, p + ".bak-nightly" + time.strftime("%H%M")); open(p, "w").write(s[:start] + new + s[end:]); print("ok")
