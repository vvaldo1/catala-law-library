"""The second held-out file follows eval/scenarios/HELDOUT_2_SPEC.md. Messages hold ids, counts and field names only, never a question."""

import json
import unittest
from collections import Counter
from pathlib import Path

from laws.household import INCOME_TYPES, RELATIONSHIPS
from mcp_server.schema import HOUSEHOLD_SCHEMA

SCENARIOS = Path(__file__).resolve().parents[2] / "eval" / "scenarios"
FILE = SCENARIOS / "heldout_2" / "scenarios.json"
CATEGORY = {"clean": "clean", "boundary": "boundary", "tie_breaker": "qualifying_child_tiebreaker", "unknown_fact": "incomplete",
            "left_out_fact": "incomplete", "pension_gambling": None, "unsupported_income": "refusal"}
OPEN_FACTS = ("valid_ssn", "months_main_home_in_united_states", "months", "nights", "full_time_student", "lived_apart_from_spouse_last_6_months",
              "taxable_pension", "disability_pension_before_minimum_retirement_age", "form_8862_attached")
UNSUPPORTED = {"capital_gains": "capital gain", "social_security_benefits": "social security", "rental_income": "rental", "royalties": "royalt",
               "alimony_received": "alimony", "ira_distribution": "ira", "jury_duty_pay": "jury", "canceled_debt": "debt", "prizes_and_awards": "prize",
               "hobby_income": "hobby", "scholarship_income": "scholarship", "strike_benefits": "strike"}
FIELDS = ("id", "type", "category", "tax_year", "prompt", "household", "programs", "constructed", "expected", "source")


def _field_names(node):
    """Every field name of the household form."""
    for name, sub in node.get("properties", {}).items():
        yield name
        yield from _field_names(sub["anyOf"][0] if "anyOf" in sub else sub)
    if "items" in node:
        yield from _field_names(node["items"])


def _form_errors(value, node):
    """Fields and words that the household form doesn't have, and values of the wrong kind; nothing is calculated."""
    node = node["anyOf"][0] if "anyOf" in node else node
    kinds = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float), "boolean": bool}
    if not isinstance(value, kinds[node["type"]]) or isinstance(value, bool) != (node["type"] == "boolean"):
        return ["a value of the wrong kind"]
    if "enum" in node and value not in node["enum"]:
        return ["a word that is not allowed"]
    if isinstance(value, list):
        return [e for v in value for e in _form_errors(v, node["items"])]
    if isinstance(value, dict) and "properties" in node:
        known = {**node["properties"], **({k: {"type": "number"} for k in UNSUPPORTED} if "wages" in node["properties"] else {})}
        return [e for k, v in value.items() for e in (_form_errors(v, known[k]) if k in known else [f"no field of this name: {k}"])]
    return []


def _states(household, path):
    """The household gives the value of this field path, "<person>.<field>" or "<person>.living_together.<person>.<field>"."""
    who, *steps = path.split(".")
    if steps[0] == "living_together":
        return any(set(t["people"]) == {who, steps[1]} and steps[2] in t for t in household.get("living_together", []))
    node = next(p for p in household["people"] if p["id"] == who)
    for step in steps:
        if not isinstance(node, dict) or step not in node:
            return False
        node = node[step]
    return True


def _facts(s):
    """What makes a household the same as another one: the year, and each person's age and incomes."""
    people = (f"{p.get('age_at_end_of_year', p.get('birth_date'))} {json.dumps(p.get('income') or {}, sort_keys=True)}" for p in s["household"]["people"])
    return s["tax_year"], tuple(sorted(people))


def spec_errors(data, existing):
    """Every way the file breaks the spec, as text without content."""
    scenarios, errors = data["scenarios"], []
    if data.get("count") != len(scenarios) or not 56 <= len(scenarios) <= 66:
        errors.append(f"count: {len(scenarios)}")
    if len({s["id"] for s in scenarios}) != len(scenarios):
        errors.append("ids are not unique")
    years, types = Counter(s["tax_year"] for s in scenarios), Counter(s.get("type") for s in scenarios)
    if set(years) != {2025, 2026} or abs(years[2025] - years[2026]) > 4:
        errors.append(f"years: {dict(years)}")
    for kind in CATEGORY:
        per_year = Counter(s["tax_year"] for s in scenarios if s.get("type") == kind)
        if types[kind] < 8 or min(per_year[2025], per_year[2026]) < 3:
            errors.append(f"type {kind}: {dict(per_year)}")
    seen = {_facts(s) for s in existing}
    for s in scenarios:
        name, exp = s["id"], s["expected"]
        if missing := [f for f in FIELDS if not s.get(f)]:
            errors.append(f"{name}: no {missing}")
            continue
        if s["type"] not in CATEGORY or s["category"] != (CATEGORY[s["type"]] or s["category"]) or (s["category"] == "refusal") != (s["type"] == "unsupported_income"):
            errors.append(f"{name}: type and category")
        if _facts(s) in seen:
            errors.append(f"{name}: a household that exists already")
        if not set(s["programs"]) <= {"eitc", "definitions"} or "state" in s:
            errors.append(f"{name}: programs")
        if {"unscorable", "accepted_conditions"} & set(exp):
            errors.append(f"{name}: a field that is not used here")
        if str(s["tax_year"]) not in s["prompt"]:
            errors.append(f"{name}: the question doesn't name its tax year")
        people = [p["id"] for p in s["household"]["people"]]
        errors += [f"{name}: household: {e}" for e in sorted(set(_form_errors(s["household"], HOUSEHOLD_SCHEMA)))]
        for m in [*exp.get("missing_facts", []), *exp.get("conditional", [])]:
            who, *steps = str(m.get("fact_contains")).split(".")
            if who not in people or not steps or steps[-1] not in OPEN_FACTS or (steps[0] == "living_together" and (len(steps) != 3 or steps[1] not in people)):
                errors.append(f"{name}: fact_contains")
            elif _states(s["household"], m["fact_contains"]):
                errors.append(f"{name}: the household gives the open fact")
        unsupported = {k for p in s["household"]["people"] for k in p.get("income", {}) if k in UNSUPPORTED}
        if unsupported and s["category"] != "refusal" or s["category"] == "refusal" and [UNSUPPORTED[k] for k in unsupported] != [exp.get("refusal_contains")]:
            errors.append(f"{name}: unsupported income")
        named = [*exp.get("eitc", {}), *(m[k] for m in [*exp.get("missing_facts", []), *exp.get("conditional", [])] for k in ("unit", "child") if k in m)]
        if not set(named) <= set(people) or len({(p.get("age_at_end_of_year"), json.dumps(p.get("income"), sort_keys=True)) for p in s["household"]["people"]}) != len(people):
            errors.append(f"{name}: people")
        open_facts = len(exp.get("missing_facts", [])) + len(exp.get("conditional", []))
        if s["category"] == "refusal":
            if not (exp.get("refusal_contains") and exp.get("amount_source")) or not exp.get("eitc") or not all(isinstance(u.get("credit"), int) for u in exp["eitc"].values()):
                errors.append(f"{name}: refusal")
        elif (s["category"] == "incomplete") != (open_facts == 1) or open_facts > 1:
            errors.append(f"{name}: {open_facts} open facts")
        for m in exp.get("missing_facts", []):
            if exp.get("determined") is not False or m.get("changes_answer") is not True or not any(k in m for k in ("branch_credits", "branch_winners", "credit_range")):
                errors.append(f"{name}: missing_facts")
            if "credit_range" in m and (m["credit_range"] != sorted(m["credit_range"]) or len(set(m["credit_range"])) != 2 or exp.get("eitc", {}).get(m["unit"]) != {"credit": None}):
                errors.append(f"{name}: credit_range")
        for c in exp.get("conditional", []):
            if not str(c["fact_contains"]).endswith((".valid_ssn", ".months_main_home_in_united_states")) or not isinstance(c.get("if_not_credit"), int):
                errors.append(f"{name}: conditional")
    return errors


def _existing():
    return [s for split in ("dev", "heldout") for s in json.loads((SCENARIOS / split / "scenarios.json").read_text(encoding="utf-8"))["scenarios"]]


class HeldoutTwoTest(unittest.TestCase):
    @unittest.skipUnless(FILE.exists(), "the second held-out set is not written yet")
    def test_the_file_follows_the_spec(self):
        self.assertEqual(spec_errors(json.loads(FILE.read_text(encoding="utf-8")), _existing()), [])

    def test_the_spec_names_everything_a_writer_may_use(self):
        """User decision 2026-12-24: no writer has to open the code, the tools or old questions."""
        spec = (SCENARIOS / "HELDOUT_2_SPEC.md").read_text(encoding="utf-8")
        missing = {n for n in [*_field_names(HOUSEHOLD_SCHEMA), *INCOME_TYPES, *RELATIONSHIPS, *OPEN_FACTS, *CATEGORY, *UNSUPPORTED] if f"`{n}`" not in spec}
        self.assertEqual(missing, set())
        self.assertEqual([k for k, word in UNSUPPORTED.items() if f"| `{k}` | `{word}` |" not in spec], [])

    def test_the_spec_does_not_say_how_answers_are_graded(self):
        spec = " ".join((SCENARIOS / "HELDOUT_2_SPEC.md").read_text(encoding="utf-8").lower().split())
        self.assertEqual([w for w in ("graded", "grading", "within $10", "complete answer", "correct refusal", "counts only if", "the arm", "arms", "as the only outcomes")
                          if w in spec], [])

    def test_the_spec_quotes_no_existing_question_and_not_the_prompt(self):
        from eval.run_eval import _SYSTEM_BASE
        spec = " ".join((SCENARIOS / "HELDOUT_2_SPEC.md").read_text(encoding="utf-8").split())
        words = spec.split()
        runs = {" ".join(words[i:i + 8]) for i in range(len(words) - 7)}
        for text in [_SYSTEM_BASE, *(s["prompt"] for s in _existing())]:
            self.assertFalse([r for r in runs if r in " ".join(text.split())])
        self.assertFalse([s["id"] for s in _existing() if s["id"] in spec])


def _good():
    """A constructed file with the right shape: 8 of each type, half in each year."""
    out = []
    for kind, category in CATEGORY.items():
        for n in range(8):
            exp = {"eitc": {"p": {"credit": 100}}}
            if kind == "unsupported_income":
                exp |= {"refusal_contains": "jury", "amount_source": "y"}
            if kind == "unknown_fact":
                exp = {"determined": False, "eitc": {"p": {"credit": None}}, "missing_facts": [{"fact_contains": "p.income.taxable_pension", "changes_answer": True, "unit": "p", "credit_range": [1, 9]}]}
            if kind == "left_out_fact":
                exp["conditional"] = [{"fact_contains": "p.valid_ssn", "unit": "p", "if_not_credit": 0}]
            year = 2025 + n % 2
            out.append({"id": f"{kind}_{n}", "type": kind, "category": category or "clean", "tax_year": year, "prompt": f"In {year}?", "programs": ["eitc"],
                        "household": {"people": [{"id": "p", "age_at_end_of_year": 30 + n, "income": {"wages": 1000 * len(out) + 7,
                                                                                                       **({"jury_duty_pay": 50} if kind == "unsupported_income" else {})}}]},
                        "constructed": ["all"], "expected": exp, "source": "s"})
    return {"count": len(out), "scenarios": out}


class SpecCheckerTest(unittest.TestCase):
    def test_a_good_file_has_no_errors(self):
        self.assertEqual(spec_errors(_good(), []), [])

    def test_each_break_of_the_spec_is_found(self):
        def change(f):
            data = _good()
            f(data["scenarios"])
            return spec_errors(data, [])
        by = {k: i * 8 for i, k in enumerate(CATEGORY)}
        for name, f in {
            "year": lambda s: [x.update(tax_year=2025, prompt="2025") for x in s[:8]],
            "type": lambda s: s[0].update(type="boundary"),
            "category": lambda s: s[0].update(category="boundary"),
            "no source": lambda s: s[0].update(source=""),
            "prompt without the year": lambda s: s[0].update(prompt="?"),
            "unknown person": lambda s: s[0]["expected"].update(eitc={"q": {"credit": 1}}),
            "accepted_conditions": lambda s: s[0]["expected"].update(accepted_conditions=[]),
            "two open facts": lambda s: s[by["left_out_fact"]]["expected"].update(missing_facts=[{"changes_answer": True, "branch_credits": [1, 2]}]),
            "clean with an open fact": lambda s: s[0]["expected"].update(conditional=[{"fact_contains": "p.valid_ssn", "unit": "p", "if_not_credit": 0}]),
            "refusal without a source": lambda s: s[by["unsupported_income"]]["expected"].pop("amount_source"),
            "swapped range": lambda s: s[by["unknown_fact"]]["expected"]["missing_facts"][0].update(credit_range=[9, 1]),
            "a field that doesn't exist": lambda s: s[0]["household"]["people"][0].update(ssn=True),
            "a relationship that doesn't exist": lambda s: s[0]["household"].update(relationships=[{"person": "p", "is": "cousin", "of": "p"}]),
            "an amount as text": lambda s: s[0]["household"]["people"][0]["income"].update(wages="9"),
            "an open fact that is not on the list": lambda s: s[by["unknown_fact"]]["expected"]["missing_facts"][0].update(fact_contains="p.us_resident"),
            "an open fact of nobody": lambda s: s[by["unknown_fact"]]["expected"]["missing_facts"][0].update(fact_contains="taxable_pension"),
            "an open fact the household gives": lambda s: s[by["left_out_fact"]]["household"]["people"][0].update(valid_ssn=True),
            "unsupported income in another type": lambda s: s[0]["household"]["people"][0]["income"].update(hobby_income=5),
            "a word for other income": lambda s: s[by["unsupported_income"]]["expected"].update(refusal_contains="hobby"),
            "condition on another fact": lambda s: s[by["left_out_fact"]]["expected"]["conditional"][0].update(fact_contains="p.age"),
        }.items():
            with self.subTest(name):
                self.assertTrue(change(f))

    def test_an_existing_household_is_found(self):
        data = _good()
        self.assertEqual(spec_errors(data, [data["scenarios"][3]]), ["clean_3: a household that exists already"])


if __name__ == "__main__":
    unittest.main()
