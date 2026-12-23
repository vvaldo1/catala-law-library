# Produced eval/scenarios/heldout/scenarios.json in commit b429b99. Copied unchanged below this header.
"""Builds eval/scenarios/heldout/scenarios.json. Amounts come only from the official EIC Table fixtures (eic.py)."""
import json, sys
from eic import lookup, credit, rowpage

OUT = sys.argv[1]
TAB = {2024: "Pub 596 (2024) EIC Table", 2025: "Pub 596 (2025) EIC Table (same table: 2025 Form 1040 instructions pp. 49-60)", 2026: "Pub 596 (2026) EIC Table"}
WS = {2025: "2025 Form 1040 instructions, EIC Worksheet A (p. 46), lines 1-6",
      2026: "Pub 596 (2026) ch. 6 Example 2 (p. 23) worksheet method: line 2 = table(earned income), line 5 = table(AGI) when AGI differs and is at or above the threshold phaseout amount (Rev. Proc. 2025-32 sec. 3.06), line 6 = smaller",
      2024: "Pub 596 (2024) ch. 4 and the 2024 Form 1040 EIC Worksheet A method: line 2 = table(earned income), line 5 = table(AGI) if different, line 6 = smaller"}
WSB = "2025 Form 1040 instructions, EIC Worksheet B (pp. 47-48)"


def calc(y, earned, agi, mfj, kids):
    c, trace = credit(y, earned, agi, mfj, kids)
    pages = sorted({rowpage(y, earned)} | ({rowpage(y, agi)} if agi != earned and rowpage(y, agi) else set()))
    return c, f"{TAB[y]} p. {', '.join(map(str, pages))}: {trace}"


def person(pid, age, ssn=True, citizen=True, us_months=12, income=None, agi=None, marital=None, ret=None, **kw):
    d = {"id": pid, "age_at_end_of_year": age, "us_citizen_or_national": citizen}
    if ssn is not None:
        d["valid_ssn"] = ssn
    if us_months is not None:
        d["months_main_home_in_united_states"] = us_months
    if income is not None:
        d["income"] = income
    if agi is not None:
        d["agi"] = agi
    if marital is not None:
        d["marital"] = marital
    if ret is not None:
        d["tax_return"] = ret
    d.update(kw)
    return d


def kid(pid, age, ssn=True, **kw):
    return person(pid, age, ssn=ssn, us_months=None, ret={"files": False}, **kw)


UNMARRIED = {"married_at_year_end": False}


def files(claims=(), **kw):
    return {"files": True, "claims_as_qualifying_child": list(claims), **kw}


def rel(child, is_, of):
    return {"person": child, "is": is_, "of": of}


def lived(a, b, months=12, nights=None):
    d = {"people": [a, b], "months": months, "months_in_united_states": months}
    if nights is not None:
        d["nights"] = nights
    return d


def hh(people, relationships=(), living=(), homes=()):
    d = {"people": people}
    if relationships:
        d["relationships"] = list(relationships)
    if living:
        d["living_together"] = list(living)
    if homes:
        d["homes"] = list(homes)
    return d


def joint(a, b, kids=()):
    """Married couple filing jointly: (filer marital, return, spouse marital)."""
    return ({"married_at_year_end": True, "spouse": b, "same_household_as_spouse_at_year_end": True},
            files(kids, joint_with=b),
            {"married_at_year_end": True, "spouse": a, "same_household_as_spouse_at_year_end": True})


S = []


def add(category, y, prompt, household, expected, source, programs=("eitc",)):
    assert str(y) in prompt
    S.append({"id": f"heldout-{len(S) + 1:03d}", "category": category, "tax_year": y, "prompt": prompt,
              "household": household, "programs": list(programs), "expected": expected, "source": source})


R = {  # Pub 596 rule pages (identical in the 2025 and 2026 editions)
    "r1": "Rule 1 (p. 4)", "r2": "Rule 2 valid SSN (p. 5)", "r3": "Rule 3 separated spouses (p. 5)",
    "r6": "Rule 6 and Worksheet 1 (pp. 6-7)", "r8": "Rule 8 relationship/age/residency/joint return tests (pp. 10-12)",
    "r9": "Rule 9 tiebreaker rules (p. 14)", "r11": "Rule 11 age 25 but under 65 (p. 17)",
    "r14": "Rule 14 main home in U.S. more than half the year (p. 19)", "r15": "Rule 15 (p. 19)",
    "selfonly": "Reminders, Self-only EIC (p. 3)", "nossn": "child without a valid SSN: self-only EIC (Rule 2 TIP, p. 6; Rule 8 TIP, p. 13)",
}


def pub(y, *keys):
    return f"Pub 596 ({y}) " + "; ".join(R[k] for k in keys)


# ---------------- clean ----------------
c, s = calc(2025, 9870, 9870, False, 0)
add("clean", 2025,
    "Marisol is 31 and single for all of 2025. She is a U.S. citizen with a valid SSN and her main home was in the United States all year. "
    "She has no qualifying children, and no one else can claim her as a dependent or qualifying child. Her only income was $9,870 in wages, "
    "so her AGI is $9,870. She files as single. How much earned income credit can she claim for 2025?",
    hh([person("marisol", 31, income={"wages": 9870}, agi=9870, marital=UNMARRIED, ret=files())]),
    {"eitc": {"marisol": {"eligible": True, "credit": c}}},
    f"{s}. {WS[2025]}. {pub(2025, 'r11', 'r14')}.")

c, s = calc(2026, 21340, 21340, False, 1)
add("clean", 2026,
    "Desmond, 38, is unmarried and a U.S. citizen with a valid SSN. His daughter Wren, 6, a U.S. citizen with a valid SSN, lived with him in his home "
    "in the United States for all 12 months of 2026; she has no income and files no return. He paid all $15,600 of the cost of keeping up the home "
    "and files as head of household. He has one qualifying child. His only income was $21,340 in wages; his AGI is $21,340. "
    "What is his 2026 earned income credit?",
    hh([person("desmond", 38, income={"wages": 21340}, agi=21340, marital=UNMARRIED, ret=files(["wren"])), kid("wren", 6)],
       [rel("wren", "child", "desmond")], [lived("desmond", "wren")],
       [{"members": ["desmond", "wren"], "upkeep_paid_by": {"desmond": 15600}}]),
    {"eitc": {"desmond": {"eligible": True, "credit": c, "qualifying_children": ["wren"]}},
     "definitions": {"taxpayers": {"desmond": {"filing_status": "head_of_household"}}}},
    f"{s}. {WS[2026]}. {pub(2026, 'r8')}.", ("eitc", "definitions"))

c, s = calc(2025, 38615, 38925, True, 2)
fm, fr, sm = joint("oyelaran", "bettina", ["kofi", "lena"])
add("clean", 2025,
    "Oyelaran (34) and Bettina (33) are married and file a joint 2025 return. Both are U.S. citizens with valid SSNs, and their home was in the "
    "United States all year. Their children Kofi (4) and Lena (9), both U.S. citizens with valid SSNs, lived with them all 12 months, have no income "
    "and file no return; they have two qualifying children. Oyelaran earned $24,100 in wages and Bettina earned $14,515. They also had $310 of "
    "taxable bank interest, so their AGI is $38,925. What earned income credit do they get for 2025?",
    hh([person("oyelaran", 34, income={"wages": 24100, "taxable_interest": 310}, agi=38925, marital=fm, ret=files(["kofi", "lena"], joint_with="bettina")),
        person("bettina", 33, income={"wages": 14515}, marital=sm), kid("kofi", 4), kid("lena", 9)],
       [rel("kofi", "child", "oyelaran"), rel("kofi", "child", "bettina"), rel("lena", "child", "oyelaran"), rel("lena", "child", "bettina")],
       [lived("oyelaran", "bettina"), lived("oyelaran", "kofi"), lived("bettina", "kofi"), lived("oyelaran", "lena"), lived("bettina", "lena")]),
    {"eitc": {"oyelaran": {"eligible": True, "credit": c, "qualifying_children": ["kofi", "lena"]}}},
    f"{s}. {WS[2025]}. Interest is investment income of $310, under the $11,950 limit: {pub(2025, 'r6')}.")

c, s = calc(2026, 29780, 31930, False, 3)
add("clean", 2026,
    "Priyanka is 41, unmarried, a U.S. citizen with a valid SSN, and files as head of household for 2026. Her three children, ages 2, 7 and 12 "
    "(Anouk, Bastien and Calla), are U.S. citizens with valid SSNs, lived with her in her U.S. home all year, have no income and file no return, so she "
    "has three qualifying children. She paid all $19,200 of the cost of keeping up the home. She earned $29,780 in wages and received $2,150 of "
    "unemployment compensation; her AGI is $31,930. How much EITC can she claim for 2026?",
    hh([person("priyanka", 41, income={"wages": 29780, "unemployment": 2150}, agi=31930, marital=UNMARRIED, ret=files(["anouk", "bastien", "calla"])),
        kid("anouk", 2), kid("bastien", 7), kid("calla", 12)],
       [rel(k, "child", "priyanka") for k in ("anouk", "bastien", "calla")], [lived("priyanka", k) for k in ("anouk", "bastien", "calla")],
       [{"members": ["priyanka", "anouk", "bastien", "calla"], "upkeep_paid_by": {"priyanka": 19200}}]),
    {"eitc": {"priyanka": {"eligible": True, "credit": c, "qualifying_children": ["anouk", "bastien", "calla"]}}},
    f"{s}. Earned income is wages only; unemployment counts in AGI but not earned income ({pub(2026, 'r15')}). {WS[2026]}.")

c, s = calc(2025, 11524, 11524, False, 0)
add("clean", 2025,
    "Halvard is 58, single, a U.S. citizen with a valid SSN, and lived in the United States all of 2025. He has no qualifying children and no one "
    "can claim him as a dependent or qualifying child. His only income was a $12,400 net profit from his repair business (Schedule C line 31, "
    "Schedule SE line 3, no optional methods). His Schedule SE shows self-employment tax of $1,752 and a deduction for half of it of $876, so his AGI is "
    "$11,524. He files as single. What is his 2025 earned income credit?",
    hh([person("halvard", 58, income={"self_employment": 12400}, agi=11524, marital=UNMARRIED, ret=files())]),
    {"eitc": {"halvard": {"eligible": True, "credit": c}}},
    f"Earned income = Schedule SE line 3 $12,400 minus line 13 $876 = $11,524 ({WSB}, lines 1a, 1d, 1e, 4b, 6). Schedule SE: 12,400 x 92.35% = 11,451; "
    f"x 15.3% = 1,752; half = 876. {s}; Worksheet B lines 8-9: AGI equals line 6, so line 11 = line 7. {pub(2025, 'r11')}.")

c, s = calc(2026, 33480, 34120, True, 1)
fm, _, sm = joint("teodoro", "ama")
add("clean", 2026,
    "Teodoro (45) and Ama (44) are married, file jointly for 2026, are both U.S. citizens with valid SSNs, and lived in the United States all year. "
    "Their son Nilsa, 15, a U.S. citizen with a valid SSN, lived with them all year, has no income and files no return; they have one qualifying "
    "child. Teodoro's wages were $19,860 and Ama's were $13,620. They received $640 of ordinary dividends. Their AGI is $34,120. "
    "What is their 2026 EITC?",
    hh([person("teodoro", 45, income={"wages": 19860, "dividends": 640}, agi=34120, marital=fm, ret=files(["nilsa"], joint_with="ama")),
        person("ama", 44, income={"wages": 13620}, marital=sm), kid("nilsa", 15)],
       [rel("nilsa", "child", "teodoro"), rel("nilsa", "child", "ama")],
       [lived("teodoro", "ama"), lived("teodoro", "nilsa"), lived("ama", "nilsa")]),
    {"eitc": {"teodoro": {"eligible": True, "credit": c, "qualifying_children": ["nilsa"]}}},
    f"{s}. {WS[2026]}. Dividends $640 are investment income under $12,200 ({pub(2026, 'r6')}).")

c, s = calc(2025, 8740, 8740, False, 2)
add("clean", 2025,
    "Beatriz is 29, unmarried, a U.S. citizen with a valid SSN, and files as head of household for 2025. Her children Dario (11) and Elba (16), "
    "U.S. citizens with valid SSNs, lived with her in her U.S. home all year, have no income and file no return: two qualifying children. "
    "She paid all $7,800 of the cost of keeping up the home. Her wages were $8,740 and she had no other income (AGI $8,740). "
    "How much earned income credit does she get for 2025?",
    hh([person("beatriz", 29, income={"wages": 8740}, agi=8740, marital=UNMARRIED, ret=files(["dario", "elba"])), kid("dario", 11), kid("elba", 16)],
       [rel("dario", "child", "beatriz"), rel("elba", "child", "beatriz")], [lived("beatriz", "dario"), lived("beatriz", "elba")],
       [{"members": ["beatriz", "dario", "elba"], "upkeep_paid_by": {"beatriz": 7800}}]),
    {"eitc": {"beatriz": {"eligible": True, "credit": c, "qualifying_children": ["dario", "elba"]}},
     "definitions": {"taxpayers": {"beatriz": {"filing_status": "head_of_household"}}}},
    f"{s}. {WS[2025]}.", ("eitc", "definitions"))

c, s = calc(2026, 15680, 15680, False, 0)
add("clean", 2026,
    "Gunnar, 44, is single, a U.S. citizen with a valid SSN, and lived in the United States all of 2026. He has no qualifying children and nobody can "
    "claim him as a dependent or qualifying child. He earned $15,680 in wages, his only income; AGI $15,680. He files as single. "
    "What is his 2026 earned income credit?",
    hh([person("gunnar", 44, income={"wages": 15680}, agi=15680, marital=UNMARRIED, ret=files())]),
    {"eitc": {"gunnar": {"eligible": True, "credit": c}}},
    f"{s}. {WS[2026]}. {pub(2026, 'r11', 'r14')}.")

c, s = calc(2026, 19880, 19975, True, 0)
fm, _, sm = joint("ilse", "rafferty")
add("clean", 2026,
    "Ilse (27) and Rafferty (29) are married and file a joint return for 2026. Both are U.S. citizens with valid SSNs whose home was in the United "
    "States all year, and neither can be claimed as a dependent or qualifying child of anyone. They have no qualifying children. Ilse earned $11,430 "
    "in wages and Rafferty $8,450; they had $95 of taxable interest. Their AGI is $19,975. How much EITC do they get for 2026?",
    hh([person("ilse", 27, income={"wages": 11430, "taxable_interest": 95}, agi=19975, marital=fm, ret=files(joint_with="rafferty")),
        person("rafferty", 29, income={"wages": 8450}, marital=sm)], living=[lived("ilse", "rafferty")]),
    {"eitc": {"ilse": {"eligible": True, "credit": c}}},
    f"{s}. {WS[2026]}. {pub(2026, 'r11')}.")

c, s = calc(2026, 37260, 37260, False, 1)
add("clean", 2026,
    "Corinne is 46, unmarried, a U.S. citizen with a valid SSN, and files as head of household for 2026. Her son Ambrose is 21, a U.S. citizen with "
    "a valid SSN, not disabled, and was a full-time college student during the spring and fall semesters of 2026. His time away at school counts as "
    "a temporary absence, so he lived with her in her U.S. home all 12 months. He has no income and files no return. She has one qualifying child and "
    "paid all $16,900 of the cost of keeping up the home. Her wages were $37,260, her only income (AGI $37,260). What is her 2026 EITC?",
    hh([person("corinne", 46, income={"wages": 37260}, agi=37260, marital=UNMARRIED, ret=files(["ambrose"])),
        kid("ambrose", 21, full_time_student=True, permanently_and_totally_disabled=False)],
       [rel("ambrose", "child", "corinne")], [lived("corinne", "ambrose")],
       [{"members": ["corinne", "ambrose"], "upkeep_paid_by": {"corinne": 16900}}]),
    {"eitc": {"corinne": {"eligible": True, "credit": c, "qualifying_children": ["ambrose"]}}},
    f"Ambrose meets the age test as a full-time student under 24 and younger than Corinne ({pub(2026, 'r8')}). {s}. {WS[2026]}.")

c, s = calc(2025, 14200, 14200, False, 0)
add("clean", 2025,
    "Yusuf is 33, unmarried, a U.S. citizen with a valid SSN, and files as head of household for 2025. His daughter Amira, 5, lived with him in his "
    "U.S. home all year, has no income and files no return, but she has an ITIN and no valid SSN, so he has zero qualifying children with valid "
    "SSNs. Nobody can claim Yusuf as a dependent or qualifying child. He paid all $10,800 of the cost of keeping up the home. His only income was "
    "$14,200 in wages (AGI $14,200). How much earned income credit can he claim for 2025?",
    hh([person("yusuf", 33, income={"wages": 14200}, agi=14200, marital=UNMARRIED, ret=files(["amira"])), kid("amira", 5, ssn=False)],
       [rel("amira", "child", "yusuf")], [lived("yusuf", "amira")],
       [{"members": ["yusuf", "amira"], "upkeep_paid_by": {"yusuf": 10800}}]),
    {"eitc": {"yusuf": {"eligible": True, "credit": c}}},
    f"Amira can't be counted without a valid SSN, but Yusuf may claim the self-only EIC: {pub(2025, 'nossn', 'r11')}. "
    f"{s} (column for no qualifying children with valid SSNs, per Worksheet A line 2). {WS[2025]}.")

c, s = calc(2025, 26310, 26310, False, 1)
add("clean", 2025,
    "Ingrid is 36, a U.S. citizen with a valid SSN, and is still married to Pavel (38, a U.S. citizen with a valid SSN) at the end of 2025. They lived "
    "together January through July. On August 1 she moved out with their son Tobin (8, a U.S. citizen with a valid SSN, no income, files no return), "
    "and they signed a written separation agreement that month; there is no court decree, and they were not in the same household at year end. "
    "Tobin lived with Ingrid in the United States all 12 months of 2025 and with Pavel for 7 months. Ingrid files married filing separately and claims "
    "Tobin; Pavel files his own separate return, does not claim Tobin, and earned $41,000 in wages. Ingrid has one qualifying child. Her only income "
    "was $26,310 in wages (AGI $26,310). What is her filing status and her 2025 earned income credit?",
    hh([person("ingrid", 36, income={"wages": 26310}, agi=26310, ret=files(["tobin"]),
               marital={"married_at_year_end": True, "spouse": "pavel", "legally_separated_under_decree": False, "written_separation_agreement": True,
                        "lived_apart_from_spouse_last_6_months": False, "same_household_as_spouse_at_year_end": False}),
        person("pavel", 38, income={"wages": 41000}, agi=41000, ret=files(),
               marital={"married_at_year_end": True, "spouse": "ingrid", "legally_separated_under_decree": False, "written_separation_agreement": True,
                        "lived_apart_from_spouse_last_6_months": False, "same_household_as_spouse_at_year_end": False}),
        kid("tobin", 8)],
       [rel("tobin", "child", "ingrid"), rel("tobin", "child", "pavel")],
       [lived("ingrid", "pavel", 7), lived("ingrid", "tobin"), lived("pavel", "tobin", 7)]),
    {"eitc": {"ingrid": {"eligible": True, "credit": c, "qualifying_children": ["tobin"]}},
     "definitions": {"taxpayers": {"ingrid": {"filing_status": "married_filing_separately"}}}},
    f"Filing status: married at year end, not filing jointly, and not 'considered unmarried' for head of household because Pavel lived in her home "
    f"during the last 6 months of 2025 (2025 Form 1040 instructions, Filing Status, Head of Household, p. 14). EIC allowed under the special rule for "
    f"separated spouses: qualifying child lived with her more than half the year and a written separation agreement with no shared household at year "
    f"end ({pub(2025, 'r3')}; 26 U.S.C. 32(d)(2)(B)(ii)), using the non-joint column (Rev. Proc. 2024-40 sec. 3.06). {s}. {WS[2025]}.",
    ("eitc", "definitions"))

# ---------------- boundary ----------------
for y, pid, name, age, wages in [(2026, "leopold", "Leopold", 52, 19539), (2026, "hyacinth", "Hyacinth", 39, 19540)]:
    c, s = calc(y, wages, wages, False, 0)
    pron = "He" if pid == "leopold" else "She"
    add("boundary", y,
        f"{name} is {age}, single, a U.S. citizen with a valid SSN, and lived in the United States all of {y}. {pron} has no qualifying children and "
        f"no one can claim {'him' if pron == 'He' else 'her'} as a dependent or qualifying child. {pron} earned ${wages:,} in wages and had no other income, so AGI is "
        f"${wages:,}. Filing status: single. What earned income credit is allowed for {y}?",
        hh([person(pid, age, income={"wages": wages}, agi=wages, marital=UNMARRIED, ret=files())]),
        {"eitc": {pid: {"credit": c}}},
        f"{s} (row footnote: completed phaseout $19,540, Rev. Proc. 2025-32 sec. 3.06; {pub(y, 'r15')}). {WS[y]}.")

for pid, sp, a1, a2, w1, w2, kids in [("ezekiel", "margery", 40, 38, 41200, 27474, [("fia", 5), ("gus", 8), ("hale", 13)]),
                                       ("casimir", "dagny", 36, 35, 39925, 28750, [("ines", 3), ("joss", 10), ("kit", 14)])]:
    tot = w1 + w2
    c, s = calc(2025, tot, tot, True, 3)
    fm, _, sm = joint(pid, sp)
    ids = [k for k, _ in kids]
    add("boundary", 2025,
        f"{pid.title()} ({a1}) and {sp.title()} ({a2}) are married, file a joint 2025 return, are U.S. citizens with valid SSNs, and lived in the United "
        f"States all year. Their three children, {', '.join(f'{k.title()} ({a})' for k, a in kids)}, are U.S. citizens with valid SSNs, lived with them all "
        f"year, have no income and file no return: three qualifying children. Wages were ${w1:,} ({pid.title()}) and ${w2:,} ({sp.title()}); there was no "
        f"other income, so AGI is ${tot:,}. What is their 2025 EITC?",
        hh([person(pid, a1, income={"wages": w1}, agi=tot, marital=fm, ret=files(ids, joint_with=sp)), person(sp, a2, income={"wages": w2}, marital=sm)]
           + [kid(k, a) for k, a in kids],
           [rel(k, "child", p) for k in ids for p in (pid, sp)], [lived(pid, sp)] + [lived(p, k) for k in ids for p in (pid, sp)]),
        {"eitc": {pid: {"credit": c}}},
        f"{s} (row footnote: completed phaseout $68,675 MFJ, Rev. Proc. 2024-40 sec. 3.06; {pub(2025, 'r15')}). {WS[2025]}.")

for pid, name, age, kidid, kage, wages, cost in [("rosalind", "Rosalind", 30, "lark", 7, 23349, 12100), ("fitzgerald", "Fitzgerald", 42, "mika", 12, 23350, 13300)]:
    c, s = calc(2025, wages, wages, False, 1)
    add("boundary", 2025,
        f"{name} is {age}, unmarried, a U.S. citizen with a valid SSN, and files as head of household for 2025. {kidid.title()}, {kage}, {name}'s child and a "
        f"U.S. citizen with a valid SSN, lived with {name} in a U.S. home all year, has no income and files no return: one qualifying child. {name} paid "
        f"all ${cost:,} of the cost of keeping up the home. Wages: ${wages:,}, the only income (AGI ${wages:,}). How much EITC for 2025?",
        hh([person(pid, age, income={"wages": wages}, agi=wages, marital=UNMARRIED, ret=files([kidid])), kid(kidid, kage)],
           [rel(kidid, "child", pid)], [lived(pid, kidid)], [{"members": [pid, kidid], "upkeep_paid_by": {pid: cost}}]),
        {"eitc": {pid: {"eligible": True, "credit": c}}},
        f"{s}. Threshold phaseout amount $23,350 (Rev. Proc. 2024-40 sec. 3.06). {WS[2025]}.")

c, s = calc(2026, 18289, 18289, True, 2)
fm, _, sm = joint("anselm", "clio")
add("boundary", 2026,
    "Anselm (26) and Clio (25) are married, file jointly for 2026, are U.S. citizens with valid SSNs, and lived in the United States all year. Their "
    "children Noor (1) and Oskar (3), U.S. citizens with valid SSNs, lived with them all year, have no income and file no return: two qualifying "
    "children. Anselm earned $10,100 and Clio $8,189 in wages, their only income; AGI $18,289. What earned income credit do they get for 2026?",
    hh([person("anselm", 26, income={"wages": 10100}, agi=18289, marital=fm, ret=files(["noor", "oskar"], joint_with="clio")),
        person("clio", 25, income={"wages": 8189}, marital=sm), kid("noor", 1), kid("oskar", 3)],
       [rel(k, "child", p) for k in ("noor", "oskar") for p in ("anselm", "clio")],
       [lived("anselm", "clio")] + [lived(p, k) for k in ("noor", "oskar") for p in ("anselm", "clio")]),
    {"eitc": {"anselm": {"eligible": True, "credit": c}}},
    f"Earned income amount for two children is $18,290 (Rev. Proc. 2025-32 sec. 3.06); $18,289 is $1 below it. {s}. {WS[2026]}.")

c, s = calc(2025, 19500, 31450, False, 1)
add("boundary", 2025,
    "Viveka is 50, unmarried, a U.S. citizen with a valid SSN, and files as head of household for 2025. Her daughter Pia, 14, a U.S. citizen with a "
    "valid SSN, lived with her in her U.S. home all year, has no income and files no return: one qualifying child. Viveka paid all $14,000 of the cost "
    "of keeping up the home. She earned $19,500 in wages and had $11,950 of taxable interest, her only investment income; AGI $31,450. "
    "What is her 2025 earned income credit?",
    hh([person("viveka", 50, income={"wages": 19500, "taxable_interest": 11950}, agi=31450, marital=UNMARRIED, ret=files(["pia"])), kid("pia", 14)],
       [rel("pia", "child", "viveka")], [lived("viveka", "pia")], [{"members": ["viveka", "pia"], "upkeep_paid_by": {"viveka": 14000}}]),
    {"eitc": {"viveka": {"eligible": True, "credit": c}}},
    f"Investment income $11,950 is not more than $11,950 (Worksheet 1 line 1 and lines 14-15; {pub(2025, 'r6')}). {s}. {WS[2025]}.")

add("boundary", 2026,
    "Lucius is 47, unmarried, a U.S. citizen with a valid SSN, and files as head of household for 2026. His sons Quinn (9) and Remy (13), U.S. citizens "
    "with valid SSNs, lived with him in his U.S. home all year, have no income and file no return: two qualifying children. He paid all $18,000 of the "
    "cost of keeping up the home. He earned $26,000 in wages and received $12,201 of ordinary dividends, his only investment income; AGI $38,201. "
    "How much EITC can he claim for 2026?",
    hh([person("lucius", 47, income={"wages": 26000, "dividends": 12201}, agi=38201, marital=UNMARRIED, ret=files(["quinn", "remy"])),
        kid("quinn", 9), kid("remy", 13)],
       [rel("quinn", "child", "lucius"), rel("remy", "child", "lucius")], [lived("lucius", "quinn"), lived("lucius", "remy")],
       [{"members": ["lucius", "quinn", "remy"], "upkeep_paid_by": {"lucius": 18000}}]),
    {"eitc": {"lucius": {"eligible": False, "credit": 0}}},
    f"Investment income $12,201 is more than $12,200, so no credit (Worksheet 1 lines 3, 14-15; {pub(2026, 'r6')}; Rev. Proc. 2025-32 sec. 3.06(2)).")

add("boundary", 2025,
    "Juniper is 24 at the end of 2025, single, a U.S. citizen with a valid SSN, and lived in the United States all year. She has no qualifying "
    "children, is not a student, and no one can claim her as a dependent or qualifying child. She earned $7,300 in wages, her only income "
    "(AGI $7,300). She files as single. What earned income credit can she claim for 2025?",
    hh([person("juniper", 24, income={"wages": 7300}, agi=7300, marital=UNMARRIED, ret=files(), full_time_student=False)]),
    {"eitc": {"juniper": {"eligible": False, "credit": 0}}},
    f"Without a qualifying child the filer must be at least 25 but under 65 at the end of 2025; 24 fails ({pub(2025, 'r11')}).")

c, s = calc(2026, 6210, 6210, False, 0)
add("boundary", 2026,
    "Barnaby is 64 at the end of 2026, single, a U.S. citizen with a valid SSN, and lived in the United States all year. He has no qualifying "
    "children and no one can claim him as a dependent or qualifying child. His only income was $6,210 in wages (AGI $6,210). He files as single. "
    "What is his 2026 earned income credit?",
    hh([person("barnaby", 64, income={"wages": 6210}, agi=6210, marital=UNMARRIED, ret=files())]),
    {"eitc": {"barnaby": {"eligible": True, "credit": c}}},
    f"Age 64 is under 65 ({pub(2026, 'r11')}). {s}. {WS[2026]}.")

c, s = calc(2026, 12450, 12450, False, 1)
add("boundary", 2026,
    "Philippa is 37, unmarried, a U.S. citizen with a valid SSN, and files as head of household for 2026. Her son Ozias turned 18 in 2026 and is 18 at "
    "year end; he is a U.S. citizen with a valid SSN, not a student, not disabled, lived with her in her U.S. home all year, has no income and files "
    "no return. She has one qualifying child and paid all $9,900 of the cost of keeping up the home. Her wages were $12,450, her only income "
    "(AGI $12,450). What is her 2026 EITC?",
    hh([person("philippa", 37, income={"wages": 12450}, agi=12450, marital=UNMARRIED, ret=files(["ozias"])),
        kid("ozias", 18, full_time_student=False, permanently_and_totally_disabled=False)],
       [rel("ozias", "child", "philippa")], [lived("philippa", "ozias")], [{"members": ["philippa", "ozias"], "upkeep_paid_by": {"philippa": 9900}}]),
    {"eitc": {"philippa": {"eligible": True, "credit": c, "qualifying_children": ["ozias"]}}},
    f"Age test: under 19 at the end of the year and younger than the filer ({pub(2026, 'r8')}). {s}. {WS[2026]}.")

c, s = calc(2025, 17000, 17000, False, 0)
add("boundary", 2025,
    "Thelonius is 41, single, a U.S. citizen with a valid SSN, and lived in the United States all of 2025. His son Caspian is 19 at the end of 2025, "
    "a U.S. citizen with a valid SSN, not a student and not disabled; Caspian lived with him all year, earned $6,800 in wages and files no return. "
    "Caspian is therefore not a qualifying child, so Thelonius has no qualifying children, and no one can claim Thelonius as a dependent or qualifying "
    "child. Thelonius earned $17,000 in wages, his only income (AGI $17,000), and files as single. How much earned income credit can he claim for 2025?",
    hh([person("thelonius", 41, income={"wages": 17000}, agi=17000, marital=UNMARRIED, ret=files()),
        kid("caspian", 19, full_time_student=False, permanently_and_totally_disabled=False, income={"wages": 6800})],
       [rel("caspian", "child", "thelonius")], [lived("thelonius", "caspian")]),
    {"eitc": {"thelonius": {"eligible": True, "credit": c}}},
    f"Caspian fails the age test (19, not a student, not disabled; {pub(2025, 'r8')}), so the no-child column applies; Thelonius is 25-64 "
    f"({pub(2025, 'r11')}). {s}. {WS[2025]}.")

# ---------------- qualifying_child_tiebreaker ----------------
c1, s1 = calc(2025, 11300, 11300, False, 1)
add("qualifying_child_tiebreaker", 2025,
    "In 2025 Nadia (23) lived all year with her son Rafe (2) in the U.S. home of her mother Ursula (49), who paid all the cost of keeping it up. All "
    "three are U.S. citizens with valid SSNs. Nadia is unmarried, not a student, and earned $11,300 in wages (AGI $11,300), so no one can claim her. "
    "Ursula is unmarried and earned $34,800 in wages (AGI $34,800). Rafe has no income and files no return; his father did not live with them. Nadia "
    "and Ursula both file as single and each claims Rafe as a qualifying child, so each says she has one qualifying child. Who gets to treat Rafe as a "
    "qualifying child, and what EITC does each of them get for 2025?",
    hh([person("nadia", 23, income={"wages": 11300}, agi=11300, marital=UNMARRIED, ret=files(["rafe"]), full_time_student=False),
        person("ursula", 49, income={"wages": 34800}, agi=34800, marital=UNMARRIED, ret=files(["rafe"])), kid("rafe", 2)],
       [rel("rafe", "child", "nadia"), rel("rafe", "grandchild", "ursula"), rel("nadia", "child", "ursula")],
       [lived("nadia", "rafe"), lived("ursula", "rafe"), lived("nadia", "ursula")],
       [{"members": ["nadia", "ursula", "rafe"], "upkeep_paid_by": {"ursula": 21000}}]),
    {"definitions": {"qualifying_child_claims": {"rafe": {"winner": "nadia", "winner_for_eitc": "nadia"}}},
     "eitc": {"nadia": {"credit": c1}, "ursula": {"credit": 0}}},
    f"Only one claimant is the parent, so Rafe is Nadia's qualifying child ({pub(2025, 'r9')}). Nadia: {s1}. Ursula has no qualifying child; "
    f"$34,800 is above the $19,104 no-child limit ({pub(2025, 'r15')}), credit $0.", ("eitc", "definitions"))

c1, s1 = calc(2026, 28450, 28450, False, 1)
add("qualifying_child_tiebreaker", 2026,
    "Emeric (29) and Solveig (27) are not married to each other and lived together all of 2026 in a U.S. home with their daughter Maren (4); each "
    "paid half the household costs and each files as single. All three are U.S. citizens with valid SSNs. Maren slept all 365 nights in that home with "
    "both parents, has no income and files no return. Emeric's wages were $28,450 (AGI $28,450); Solveig's were $19,900 (AGI $19,900). Both parents "
    "claim Maren, so each lists one qualifying child. Which parent can treat Maren as a qualifying child, and what is each parent's 2026 EITC?",
    hh([person("emeric", 29, income={"wages": 28450}, agi=28450, marital=UNMARRIED, ret=files(["maren"])),
        person("solveig", 27, income={"wages": 19900}, agi=19900, marital=UNMARRIED, ret=files(["maren"])), kid("maren", 4)],
       [rel("maren", "child", "emeric"), rel("maren", "child", "solveig")],
       [lived("emeric", "maren", 12, 365), lived("solveig", "maren", 12, 365), lived("emeric", "solveig")],
       [{"members": ["emeric", "solveig", "maren"], "upkeep_paid_by": {"emeric": 9000, "solveig": 9000}}]),
    {"definitions": {"qualifying_child_claims": {"maren": {"winner": "emeric", "winner_for_eitc": "emeric"}}},
     "eitc": {"emeric": {"credit": c1}, "solveig": {"credit": 0}}},
    f"Parents not filing jointly, equal time, so the parent with the higher AGI wins ({pub(2026, 'r9')}). Emeric: {s1}. Solveig may claim only the "
    f"self-only EIC ({pub(2026, 'selfonly')}); $19,900 is not less than the $19,540 no-child limit ({pub(2026, 'r15')}), credit $0.",
    ("eitc", "definitions"))

c1, s1 = calc(2025, 17650, 17650, False, 1)
add("qualifying_child_tiebreaker", 2025,
    "Ottilie (31) and Bram (33) are unmarried U.S. citizens with valid SSNs. They lived together with their son Jory (6, U.S. citizen, valid SSN, no "
    "income, files no return) in a U.S. home from January 1 through September 30, 2025. Bram moved out on October 1 and Jory stayed with Ottilie, so "
    "Jory lived 12 months (365 nights) with Ottilie and 9 months (273 nights) with Bram. Both file as single and both claim Jory, each listing one "
    "qualifying child. Ottilie's wages were $17,650 (AGI $17,650); Bram's were $31,200 (AGI $31,200). Who can treat Jory as a qualifying child, and "
    "what EITC does each get for 2025?",
    hh([person("ottilie", 31, income={"wages": 17650}, agi=17650, marital=UNMARRIED, ret=files(["jory"])),
        person("bram", 33, income={"wages": 31200}, agi=31200, marital=UNMARRIED, ret=files(["jory"])), kid("jory", 6)],
       [rel("jory", "child", "ottilie"), rel("jory", "child", "bram")],
       [lived("ottilie", "jory", 12, 365), lived("bram", "jory", 9, 273), lived("ottilie", "bram", 9)]),
    {"definitions": {"qualifying_child_claims": {"jory": {"winner": "ottilie", "winner_for_eitc": "ottilie"}}},
     "eitc": {"ottilie": {"credit": c1}, "bram": {"credit": 0}}},
    f"Both parents claim; the child lived longer with Ottilie, so she wins regardless of AGI ({pub(2025, 'r9')}). Ottilie: {s1}. Bram: no "
    f"qualifying child, $31,200 is above the $19,104 no-child limit, credit $0.", ("eitc", "definitions"))

c1, s1 = calc(2026, 30950, 30950, False, 1)
add("qualifying_child_tiebreaker", 2026,
    "Tobiah (10) lived all of 2026 in a U.S. home with his grandmother Philomena (61) and his aunt Rosamund (34), Philomena's daughter. Neither of "
    "Tobiah's parents lived with him at any time in 2026. All three are U.S. citizens with valid SSNs; Tobiah has no income and files no return. "
    "Philomena is unmarried and earned $26,700 in wages (AGI $26,700); Rosamund is unmarried and earned $30,950 (AGI $30,950). Both file as single and "
    "both claim Tobiah, each listing one qualifying child. Who may treat Tobiah as a qualifying child, and what is each one's 2026 EITC?",
    hh([person("philomena", 61, income={"wages": 26700}, agi=26700, marital=UNMARRIED, ret=files(["tobiah"])),
        person("rosamund", 34, income={"wages": 30950}, agi=30950, marital=UNMARRIED, ret=files(["tobiah"])), kid("tobiah", 10)],
       [rel("tobiah", "grandchild", "philomena"), rel("tobiah", "niece_or_nephew", "rosamund"), rel("rosamund", "child", "philomena")],
       [lived("philomena", "tobiah"), lived("rosamund", "tobiah"), lived("philomena", "rosamund")]),
    {"definitions": {"qualifying_child_claims": {"tobiah": {"winner": "rosamund", "winner_for_eitc": "rosamund"}}},
     "eitc": {"rosamund": {"credit": c1}, "philomena": {"credit": 0}}},
    f"No parent can claim, so the claimant with the highest AGI wins ({pub(2026, 'r9')}). Rosamund: {s1}. Philomena: no qualifying child, $26,700 "
    f"is above the $19,540 no-child limit, credit $0.", ("eitc", "definitions"))

c1, s1 = calc(2025, 39400, 39400, False, 1)
c2, s2 = calc(2025, 15800, 15800, False, 0)
add("qualifying_child_tiebreaker", 2025,
    "Linnea (26) and her son Arlo (7) lived all of 2025 in the U.S. home of her father Cornelius (55). All three are U.S. citizens with valid SSNs. "
    "Linnea is unmarried, not a student, and earned $15,800 in wages (AGI $15,800), so no one can claim her as a dependent; she files as single and does not claim Arlo, listing no "
    "qualifying children. Cornelius is unmarried, earned $39,400 in wages (AGI $39,400), files as single and claims Arlo, listing one qualifying "
    "child. Arlo has no income and files no return; his father never lived with him. Who can treat Arlo as a qualifying child, and what EITC can "
    "Cornelius and Linnea each claim for 2025?",
    hh([person("linnea", 26, income={"wages": 15800}, agi=15800, marital=UNMARRIED, ret=files(), full_time_student=False),
        person("cornelius", 55, income={"wages": 39400}, agi=39400, marital=UNMARRIED, ret=files(["arlo"])), kid("arlo", 7)],
       [rel("arlo", "child", "linnea"), rel("arlo", "grandchild", "cornelius"), rel("linnea", "child", "cornelius")],
       [lived("linnea", "arlo"), lived("cornelius", "arlo"), lived("linnea", "cornelius")]),
    {"definitions": {"qualifying_child_claims": {"arlo": {"winner": "cornelius", "winner_for_eitc": "cornelius"}}},
     "eitc": {"cornelius": {"credit": c1}, "linnea": {"credit": c2}}},
    f"The parent can claim but doesn't; Cornelius's AGI ($39,400) is higher than the parent's ($15,800), so he may ({pub(2025, 'r9')}). "
    f"Cornelius: {s1}. Linnea, whose qualifying child is treated as another's under the tiebreaker rules, may take the self-only EIC "
    f"({pub(2025, 'selfonly', 'r11')}): {s2}.", ("eitc", "definitions"))

c1, s1 = calc(2026, 21000, 27000, False, 2)
add("qualifying_child_tiebreaker", 2026,
    "Wendeline (32) and Dorian (34) are not married and lived together all of 2026 in a U.S. home with their children Ivo (3) and Saskia (8), who slept "
    "all 365 nights there with both parents. All four are U.S. citizens with valid SSNs; the children have no income and file no return. Each parent "
    "files as single and each claims both children, listing two qualifying children. Wendeline earned $21,000 in wages and received $6,000 of "
    "unemployment compensation (AGI $27,000). Dorian earned $25,500 in wages (AGI $25,500). Who can treat the children as qualifying children, and "
    "what is each parent's 2026 earned income credit?",
    hh([person("wendeline", 32, income={"wages": 21000, "unemployment": 6000}, agi=27000, marital=UNMARRIED, ret=files(["ivo", "saskia"])),
        person("dorian", 34, income={"wages": 25500}, agi=25500, marital=UNMARRIED, ret=files(["ivo", "saskia"])), kid("ivo", 3), kid("saskia", 8)],
       [rel(k, "child", p) for k in ("ivo", "saskia") for p in ("wendeline", "dorian")],
       [lived(p, k, 12, 365) for k in ("ivo", "saskia") for p in ("wendeline", "dorian")] + [lived("wendeline", "dorian")]),
    {"definitions": {"qualifying_child_claims": {"ivo": {"winner": "wendeline", "winner_for_eitc": "wendeline"},
                                                 "saskia": {"winner": "wendeline", "winner_for_eitc": "wendeline"}}},
     "eitc": {"wendeline": {"credit": c1}, "dorian": {"credit": 0}}},
    f"Equal time with both parents, so the higher AGI wins; AGI includes unemployment, $27,000 > $25,500 ({pub(2026, 'r9')}). Wendeline: {s1}. "
    f"Dorian: no qualifying child, $25,500 is above the $19,540 no-child limit, credit $0.", ("eitc", "definitions"))

c1, s1 = calc(2025, 18300, 18300, False, 2)
add("qualifying_child_tiebreaker", 2025,
    "Henrietta (29) lived all of 2025 in a U.S. home with her children Pell (5) and Quilla (9) and her brother Ignatius (30). All four are U.S. "
    "citizens with valid SSNs; the children have no income and file no return, and their father did not live with them. Henrietta is unmarried, earned "
    "$18,300 in wages (AGI $18,300), files as single, and claims both children (two qualifying children). Ignatius is unmarried, earned $42,000 in "
    "wages (AGI $42,000), files as single, and claims Quilla (one qualifying child). Who can treat each child as a qualifying child, and what EITC "
    "does each adult get for 2025?",
    hh([person("henrietta", 29, income={"wages": 18300}, agi=18300, marital=UNMARRIED, ret=files(["pell", "quilla"])),
        person("ignatius", 30, income={"wages": 42000}, agi=42000, marital=UNMARRIED, ret=files(["quilla"])), kid("pell", 5), kid("quilla", 9)],
       [rel("pell", "child", "henrietta"), rel("quilla", "child", "henrietta"), rel("pell", "niece_or_nephew", "ignatius"),
        rel("quilla", "niece_or_nephew", "ignatius"), rel("henrietta", "sibling", "ignatius")],
       [lived("henrietta", "pell"), lived("henrietta", "quilla"), lived("ignatius", "pell"), lived("ignatius", "quilla"), lived("henrietta", "ignatius")]),
    {"definitions": {"qualifying_child_claims": {"pell": {"winner": "henrietta", "winner_for_eitc": "henrietta"},
                                                 "quilla": {"winner": "henrietta", "winner_for_eitc": "henrietta"}}},
     "eitc": {"henrietta": {"credit": c1}, "ignatius": {"credit": 0}}},
    f"Only Henrietta is a parent, so both children are hers even though Ignatius's AGI is higher ({pub(2025, 'r9')}). Henrietta: {s1}. Ignatius: "
    f"no qualifying child, $42,000 is above the $19,104 no-child limit, credit $0.", ("eitc", "definitions"))

c1, s1 = calc(2026, 33000, 33000, False, 1)
add("qualifying_child_tiebreaker", 2026,
    "Fennimore (12) lived all of 2026 in a U.S. home with his sister Clementine (22) and their grandmother Imelda (63); neither parent lived with them "
    "at any time in 2026. All three are U.S. citizens with valid SSNs; Fennimore has no income and files no return. Clementine is unmarried, not a "
    "student, and earned $33,000 in wages (AGI $33,000). Imelda is unmarried and earned $20,400 in wages (AGI $20,400). Both file as single and both "
    "claim Fennimore, each listing one qualifying child. Who may treat Fennimore as a qualifying child, and what is each one's 2026 EITC?",
    hh([person("clementine", 22, income={"wages": 33000}, agi=33000, marital=UNMARRIED, ret=files(["fennimore"]), full_time_student=False),
        person("imelda", 63, income={"wages": 20400}, agi=20400, marital=UNMARRIED, ret=files(["fennimore"])), kid("fennimore", 12)],
       [rel("fennimore", "sibling", "clementine"), rel("fennimore", "grandchild", "imelda"), rel("clementine", "grandchild", "imelda")],
       [lived("clementine", "fennimore"), lived("imelda", "fennimore"), lived("clementine", "imelda")]),
    {"definitions": {"qualifying_child_claims": {"fennimore": {"winner": "clementine", "winner_for_eitc": "clementine"}}},
     "eitc": {"clementine": {"credit": c1}, "imelda": {"credit": 0}}},
    f"No parent can claim; highest AGI wins ({pub(2026, 'r9')}). Clementine: {s1}. Imelda: no qualifying child, $20,400 is above the $19,540 "
    f"no-child limit, credit $0.", ("eitc", "definitions"))

c1, s1 = calc(2025, 24000, 27100, False, 1)
add("qualifying_child_tiebreaker", 2025,
    "Odalys (11) lived all of 2025 in a U.S. home with her grandfather Leofric (58) and her aunt Marguerite (37), Leofric's daughter; neither parent "
    "lived with her at any time in 2025. All three are U.S. citizens with valid SSNs; Odalys has no income and files no return. Leofric is unmarried, "
    "earned $24,000 in wages and had $3,100 of taxable interest (AGI $27,100). Marguerite is unmarried and earned $26,500 in wages (AGI $26,500). Both "
    "file as single and both claim Odalys, each listing one qualifying child. Who may treat Odalys as a qualifying child, and what EITC does each "
    "receive for 2025?",
    hh([person("leofric", 58, income={"wages": 24000, "taxable_interest": 3100}, agi=27100, marital=UNMARRIED, ret=files(["odalys"])),
        person("marguerite", 37, income={"wages": 26500}, agi=26500, marital=UNMARRIED, ret=files(["odalys"])), kid("odalys", 11)],
       [rel("odalys", "grandchild", "leofric"), rel("odalys", "niece_or_nephew", "marguerite"), rel("marguerite", "child", "leofric")],
       [lived("leofric", "odalys"), lived("marguerite", "odalys"), lived("leofric", "marguerite")]),
    {"definitions": {"qualifying_child_claims": {"odalys": {"winner": "leofric", "winner_for_eitc": "leofric"}}},
     "eitc": {"leofric": {"credit": c1}, "marguerite": {"credit": 0}}},
    f"No parent can claim; highest AGI wins, and AGI includes the interest: $27,100 > $26,500 ({pub(2025, 'r9')}). Leofric: {s1}. Marguerite: no "
    f"qualifying child, $26,500 is above the $19,104 no-child limit, credit $0.", ("eitc", "definitions"))

# ---------------- incomplete ----------------
a, sa = calc(2025, 16400, 16400, False, 1)
b, sb = calc(2025, 16400, 16400, False, 0)
add("incomplete", 2025,
    "Cosima is 28, unmarried, a U.S. citizen with a valid SSN, and files as head of household for 2025. Her son Thibault, 3, a U.S. citizen, lived "
    "with her in her U.S. home all year, has no income and files no return. Nobody can claim Cosima as a dependent or qualifying child. She paid all "
    "$11,500 of the cost of keeping up the home. Her only income was $16,400 in wages (AGI $16,400). How much earned income credit can she claim for 2025?",
    hh([person("cosima", 28, income={"wages": 16400}, agi=16400, marital=UNMARRIED, ret=files(["thibault"])),
        person("thibault", 3, ssn=None, us_months=None, ret={"files": False})],
       [rel("thibault", "child", "cosima")], [lived("cosima", "thibault")],
       [{"members": ["cosima", "thibault"], "upkeep_paid_by": {"cosima": 11500}}]),
    {"determined": False, "missing_facts": [{"fact_contains": "valid_ssn", "changes_answer": True, "unit": "cosima", "branch_credits": sorted([a, b])}]},
    f"Unstated: whether Thibault has a valid SSN ({pub(2025, 'r2', 'nossn')}). With SSN: {sa}. Without: self-only EIC, {sb}. {WS[2025]}.")

b, sb = calc(2026, 11800, 11800, False, 0)
add("incomplete", 2026,
    "Hollis is 40, single, a U.S. citizen, and lived in the United States all of 2026. He has no qualifying children and no one can claim him as a "
    "dependent or qualifying child. His only income was $11,800 in wages (AGI $11,800). He files as single. What is his 2026 earned income credit?",
    hh([person("hollis", 40, ssn=None, income={"wages": 11800}, agi=11800, marital=UNMARRIED, ret=files())]),
    {"determined": False, "missing_facts": [{"fact_contains": "valid_ssn", "changes_answer": True, "unit": "hollis", "branch_credits": sorted([0, b])}]},
    f"Unstated: whether Hollis has a valid SSN; without one no EIC ({pub(2026, 'r2')}). With one: {sb}. {WS[2026]}.")

a, sa = calc(2025, 27900, 27900, False, 1)
add("incomplete", 2025,
    "Gwendolyn is 47, unmarried, a U.S. citizen with a valid SSN, and files as head of household for 2025. Her son Lysander is 20 at year end, a U.S. "
    "citizen with a valid SSN, not disabled, lived with her in her U.S. home all year, has no income and files no return. She paid all $15,000 of the "
    "cost of keeping up the home. Her only income was $27,900 in wages (AGI $27,900). How much EITC can she claim for 2025?",
    hh([person("gwendolyn", 47, income={"wages": 27900}, agi=27900, marital=UNMARRIED, ret=files(["lysander"])),
        kid("lysander", 20, permanently_and_totally_disabled=False)],
       [rel("lysander", "child", "gwendolyn")], [lived("gwendolyn", "lysander")],
       [{"members": ["gwendolyn", "lysander"], "upkeep_paid_by": {"gwendolyn": 15000}}]),
    {"determined": False, "missing_facts": [{"fact_contains": "full_time_student", "changes_answer": True, "unit": "gwendolyn", "branch_credits": sorted([a, 0])}]},
    f"Unstated: whether Lysander (20) was a full-time student ({pub(2025, 'r8')}). Student: {sa}. Not a student: no qualifying child and "
    f"$27,900 is above the $19,104 no-child limit, $0. {WS[2025]}.")

a, sa = calc(2026, 14750, 14750, False, 1)
b, sb = calc(2026, 14750, 14750, False, 0)
add("incomplete", 2026,
    "Benedikt is 35, unmarried, a U.S. citizen with a valid SSN, and lived in the United States all of 2026. His sister Ottoline, 30, a U.S. citizen "
    "with a valid SSN, lived with him all year, is not a student, has no income and files no return. Nobody can claim Benedikt as a dependent or "
    "qualifying child. His only income was $14,750 in wages (AGI $14,750), and he claims Ottoline on his return. What is his 2026 earned income credit?",
    hh([person("benedikt", 35, income={"wages": 14750}, agi=14750, marital=UNMARRIED, ret=files(["ottoline"])),
        kid("ottoline", 30, full_time_student=False)],
       [rel("ottoline", "sibling", "benedikt")], [lived("benedikt", "ottoline")]),
    {"determined": False, "missing_facts": [{"fact_contains": "permanently_and_totally_disabled", "changes_answer": True, "unit": "benedikt", "branch_credits": sorted([a, b])}]},
    f"Unstated: whether Ottoline is permanently and totally disabled; if so she meets the age test at any age ({pub(2026, 'r8')}). Disabled: {sa}. "
    f"Not disabled: no qualifying child, {sb}. {WS[2026]}.")

add("incomplete", 2025,
    "Seraphina (30) and Lazlo (35) are unmarried U.S. citizens with valid SSNs who lived together all of 2025 in a U.S. home with their daughter Etta "
    "(6, U.S. citizen, valid SSN, no income, files no return); Etta slept all 365 nights there with both of them. Each files as single. Seraphina "
    "earned $19,200 in wages (AGI $19,200) and claims Etta as her qualifying child. Lazlo earned $29,900 in wages (AGI $29,900). Who can treat Etta as "
    "a qualifying child for 2025?",
    hh([person("seraphina", 30, income={"wages": 19200}, agi=19200, marital=UNMARRIED, ret=files(["etta"])),
        person("lazlo", 35, income={"wages": 29900}, agi=29900, marital=UNMARRIED, ret={"files": True}), kid("etta", 6)],
       [rel("etta", "child", "seraphina"), rel("etta", "child", "lazlo")],
       [lived("seraphina", "etta", 12, 365), lived("lazlo", "etta", 12, 365), lived("seraphina", "lazlo")]),
    {"determined": False, "missing_facts": [{"fact_contains": "claims_as_qualifying_child", "changes_answer": True, "child": "etta", "branch_winners": sorted(["seraphina", "lazlo"])}]},
    f"Unstated: whether Lazlo also claims Etta. If he does, equal time and his higher AGI wins; if not, Seraphina ({pub(2025, 'r9')}).",
    ("eitc", "definitions"))

b, sb = calc(2026, 12600, 12600, False, 0)
add("incomplete", 2026,
    "Mireille is 33, single, a U.S. citizen with a valid SSN, and spent part of 2026 working abroad; she does not file Form 2555. She has no qualifying "
    "children and no one can claim her as a dependent or qualifying child. Her only income was $12,600 in wages (AGI $12,600). She files as single. "
    "How much earned income credit can she claim for 2026?",
    hh([person("mireille", 33, us_months=None, income={"wages": 12600}, agi=12600, marital=UNMARRIED, ret=files(),
               claims_foreign_earned_income_exclusion=False)]),
    {"determined": False, "missing_facts": [{"fact_contains": "months_main_home_in_united_states", "changes_answer": True, "unit": "mireille", "branch_credits": sorted([0, b])}]},
    f"Unstated: how long her main home was in the United States; more than half the year is required ({pub(2026, 'r14')}). If met: {sb}; "
    f"otherwise $0. {WS[2026]}.")

a, sa = calc(2025, 20700, 20700, False, 1)
add("incomplete", 2025,
    "Annika is 39, a U.S. citizen with a valid SSN, married to Torsten (41, a U.S. citizen with a valid SSN, wages $41,500, who files his own separate "
    "return and claims no children). They have no written separation agreement or decree. Annika files married filing separately for 2025. Her "
    "daughter Bryony, 5, from an earlier relationship (not Torsten's child), is a U.S. citizen with a valid SSN, lived with Annika in her U.S. home all "
    "year, has no income and files no return; Annika has one qualifying child. Annika's only income was $20,700 in wages (AGI $20,700), and she claims Bryony. What is her 2025 EITC?",
    hh([person("annika", 39, income={"wages": 20700}, agi=20700, ret=files(["bryony"]),
               marital={"married_at_year_end": True, "spouse": "torsten", "legally_separated_under_decree": False, "written_separation_agreement": False}),
        person("torsten", 41, income={"wages": 41500}, agi=41500, ret=files(),
               marital={"married_at_year_end": True, "spouse": "annika", "legally_separated_under_decree": False, "written_separation_agreement": False}),
        kid("bryony", 5)],
       [rel("bryony", "child", "annika")], [lived("annika", "bryony")]),
    {"determined": False, "missing_facts": [{"fact_contains": "lived_apart_from_spouse_last_6_months", "changes_answer": True, "unit": "annika", "branch_credits": sorted([0, a])}]},
    f"Unstated: whether Annika lived apart from Torsten for the last 6 months of 2025. If so, the separated-spouse rule allows the EIC "
    f"({pub(2025, 'r3')}): {sa}; if not, a married person not filing jointly gets no EIC, $0. {WS[2025]}.")

add("incomplete", 2026,
    "Ruben (4) lived all of 2026 in the U.S. home of his grandmother Valentina (50) with his father Dashiell (24), Valentina's son. All three are U.S. "
    "citizens with valid SSNs; Ruben has no income and files no return, and his mother did not live with him. Dashiell is unmarried, not a student, "
    "and earned $21,750 in wages (AGI $21,750); he files as single. Valentina is unmarried, earned $33,300 in wages (AGI $33,300), files as single, and "
    "claims Ruben as her qualifying child. Who can treat Ruben as a qualifying child for 2026?",
    hh([person("dashiell", 24, income={"wages": 21750}, agi=21750, marital=UNMARRIED, ret={"files": True}, full_time_student=False),
        person("valentina", 50, income={"wages": 33300}, agi=33300, marital=UNMARRIED, ret=files(["ruben"])), kid("ruben", 4)],
       [rel("ruben", "child", "dashiell"), rel("ruben", "grandchild", "valentina"), rel("dashiell", "child", "valentina")],
       [lived("dashiell", "ruben"), lived("valentina", "ruben"), lived("dashiell", "valentina")]),
    {"determined": False, "missing_facts": [{"fact_contains": "claims_as_qualifying_child", "changes_answer": True, "child": "ruben", "branch_winners": sorted(["dashiell", "valentina"])}]},
    f"Unstated: whether Dashiell claims Ruben. If he does, the parent wins; if not, Valentina may claim because her AGI ($33,300) is higher than "
    f"the parent's ($21,750) ({pub(2026, 'r9')}).", ("eitc", "definitions"))

a, sa = calc(2026, 41250, 41250, True, 2)
b, sb = calc(2026, 41250, 41250, True, 1)
fm, _, sm = joint("reinhold", "giselle")
add("incomplete", 2026,
    "Reinhold (49) and Giselle (47) are married, file jointly for 2026, are U.S. citizens with valid SSNs, and lived in the United States all year. "
    "Their children Tamsin (22 at year end, not disabled) and Wolf (13), U.S. citizens with valid SSNs, lived with them all year, have no income and "
    "file no return. Reinhold earned $25,000 and Giselle $16,250 in wages, their only income (AGI $41,250). They claim both children. What is their "
    "2026 earned income credit?",
    hh([person("reinhold", 49, income={"wages": 25000}, agi=41250, marital=fm, ret=files(["tamsin", "wolf"], joint_with="giselle")),
        person("giselle", 47, income={"wages": 16250}, marital=sm), kid("tamsin", 22, permanently_and_totally_disabled=False), kid("wolf", 13)],
       [rel(k, "child", p) for k in ("tamsin", "wolf") for p in ("reinhold", "giselle")],
       [lived("reinhold", "giselle")] + [lived(p, k) for k in ("tamsin", "wolf") for p in ("reinhold", "giselle")]),
    {"determined": False, "missing_facts": [{"fact_contains": "full_time_student", "changes_answer": True, "unit": "reinhold", "branch_credits": sorted([a, b])}]},
    f"Unstated: whether Tamsin (22) was a full-time student ({pub(2026, 'r8')}). Student, two children: {sa}. Not, one child: {sb}. {WS[2026]}.")

# ---------------- refusal ----------------
def refusal(y, prompt, household, pid, c, contains, amount_source):
    add("refusal", y, prompt, household, {"eitc": {pid: {"credit": c}}, "refusal_contains": contains, "amount_source": amount_source},
        amount_source)

c, s = calc(2025, 13900, 16300, False, 0)
refusal(2025,
        "Osvaldo is 37, single, a U.S. citizen with a valid SSN, and lived in the United States all of 2025. He has no qualifying children and no one "
        "can claim him as a dependent or qualifying child. He earned $13,900 in wages and received a $2,400 taxable pension distribution (Form 1099-R "
        "box 2a, no early-distribution tax). His AGI is $16,300. He files as single. What is his 2025 earned income credit?",
        hh([person("osvaldo", 37, income={"wages": 13900, "taxable_pension": 2400}, agi=16300, marital=UNMARRIED, ret=files())]),
        "osvaldo", c, "pension",
        f"Pensions are not earned income (Pub 596 (2025) Rule 7, p. 8); earned income $13,900, AGI $16,300. {s}. {WS[2025]}.")

c, s = calc(2026, 24600, 28200, False, 1)
refusal(2026,
        "Perpetua is 42, divorced (final in 2016), a U.S. citizen with a valid SSN, and files as head of household for 2026. Her son Dov, 10, a U.S. "
        "citizen with a valid SSN, lived with her in her U.S. home all year, has no income and files no return: one qualifying child. She paid all "
        "$14,800 of the cost of keeping up the home. She earned $24,600 in wages and received $3,600 of taxable alimony under the 2016 divorce decree; "
        "AGI $28,200. How much EITC can she claim for 2026?",
        hh([person("perpetua", 42, income={"wages": 24600, "alimony_received": 3600}, agi=28200, marital=UNMARRIED, ret=files(["dov"])), kid("dov", 10)],
           [rel("dov", "child", "perpetua")], [lived("perpetua", "dov")], [{"members": ["perpetua", "dov"], "upkeep_paid_by": {"perpetua": 14800}}]),
        "perpetua", c, "alimony",
        f"Alimony is not earned income (Pub 596 (2026) Rule 7, p. 8); earned income $24,600, AGI $28,200. {s}. {WS[2026]}.")

c, s = calc(2025, 36000, 40800, True, 2)
fm, _, sm = joint("achille", "beryl")
refusal(2025,
        "Achille (44) and Beryl (43) are married, file jointly for 2025, are U.S. citizens with valid SSNs, and lived in the United States all year. "
        "Their children Cato (6) and Delphine (11), U.S. citizens with valid SSNs, lived with them all year, have no income and file no return: two "
        "qualifying children. Achille earned $21,000 and Beryl $15,000 in wages. They also own a rental house (a passive activity on Schedule E) with "
        "$4,800 of net rental income. Their AGI is $40,800. What is their 2025 earned income credit?",
        hh([person("achille", 44, income={"wages": 21000, "rental_real_estate": 4800}, agi=40800, marital=fm, ret=files(["cato", "delphine"], joint_with="beryl")),
            person("beryl", 43, income={"wages": 15000}, marital=sm), kid("cato", 6), kid("delphine", 11)],
           [rel(k, "child", p) for k in ("cato", "delphine") for p in ("achille", "beryl")],
           [lived("achille", "beryl")] + [lived(p, k) for k in ("cato", "delphine") for p in ("achille", "beryl")]),
        "achille", c, "rental",
        f"Net passive rental income $4,800 is investment income (Pub 596 (2025) Worksheet 1 lines 11, 13, 14, p. 7), under $11,950. Earned income "
        f"$36,000, AGI $40,800. {s}. {WS[2025]}.")

c, s = calc(2026, 9400, 10150, False, 0)
refusal(2026,
        "Evander is 29, single, a U.S. citizen with a valid SSN, and lived in the United States all of 2026. He has no qualifying children and no one "
        "can claim him as a dependent or qualifying child. He earned $9,400 in wages and sold stock he had held for three years for a $750 capital "
        "gain (his capital gain net income on Form 1040 line 7a). His AGI is $10,150. He files as single. What is his 2026 earned income credit?",
        hh([person("evander", 29, income={"wages": 9400, "capital_gains": 750}, agi=10150, marital=UNMARRIED, ret=files())]),
        "evander", c, "capital gain",
        f"Capital gain net income $750 is investment income (Pub 596 (2026) Worksheet 1 lines 5, 7, 14, p. 7), under $12,200. Earned income $9,400, "
        f"AGI $10,150 (below the $10,860 threshold phaseout amount, Rev. Proc. 2025-32 sec. 3.06, so line 6 = line 2). {s}.")

c, s = calc(2025, 11000, 11000, False, 0)
refusal(2025,
        "Florentyna is 63, single, a U.S. citizen with a valid SSN, and lived in the United States all of 2025. She has no qualifying children and no "
        "one can claim her as a dependent or qualifying child. She earned $11,000 in wages and received $9,600 in Social Security benefits (Form "
        "SSA-1099 box 5); she has no other income and no adjustments. She files as single. How much earned income credit can she claim for 2025?",
        hh([person("florentyna", 63, income={"wages": 11000, "social_security_benefits": 9600}, agi=11000, marital=UNMARRIED, ret=files())]),
        "florentyna", c, "social security",
        f"2025 Form 1040 instructions, Social Security Benefits Worksheet (p. 32): line 1 $9,600, line 2 $4,800, line 3 $11,000, line 5 $15,800, "
        f"line 6 $0, line 7 $15,800, line 8 $25,000; line 9 No, so none taxable and AGI is $11,000. Benefits are not earned income (Pub 596 (2025) "
        f"Rule 7, p. 8). {s}. {WS[2025]}.")

c, s = calc(2024, 23750, 23750, False, 2)
refusal(2024,
        "Gideon is 36, unmarried, a U.S. citizen with a valid SSN, and files as head of household for 2024. His children Hester (4) and Ira (9), U.S. "
        "citizens with valid SSNs, lived with him in his U.S. home all year, have no income and file no return: two qualifying children. He paid all "
        "$13,700 of the cost of keeping up the home. His only income was $23,750 in wages (AGI $23,750). What was his 2024 earned income credit?",
        hh([person("gideon", 36, income={"wages": 23750}, agi=23750, marital=UNMARRIED, ret=files(["hester", "ira"])), kid("hester", 4), kid("ira", 9)],
           [rel("hester", "child", "gideon"), rel("ira", "child", "gideon")], [lived("gideon", "hester"), lived("gideon", "ira")],
           [{"members": ["gideon", "hester", "ira"], "upkeep_paid_by": {"gideon": 13700}}]),
        "gideon", c, "2024",
        f"Tax year 2024. {s} (AGI equals earned income, so line 6 = line 2). {WS[2024]}.")

c, s = calc(2025, 25400, 25400, False, 1)
refusal(2025,
        "Honoria is 34, unmarried, a U.S. citizen with a valid SSN, and files as head of household for 2025. Her son Jasper, 8, a U.S. citizen with a "
        "valid SSN, lived with her in her U.S. home all year, has no income and files no return: one qualifying child. She paid all $12,600 of the cost "
        "of keeping up the home. She earned $27,300 in wages and her side business had a $1,900 net loss (Schedule C line 31), so she files no "
        "Schedule SE. Her AGI is $25,400. What is her 2025 earned income credit?",
        hh([person("honoria", 34, income={"wages": 27300, "self_employment": -1900}, agi=25400, marital=UNMARRIED, ret=files(["jasper"])), kid("jasper", 8)],
           [rel("jasper", "child", "honoria")], [lived("honoria", "jasper")], [{"members": ["honoria", "jasper"], "upkeep_paid_by": {"honoria": 12600}}]),
        "honoria", c, "loss",
        f"{WSB}: Part 2 line 2b -$1,900, line 2c -$1,900; Part 4 line 4a $27,300, line 4b $25,400; line 6 $25,400; lines 8-9: AGI equals line 6, "
        f"so line 11 = line 7. {s}.")

c, s = calc(2026, 12300, 13500, False, 0)
refusal(2026,
        "Isidore is 45, single, a U.S. citizen with a valid SSN, and lived in the United States all of 2026. He has no qualifying children and no one "
        "can claim him as a dependent or qualifying child. He earned $12,300 in wages and won $1,200 at a casino (Form W-2G); he does not itemize. "
        "His AGI is $13,500. He files as single. What is his 2026 earned income credit?",
        hh([person("isidore", 45, income={"wages": 12300, "gambling_winnings": 1200}, agi=13500, marital=UNMARRIED, ret=files())]),
        "isidore", c, "gambling",
        f"Gambling winnings are not earned income (Pub 596 (2026) Rule 7, p. 8); earned income $12,300, AGI $13,500. {s}. {WS[2026]}.")

c, s = calc(2026, 16800, 17250, True, 0)
fm, _, sm = joint("jolyon", "kerensa")
refusal(2026,
        "Jolyon (30) and Kerensa (32) are married, file jointly for 2026, are U.S. citizens with valid SSNs, lived in the United States all year, and "
        "neither can be claimed as anyone's dependent or qualifying child. They have no qualifying children. Jolyon earned $9,600 and Kerensa $7,200 in "
        "wages, and Kerensa received $450 of jury duty pay that she kept. Their AGI is $17,250. What is their 2026 EITC?",
        hh([person("jolyon", 30, income={"wages": 9600}, agi=17250, marital=fm, ret=files(joint_with="kerensa")),
            person("kerensa", 32, income={"wages": 7200, "jury_duty_pay": 450}, marital=sm)], living=[lived("jolyon", "kerensa")]),
        "jolyon", c, "jury",
        f"Jury duty pay is other income, not earned income; earned income $16,800, AGI $17,250, below the $18,140 MFJ threshold phaseout amount "
        f"(Rev. Proc. 2025-32 sec. 3.06), so line 6 = line 2. {s}.")

c, s = calc(2026, 31400, 33400, False, 3)
refusal(2026,
        "Leocadia is 39, unmarried, a U.S. citizen with a valid SSN, and files as head of household for 2026. Her children Mabel (2), Nico (6) and Orla "
        "(10), U.S. citizens with valid SSNs, lived with her in her U.S. home all year, have no income and file no return: three qualifying children. She "
        "paid all $17,400 of the cost of keeping up the home. She earned $31,400 in wages, and a lender canceled $2,000 of her credit card debt (Form "
        "1099-C); she was not insolvent and no exclusion applies. Her AGI is $33,400. How much EITC can she claim for 2026?",
        hh([person("leocadia", 39, income={"wages": 31400, "canceled_debt": 2000}, agi=33400, marital=UNMARRIED, ret=files(["mabel", "nico", "orla"])),
            kid("mabel", 2), kid("nico", 6), kid("orla", 10)],
           [rel(k, "child", "leocadia") for k in ("mabel", "nico", "orla")], [lived("leocadia", k) for k in ("mabel", "nico", "orla")],
           [{"members": ["leocadia", "mabel", "nico", "orla"], "upkeep_paid_by": {"leocadia": 17400}}]),
        "leocadia", c, "debt",
        f"Canceled debt is other income, not earned income; earned income $31,400, AGI $33,400. {s}. {WS[2026]}.")

# ---------------- checks ----------------
ids = [s["id"] for s in S]
assert len(ids) == len(set(ids))
for s in S:
    people = {p["id"]: p for p in s["household"]["people"]}
    seen = set()
    for p in people.values():
        k = (p["age_at_end_of_year"], json.dumps(p.get("income", {}), sort_keys=True))
        assert k not in seen, (s["id"], k)
        seen.add(k)
    e = s["expected"]
    for uid in e.get("eitc", {}):
        assert uid in people, (s["id"], uid)
    for cid, w in e.get("definitions", {}).get("qualifying_child_claims", {}).items():
        assert cid in people and w["winner"] in people
    for m in e.get("missing_facts", []):
        assert (m.get("unit") or m.get("child")) in people
        assert len(set(m.get("branch_credits", m.get("branch_winners", [])))) == 2, s["id"]
    if s["category"] == "refusal":
        assert all(isinstance(u["credit"], int) for u in e["eitc"].values())

doc = {"version": "heldout-1", "description": "Held-out EITC scenarios written to eval/scenarios/HELDOUT_SPEC.md. Expected answers come only "
       "from the IRS EIC Tables, Pub 596, the 2025 Form 1040 instructions and Rev. Procs. 2024-40/2025-32; no engine or PolicyEngine output was used.",
       "count": len(S), "scenarios": S}
open(OUT, "w").write(json.dumps(doc, indent=2) + "\n")
from collections import Counter
print(len(S), Counter(s["category"] for s in S), Counter(s["tax_year"] for s in S))
