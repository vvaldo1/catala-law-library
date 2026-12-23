import json, runpy, contextlib, io
from pathlib import Path
HERE = Path(__file__).resolve().parent
with contextlib.redirect_stdout(io.StringIO()):
    C = runpy.run_path(str(HERE / "verify.py"))["C"]
d = json.load(open(HERE.parent / "scenarios.json"))
S = {s["id"]: s for s in d["scenarios"]}
for sid, who, y, st, n, e, a, rec in C:
    if "heldout-" + sid[:3] not in S: continue  # 012 was removed as contested (eval/scenarios/heldout_removed/)
    s = S["heldout-" + sid[:3]]
    ppl = {p["id"]: p for p in s["household"]["people"]}
    p = ppl[who]
    if st == "m":
        spouse = p["tax_return"]["joint_with"]; q = ppl[spouse]
        inc = [p.get("income", {}), q.get("income", {})]; agi = p.get("agi")
    else:
        inc = [p.get("income", {})]; agi = p.get("agi")
    w = sum(i.get("wages", 0) for i in inc); se = sum(i.get("self_employment", 0) for i in inc)
    if agi != a or w + se not in (e, e + 876):
        print("CHECK", sid, who, "agi", agi, "mine", a, "wages+se", w + se, "earned mine", e, inc)
    if s["tax_year"] != y: print("YEAR", sid)
print("done")
for s in d["scenarios"]:
    for p in s["household"]["people"]:
        t = p.get("tax_return", {}); m = p.get("marital", {})
        print(s["id"][-3:], p["id"], p.get("age_at_end_of_year"), "ssn" if p.get("valid_ssn") else "NOSSN" if "valid_ssn" in p else "ssn?",
              "us" if p.get("us_citizen_or_national") else "?", p.get("months_main_home_in_united_states"),
              "stu" if p.get("full_time_student") else "", "dis" if p.get("permanently_and_totally_disabled") else "",
              {k: v for k, v in m.items() if v not in (False,)} if m else "", t.get("claims_as_qualifying_child", ""), t.get("joint_with", ""),
              "fees" if p.get("claims_foreign_earned_income_exclusion") else "")
