import json, sys
from pathlib import Path
ROOT = str(Path(__file__).resolve().parents[4] / "tests/official/fixtures/eitc_table_%d.json")
# Worksheet A line 4 thresholds: Rev. Proc. 2023-34 / 2024-40 / 2025-32 sec. 3.06 (threshold phaseout amount)
THR = {2024: {"s": (10330, 22720), "m": (17250, 29640)},
       2025: {"s": (10620, 23350), "m": (17730, 30470)},
       2026: {"s": (10860, 23890), "m": (18140, 31160)}}
T = {y: json.load(open(ROOT % y)) for y in THR}

def table(y, st, n, x):
    d = T[y]; col = f"{'single' if st == 's' else 'mfj'}_{n}"
    for f in d["footnote_splits"]:
        if f["column"] == col and f["at_least"] <= x < f["but_less_than"]:
            return f["credit_below_split"] if x < f["split_at"] else f["credit_at_or_above_split"]
    for r in d["rows"]:
        if r[0] <= x < r[1]:
            v = r[2 + d["columns"].index(col)]
            assert isinstance(v, int), (y, col, x, v)
            return v
    return 0

def credit(y, st, n, earned, agi):
    l2 = table(y, st, n, earned)
    if agi == earned or agi < THR[y][st][1 if n else 0]:
        return l2
    return min(l2, table(y, st, n, agi))

# (id, person, year, status, qualifying children, earned, AGI, recorded credit); worked out from the prompts by hand
C = [
 ("001","marisol",2025,"s",0,9870,9870,649),
 ("002","desmond",2026,"s",1,21340,21340,4427),
 ("003","oyelaran",2025,"m",2,38615,38925,5371),
 ("004","priyanka",2026,"s",3,29780,31930,6539),
 ("005","halvard",2025,"s",0,11524,11524,580),
 ("006","teodoro",2026,"m",1,33480,34120,3953),
 ("007","beatriz",2025,"s",2,8740,8740,3490),
 ("008","gunnar",2026,"s",0,15680,15680,296),
 ("009","ilse",2026,"m",0,19880,19975,524),
 ("010","corinne",2026,"s",1,37260,37260,2288),
 ("011","yusuf",2025,"s",0,14200,14200,373),
 ("012","ingrid",2025,"s",1,26310,26310,3853),
 ("013","leopold",2026,"s",0,19539,19539,2),
 ("014","hyacinth",2026,"s",0,19540,19540,0),
 ("015","ezekiel",2025,"m",3,68674,68674,3),
 ("016","casimir",2025,"m",3,68675,68675,0),
 ("017","rosalind",2025,"s",1,23349,23349,4328),
 ("018","fitzgerald",2025,"s",1,23350,23350,4324),
 ("019","anselm",2026,"m",2,18289,18289,7316),
 ("020","viveka",2025,"s",1,19500,31450,3030),
 ("023","barnaby",2026,"s",0,6210,6210,476),
 ("024","philippa",2026,"s",1,12450,12450,4242),
 ("025","thelonius",2025,"s",0,17000,17000,159),
 ("026","nadia",2025,"s",1,11300,11300,3851),
 ("026","ursula",2025,"s",0,34800,34800,0),
 ("027","emeric",2026,"s",1,28450,28450,3694),
 ("027","solveig",2026,"s",0,19900,19900,0),
 ("028","ottilie",2025,"s",1,17650,17650,4328),
 ("028","bram",2025,"s",0,31200,31200,0),
 ("029","rosamund",2026,"s",1,30950,30950,3295),
 ("029","philomena",2026,"s",0,26700,26700,0),
 ("030","cornelius",2025,"s",1,39400,39400,1759),
 ("030","linnea",2025,"s",0,15800,15800,251),
 ("031","wendeline",2026,"s",2,21000,27000,6656),
 ("031","dorian",2026,"s",0,25500,25500,0),
 ("032","henrietta",2025,"s",2,18300,18300,7152),
 ("032","ignatius",2025,"s",0,42000,42000,0),
 ("033","clementine",2026,"s",1,33000,33000,2967),
 ("033","imelda",2026,"s",0,20400,20400,0),
 ("034","leofric",2025,"s",1,24000,27100,3725),
 ("034","marguerite",2025,"s",0,26500,26500,0),
 ("035 ssn","cosima",2025,"s",1,16400,16400,4328),
 ("035 no ssn","cosima",2025,"s",0,16400,16400,205),
 ("036 ssn","hollis",2026,"s",0,11800,11800,590),
 ("037 student","gwendolyn",2025,"s",1,27900,27900,3597),
 ("037 not","gwendolyn",2025,"s",0,27900,27900,0),
 ("038 disabled","benedikt",2026,"s",1,14750,14750,4427),
 ("038 not","benedikt",2026,"s",0,14750,14750,365),
 ("040 >6mo","mireille",2026,"s",0,12600,12600,529),
 ("041 apart","annika",2025,"s",1,20700,20700,4328),
 ("043 student","reinhold",2026,"m",2,41250,41250,5186),
 ("043 not","reinhold",2026,"m",1,41250,41250,2811),
 ("044","osvaldo",2025,"s",0,13900,16300,213),
 ("045","perpetua",2026,"s",1,24600,28200,3734),
 ("046","achille",2025,"m",2,36000,40800,4971),
 ("047","evander",2026,"s",0,9400,10150,664),
 ("048","florentyna",2025,"s",0,11000,11000,618),
 ("049","gideon",2024,"s",2,23750,23750,6738),
 ("050","honoria",2025,"s",1,25400,25400,3996),
 ("051","isidore",2026,"s",0,12300,13500,460),
 ("052","jolyon",2026,"m",0,16800,17250,664),
 ("053","leocadia",2026,"s",3,31400,33400,6223),
]
bad = 0
for sid, who, y, st, n, e, a, rec in C:
    mine = credit(y, st, n, e, a)
    flag = "" if mine == rec else "  <-- DIFFERS"
    bad += bool(flag)
    print(f"{sid:13} {who:11} {y} {st}{n} earned {e:>6} agi {a:>6}: mine {mine:>5} recorded {rec:>5}{flag}")
print("differences:", bad, "of", len(C))
# self-check of the lookup against Rev. Proc. maxima and completed phaseouts
assert credit(2026, "s", 0, 8680, 8680) == 664 and credit(2026, "s", 0, 19540, 19540) == 0
assert credit(2025, "m", 3, 68675, 68675) == 0 and credit(2025, "s", 2, 17880, 17880) == 7152
