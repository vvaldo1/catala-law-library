#!/usr/bin/env python3
"""Check the EIC Table breakpoint rule against the 2024, 2025 and 2026 IRS EIC Tables.

Research record, not law code: it recomputes each printed cell of
tests/official/fixtures/eitc_table_<year>.json from § 32(a)-(b) at the bracket midpoint (exact
fractions, rounded half up to the dollar, Rev. Proc. maximum credit) under
three rules and counts mismatches. Adopted in laws/federal/eitc/eitc.catala_en:
a bracket with the earned income amount or threshold phaseout amount strictly
inside it shows the maximum credit. Each split cell is checked at its lower part.
"""
import json
from fractions import Fraction as F
from pathlib import Path

ROOT = str(Path(__file__).resolve().parent.parent / "tests" / "official" / "fixtures" / "eitc_table_{}.json")
# 26 U.S.C. § 32(b)(1): credit and phaseout percentages
CP = [F("0.0765"), F("0.34"), F("0.40"), F("0.45")]
PP = [F("0.0765"), F("0.1598"), F("0.2106"), F("0.2106")]
# Rev. Proc. 2023-34 § 3.06; Rev. Proc. 2024-40 § 2.06; Rev. Proc. 2025-32 § 4.06. Order: 0,1,2,3 children.
P = {
    2024: dict(eia=[8260, 12390, 17400, 17400], mx=[632, 4213, 6960, 7830],
               ps={"single": [10330, 22720, 22720, 22720], "mfj": [17250, 29640, 29640, 29640]},
               pe={"single": [18591, 49084, 55768, 59899], "mfj": [25511, 56004, 62688, 66819]}),
    2025: dict(eia=[8490, 12730, 17880, 17880], mx=[649, 4328, 7152, 8046],
               ps={"single": [10620, 23350, 23350, 23350], "mfj": [17730, 30470, 30470, 30470]},
               pe={"single": [19104, 50434, 57310, 61555], "mfj": [26214, 57554, 64430, 68675]}),
    2026: dict(eia=[8680, 13020, 18290, 18290], mx=[664, 4427, 7316, 8231],
               ps={"single": [10860, 23890, 23890, 23890], "mfj": [18140, 31160, 31160, 31160]},
               pe={"single": [19540, 51593, 58629, 62974], "mfj": [26820, 58863, 65899, 70244]}),
}


def rnd(x):
    return int(x + F(1, 2))  # half up, x >= 0


def at(p, fs, k, mid):
    return max(0, rnd(min(CP[k] * min(mid, p["eia"][k]), p["mx"][k] - PP[k] * max(0, mid - p["ps"][fs][k]))))


def predict(p, fs, k, low, high, rule):
    if rule:
        for bp in (p["eia"][k], p["ps"][fs][k]):
            if rule(low, high, bp):
                return p["mx"][k]
    return at(p, fs, k, F(low + high, 2))


def cells(year):
    d = json.load(open(ROOT.format(year)))
    splits = {(s["at_least"], s["column"]): s for s in d["footnote_splits"]}
    for row in d["rows"]:
        low, high = row[0], row[1]
        for col, v in zip(d["columns"], row[2:]):
            if v is None:
                s = splits[(low, col)]
                yield col, low, s["split_at"], s["credit_below_split"]
            else:
                yield col, low, high, v


RULES = {
    "none (current midpoint convention)": None,
    "breakpoint in [low, high)": lambda lo, hi, bp: lo <= bp < hi,
    "breakpoint strictly inside (low < bp < high)": lambda lo, hi, bp: lo < bp < hi,
}
for name, rule in RULES.items():
    print(f"== rule: {name}")
    for year in (2024, 2025, 2026):
        p = P[year]
        bad = []
        n = 0
        for col, low, high, v in cells(year):
            fs, k = col.split("_")
            n += 1
            got = predict(p, fs, int(k), low, high, rule)
            if got != v:
                bad.append((col, low, high, v, got))
        print(f"  {year}: {n} cells, {len(bad)} mismatches", bad[:20])
