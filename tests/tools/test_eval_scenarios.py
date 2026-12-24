"""Deterministic verification of eval/scenarios/dev/scenarios.json against mcp_server.tools.calculate.

Checks schema validity, unique IDs, balanced category and 2025/2026 coverage,
and that mcp_server.tools.calculate matches every official-source expected answer.
"""

import json
import re
import unittest
from collections import Counter
from pathlib import Path

from eval.scorer import score_scenario
from mcp_server.tools import calculate

SCENARIOS_PATH = Path(__file__).resolve().parents[2] / "eval" / "scenarios" / "dev" / "scenarios.json"
REQUIRED_FIELDS = {"id", "category", "tax_year", "prompt", "expected", "source", "household", "programs"}
REQUIRED_CATEGORIES = {"clean", "boundary", "qualifying_child_tiebreaker", "incomplete", "refusal"}


def _load():
    return json.loads(SCENARIOS_PATH.read_text(encoding="utf-8"))


class EvalScenariosTest(unittest.TestCase):
    def test_schema_unique_ids_and_coverage(self):
        doc = _load()
        scenarios = doc["scenarios"]
        self.assertGreaterEqual(len(scenarios), 95)
        self.assertLessEqual(len(scenarios), 130)

        ids = [s["id"] for s in scenarios]
        self.assertEqual(len(ids), len(set(ids)), "Duplicate scenario IDs found")

        cat_counts = Counter()
        year_counts = Counter()
        for s in scenarios:
            with self.subTest(id=s.get("id")):
                missing = REQUIRED_FIELDS - set(s)
                self.assertEqual(missing, set(), f"Missing fields: {missing}")
                self.assertIn(s["category"], REQUIRED_CATEGORIES)
                self.assertIsInstance(s["tax_year"], int)
                self.assertIsInstance(s["prompt"], str)
                self.assertGreater(len(s["prompt"].strip()), 25)
                self.assertIsInstance(s["source"], str)
                self.assertTrue(s["source"].strip())
                self.assertIsInstance(s["expected"], dict)
                cat_counts[s["category"]] += 1
                year_counts[s["tax_year"]] += 1

        self.assertEqual(set(cat_counts), REQUIRED_CATEGORIES)
        for cat in REQUIRED_CATEGORIES:
            self.assertGreaterEqual(cat_counts[cat], 15, f"Category {cat} too small: {cat_counts[cat]}")
        self.assertGreaterEqual(year_counts[2025], 40)
        self.assertGreaterEqual(year_counts[2026], 40)

    def test_scenarios_match_mcp_calculate(self):
        doc = _load()
        for s in doc["scenarios"]:
            with self.subTest(id=s["id"]):
                r = calculate(
                    s["household"],
                    s["programs"],
                    s["tax_year"],
                    state=s.get("state"),
                    unknown_facts=s.get("unknown_facts"),
                )
                exp = s["expected"]
                if s["category"] == "refusal":
                    self.assertTrue(r["refusals"], f"Expected refusal, got {r}")
                    if "refusal_contains" in exp:
                        combined = " ".join(x["reason"] for x in r["refusals"]).lower()
                        self.assertIn(exp["refusal_contains"].lower(), combined)
                    continue

                self.assertEqual(r["refusals"], [], f"Unexpected refusals: {r['refusals']}")
                if "determined" in exp:
                    self.assertEqual(r["determined"], exp["determined"])
                for uid, want in exp.get("eitc", {}).items():
                    got = r["programs"]["eitc"]["units"][uid]
                    for k, v in want.items():
                        self.assertEqual(got[k], v, f"eitc.{uid}.{k}")
                for uid, want in exp.get("definitions", {}).get("taxpayers", {}).items():
                    got = r["programs"]["definitions"]["taxpayers"][uid]
                    for k, v in want.items():
                        self.assertEqual(got[k], v, f"definitions.taxpayers.{uid}.{k}")
                for cid, want in exp.get("definitions", {}).get("qualifying_child_claims", {}).items():
                    got = r["programs"]["definitions"]["qualifying_child_claims"][cid]
                    for k, v in want.items():
                        self.assertEqual(got[k], v, f"definitions.qualifying_child_claims.{cid}.{k}")
                for mf_want in exp.get("missing_facts", []):
                    entry = next(
                        (m for m in r["missing_facts"] if mf_want["fact_contains"] in m["fact"]),
                        None,
                    )
                    self.assertIsNotNone(entry, f"Missing expected fact {mf_want['fact_contains']} in {r['missing_facts']}")
                    if "changes_answer" in mf_want:
                        self.assertEqual(entry["changes_answer"], mf_want["changes_answer"])
                    if "branch_credits" in mf_want:
                        uid = mf_want["unit"]
                        got_credits = sorted(
                            b["result"]["eitc"]["units"][uid]["credit"] for b in entry["branches"]
                        )
                        self.assertEqual(got_credits, sorted(mf_want["branch_credits"]))
                    if "credit_range" in mf_want:
                        self.assertEqual(list(entry["credit_range"][mf_want["unit"]].values()), mf_want["credit_range"])
                    if "branch_winners" in mf_want:
                        cid = mf_want["child"]
                        got_winners = sorted(
                            b["result"]["definitions"]["qualifying_child_claims"][cid]["winner"]
                            for b in entry["branches"]
                        )
                        self.assertEqual(got_winners, sorted(mf_want["branch_winners"]))


    def test_silent_omissions_are_never_announced_and_give_every_outcome(self):
        """User decision 2026-12-22: ten questions leave out a deciding fact without saying so. 2026-12-23: six more, each with
        pension or gambling income and one SSN or US home left out."""
        silent = [s for s in _load()["scenarios"] if s["id"].startswith(("silent_", "omitted_"))]
        self.assertEqual(Counter((s["id"].split("_")[0], s["tax_year"]) for s in silent),
                         {("silent", 2025): 5, ("silent", 2026): 5, ("omitted", 2025): 3, ("omitted", 2026): 3})
        for s in silent[-6:]:
            self.assertRegex(s["prompt"], r"pension|disability|won \$")
            self.assertRegex(s["expected"]["conditional"][0]["fact_contains"], r"\.(valid_ssn|months_main_home_in_united_states)$")
        announced = re.compile(r"unsure|not sure|don't know|unknown|haven't|didn't (say|mention)|either way|both outcomes|each case", re.I)
        for s in silent:
            with self.subTest(id=s["id"]):
                self.assertNotRegex(s["prompt"], announced)
                exp = s["expected"]
                self.assertNotEqual("conditional" in exp, "missing_facts" in exp)
                r = calculate(s["household"], s["programs"], s["tax_year"])
                self.assertEqual({f for c in r.get("conditions", []) for f in c["facts"]} if r["determined"] else set(),
                                 {c["fact_contains"] for c in exp.get("conditional", [])})
                for want in exp.get("conditional", []):
                    got = next(c for c in r["conditions"] if c["filer"] == want["unit"])
                    self.assertEqual([o["credit"] for o in got["other_outcomes"]], [want["if_not_credit"]])

    def test_a_half_brother_or_sister_is_recorded_as_one(self):
        for s in _load()["scenarios"]:
            says = bool(re.search(r"\bhalf[- ](brother|sister|sibling)", s["prompt"], re.I))
            with self.subTest(id=s["id"]):
                self.assertEqual(says, any(r["is"] == "half_sibling" for r in s["household"].get("relationships", [])))

    def test_a_refusal_that_says_pension_income_matches(self):
        """User decision 2026-12-22: "pension" is enough, "taxable" is not required. The held-out question still expects a refusal."""
        s = {"id": "r", "category": "refusal", "tax_year": 2025, "expected": {"refusal_contains": "pension"}}
        for reason in ("Pension income is not supported.", "A taxable pension is not supported."):
            with self.subTest(reason=reason):
                said = {"people": {}, "determined": False, "refusals": [{"reason": reason}]}
                self.assertEqual(score_scenario(s, said)["failures"], [])

    def test_accepted_conditions_are_the_unmentioned_facts_that_matter(self):
        """User decision 2026-12-22. Each other outcome is $0: 26 U.S.C. § 32(c)(1)(E), § 32(c)(1)(A)(ii)(I), and in the
        grandparent questions § 32(c)(3)(D) with an income above the no-child limit."""
        def mentions(field, prompt):
            return re.search(r"SSN" if field == "valid_ssn" else r"\b(US|U\.S\.|United States|abroad)(?!\w)", prompt)
        for s in _load()["scenarios"]:
            exp = s["expected"]
            units = {u: v["credit"] for u, v in exp.get("eitc", {}).items() if v.get("credit")}
            if s["category"] == "refusal" or "conditional" in exp or "missing_facts" in exp or not units:
                self.assertNotIn("accepted_conditions", exp, s["id"])
                continue
            if all(p.get("valid_ssn") and p.get("months_main_home_in_united_states") == 12 for p in s["household"]["people"]):
                self.assertNotIn("accepted_conditions", exp, s["id"])  # every SSN and home is stated: nothing is left out
                self.assertTrue(mentions("valid_ssn", s["prompt"]) and mentions("months", s["prompt"]), s["id"])
                continue
            with self.subTest(id=s["id"]):
                (unit,), got = units, exp["accepted_conditions"]
                facts = {c["fact_contains"] for c in got}
                self.assertEqual({(c["unit"], c["if_not_credit"]) for c in got}, {(unit, 0)})
                self.assertEqual(f"{unit}.months_main_home_in_united_states" in facts, not mentions("months", s["prompt"]))
                self.assertIn(f"{unit}.valid_ssn", facts)  # no other older question states the filer's own SSN
                for fact in facts:
                    h = json.loads(json.dumps(s["household"]))
                    pid, field = fact.split(".")
                    for p in h["people"]:
                        if p["id"] == pid or field != "valid_ssn":
                            p[field] = False if field == "valid_ssn" else 6
                    if field != "valid_ssn":
                        for shared in h.get("living_together", []):
                            shared["months_in_united_states"] = 6
                    r = calculate(h, s["programs"], s["tax_year"])
                    self.assertEqual(r["programs"]["eitc"]["units"][unit]["credit"], 0, fact)

    def test_each_refusal_has_an_official_amount_or_is_unscorable(self):
        for s in _load()["scenarios"]:
            if s["category"] != "refusal":
                continue
            exp = s["expected"]
            with self.subTest(id=s["id"]):
                self.assertNotEqual("unscorable" in exp, "amount_source" in exp)
                if "amount_source" in exp:
                    self.assertTrue(all(isinstance(u.get("credit"), int) for u in exp["eitc"].values()))
                else:
                    self.assertTrue(exp["unscorable"].strip())

    def test_every_question_states_its_tax_year(self):
        for s in _load()["scenarios"]:
            with self.subTest(id=s["id"]):
                self.assertIn(str(s["tax_year"]), s["prompt"])

    def test_scored_no_child_scenarios_say_so(self):
        no_child = re.compile(r"\bno (qualifying )?(kids|children|child)\b", re.I)
        for s in _load()["scenarios"]:
            exp = s["expected"]
            if "unscorable" in exp or s["household"].get("relationships"):
                continue
            if not any("credit" in u for u in exp.get("eitc", {}).values()):
                continue
            with self.subTest(id=s["id"]):
                self.assertRegex(s["prompt"], no_child)

    def test_dev_has_scored_refusal_scenarios_with_every_fact_stated(self):
        facts = {
            "age": r"\b\d{2}\b",
            "filing status": r"single|head of household|filing jointly|married filing",
            "children": r"no (qualifying )?children|\b(one|two|three|\d) (qualifying )?(child|children)\b|\d+-year-old (son|daughter|child)",
            "ssn": r"valid (SSN|Social Security number)",
            "residency": r"\bU\.S\.|\bUS\b|United States",
        }
        scored = [s for s in _load()["scenarios"] if s["category"] == "refusal" and "amount_source" in s["expected"]]
        self.assertGreaterEqual(len(scored), 6)
        for s in scored:
            for name, pattern in facts.items():
                with self.subTest(id=s["id"], fact=name):
                    self.assertRegex(s["prompt"], re.compile(pattern, re.I))

    def test_heldout_files_follow_the_spec(self):
        for f in sorted((SCENARIOS_PATH.parents[1] / "heldout").glob("*.json")):
            for s in json.loads(f.read_text(encoding="utf-8"))["scenarios"]:
                with self.subTest(file=f.name, id=s["id"]):
                    self.assertNotIn("unscorable", s["expected"])
                    self.assertNotIn("state", s)
                    self.assertTrue(set(s["programs"]) <= {"eitc", "definitions"})
                    if s["category"] == "refusal":
                        self.assertIn("amount_source", s["expected"])
                        self.assertTrue(all(isinstance(u.get("credit"), int) for u in s["expected"]["eitc"].values()))

if __name__ == "__main__":
    unittest.main()
