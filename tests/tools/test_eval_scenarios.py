"""Deterministic verification of eval/scenarios/dev/scenarios.json against mcp_server.tools.calculate.

Checks schema validity, unique IDs, balanced category and 2025/2026 coverage,
and that mcp_server.tools.calculate matches every official-source expected answer.
"""

import json
import re
import unittest
from collections import Counter
from pathlib import Path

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
        self.assertLessEqual(len(scenarios), 110)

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
                    if "branch_winners" in mf_want:
                        cid = mf_want["child"]
                        got_winners = sorted(
                            b["result"]["definitions"]["qualifying_child_claims"][cid]["winner"]
                            for b in entry["branches"]
                        )
                        self.assertEqual(got_winners, sorted(mf_want["branch_winners"]))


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
