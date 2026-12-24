"""calculate with pension and gambling income: what it asks for, what it counts and what it still refuses.

Every household here is constructed; amounts are rows of the 2025 EIC Table.
"""

import json
import unittest

from mcp_server.schema import HOUSEHOLD_SCHEMA
from mcp_server.tools import calculate, coverage, required_facts
from tests.boundary.test_eitc_boundaries import _table_credit

BOTH = ["definitions", "eitc"]
DISABILITY = "disability_pension_before_minimum_retirement_age"
KIND, PART = f"ann.income.{DISABILITY}", "ann.income.taxable_pension"


def _ann(income, child=False, **facts):
    h = {"people": [{"id": "ann", "age_at_end_of_year": 60, "valid_ssn": True, "months_main_home_in_united_states": 12,
                     "income": income, "tax_return": {"claims_as_qualifying_child": ["bo"] if child else []}, **facts}]}
    if child:
        h["people"].append({"id": "bo", "age_at_end_of_year": 8, "valid_ssn": True})
        h["relationships"] = [{"person": "bo", "is": "child", "of": "ann"}]
        h["living_together"] = [{"people": ["ann", "bo"], "months": 12}]
    return h


def _table(amount, kids=0):
    return _table_credit(2025, "single", kids, amount)


class ToolTest(unittest.TestCase):
    def ask(self, h, determined, programs=("eitc",), **kwargs):
        r = calculate(h, list(programs), 2025, **kwargs)
        self.assertEqual((r["status"], r["determined"]), ("calculated", determined), r["refusals"])
        return r, r["programs"].get("eitc", {}).get("units", {}).get("ann")

    def missing(self, r):
        return [m for m in r["missing_facts"] if not m["fact"].endswith(".support_received")]


class PensionKindTest(ToolTest):
    """Pub. 596 (2025) p. 9: disability retirement pay before minimum retirement age is earned income."""

    def test_asked_when_it_changes_the_credit(self):
        for unstated in ({}, {DISABILITY: None}):
            with self.subTest(unstated=unstated):
                r, unit = self.ask(_ann({"wages": 5000, "taxable_pension": 5000, **unstated}), False)
                (m,) = self.missing(r)
                self.assertEqual((m["fact"], m["changes_answer"], unit["credit"]), (KIND, True, None))
                self.assertIn("32(c)(2)", m["legal_test"])
                self.assertEqual({b["result"]["eitc"]["units"]["ann"]["credit"] for b in m["branches"]}, {_table(5000), _table(10000)})
                self.assertIn(KIND, r["not_final"])
                self.assertEqual((unit["agi"], unit["earned_income"], unit["table_amount_at_earned_income"]), (10000, None, None))

    def test_not_asked_when_it_changes_nothing(self):
        r, unit = self.ask(_ann({"wages": 20000, "taxable_pension": 3000}, child=True), True)
        self.assertEqual((self.missing(r), unit["credit"]), ([], _table(20000, 1)))

    def test_not_asked_when_stated(self):
        for income, credit in (({"taxable_pension": 5000, DISABILITY: 0}, _table(5000)), ({DISABILITY: 5000}, _table(10000))):
            with self.subTest(income=income):
                r, unit = self.ask(_ann({"wages": 5000, **income}), True)
                self.assertEqual((self.missing(r), unit["credit"]), ([], credit))

    def test_marked_unknown_by_name(self):
        r, _ = self.ask(_ann({"wages": 5000, "taxable_pension": 5000}), False, unknown_facts=[KIND])
        self.assertEqual([m["fact"] for m in self.missing(r)], [KIND])


class TaxablePartTest(ToolTest):
    """26 U.S.C. § 72(b); 2025 Form 1040 instructions p. 28: the taxable part is asked for, never assumed."""

    def test_only_the_total_asks_for_the_taxable_part(self):
        r, unit = self.ask(_ann({"wages": 10000, DISABILITY: 0}, total_pension=9000), False)
        (m,) = self.missing(r)
        self.assertEqual((m["fact"], m["changes_answer"], m["branches"]), (PART, True, []))
        self.assertIn("72(b)", m["legal_test"])
        self.assertIn("never assume", m["note"])
        self.assertEqual((unit["credit"], unit["agi"], unit["table_amount_at_agi"]), (None, None, None))

    def test_the_kind_is_asked_for_with_it(self):
        for unstated in ({}, {DISABILITY: None}):
            with self.subTest(unstated=unstated):
                r, unit = self.ask(_ann({"wages": 5000, **unstated}, total_pension=5000), False)
                (m,) = self.missing(r)
                self.assertEqual((m["fact"], unit["credit"]), (f"{PART} and {KIND}", None))
                self.assertIn(DISABILITY, json.dumps(m["how_to_supply"]))

    def test_no_other_missing_fact_carries_an_amount_that_assumes_it(self):
        h = _ann({"wages": 20000, DISABILITY: 0}, child=True, total_pension=30000)
        h["people"][1]["valid_ssn"] = None
        r, unit = self.ask(h, False, BOTH)
        self.assertEqual({m["fact"] for m in self.missing(r)}, {PART, "bo.valid_ssn"})
        self.assertIsNone(unit["credit"])
        self.assertNotRegex(json.dumps(r), r'"credit": \d')

    def test_not_asked_when_no_taxable_part_changes_the_answer(self):
        r, unit = self.ask(_ann({"wages": 9000, DISABILITY: 0}, total_pension=1000), True)
        self.assertEqual((self.missing(r), unit["credit"], unit["agi"]), ([], _table(9000), None))
        self.assertIn(PART, [a.get("fact") for a in r["assumed"]])

    def test_a_stated_agi_does_not_turn_the_question_into_a_refusal(self):
        r, unit = self.ask(_ann({"wages": 10000, DISABILITY: 0}, total_pension=9000, agi=16000), False)
        self.assertEqual(([m["fact"] for m in self.missing(r)], unit["credit"]), ([PART], None))
        r, unit = self.ask(_ann({"wages": 10000, DISABILITY: 0, "taxable_pension": 6000}, total_pension=9000, agi=16000), True)
        self.assertEqual((unit["agi"], unit["credit"]), (16000, _table(16000)))

    def test_a_tie_breaker_waits_for_it(self):
        h = _ann({"wages": 20000}, child=True)
        h["people"].append({"id": "di", "age_at_end_of_year": 60, "income": {"wages": 15000, DISABILITY: 0}, "total_pension": 10000,
                            "valid_ssn": True, "tax_return": {"claims_as_qualifying_child": ["bo"]}})
        h["relationships"].append({"person": "bo", "is": "child", "of": "di"})
        h["living_together"].append({"people": ["di", "bo"], "months": 12})
        for t in h["living_together"]:
            t["nights"] = 365
        r, _ = self.ask(h, False, BOTH)
        self.assertEqual([m["fact"] for m in self.missing(r)], ["di.income.taxable_pension"])
        self.assertIsNone(r["programs"]["definitions"]["qualifying_child_claims"]["bo"]["winner_for_eitc"])

    def test_a_dependent_parent_waits_for_it(self):
        """26 U.S.C. § 152(d)(1)(B)"""
        h = _ann({"wages": 20000})
        h["people"].append({"id": "mom", "age_at_end_of_year": 85, "income": {DISABILITY: 0}, "total_pension": 6000,
                            "support_received": [{"provider": "ann", "amount": 20000}]})
        h["relationships"] = [{"person": "mom", "is": "parent", "of": "ann"}]
        r, _ = self.ask(h, False, BOTH)
        self.assertEqual([m["fact"] for m in self.missing(r)], ["mom.income.taxable_pension"])
        self.assertIsNone(r["programs"]["definitions"]["taxpayers"]["ann"]["dependents"])

    def test_a_total_below_the_taxable_part_is_an_input_error(self):
        r = calculate(_ann({"taxable_pension": 900}, total_pension=800), ["eitc"], 2025)
        self.assertEqual(r["status"], "input_error")
        self.assertIn("total_pension", r["refusals"][0]["reason"])


class CountedTest(ToolTest):
    def test_income_counted_lists_it_and_the_law_is_cited(self):
        for kind, cites in (("taxable_pension", ["26 U.S.C. § 61", "26 U.S.C. § 72"]), ("gambling_winnings", ["26 U.S.C. § 61"])):
            with self.subTest(kind=kind):
                r, unit = self.ask(_ann({"wages": 9000, kind: 1500, **({DISABILITY: 0} if kind != "gambling_winnings" else {})}), True)
                self.assertIn(f"ann: {kind} 1500", r["facts_used"]["income_counted"])
                self.assertLessEqual(set(cites), set(r["citations"]))
                self.assertEqual((unit["agi"], unit["credit"]), (10500, _table(9000)))

    def test_coverage_and_required_facts_name_them(self):
        for kind in ("taxable_pension", DISABILITY, "gambling_winnings"):
            with self.subTest(kind=kind):
                self.assertIn(kind, coverage()["programs"]["eitc"]["income_types"])
                self.assertIn(kind, required_facts("eitc", 2025)["supported_income_types"])
        self.assertIn("total_pension", json.dumps(required_facts("eitc", 2025)["facts"]))

    def test_the_schema_says_what_to_enter(self):
        person = HOUSEHOLD_SCHEMA["properties"]["people"]["items"]["properties"]
        income = person["income"]["properties"]
        self.assertIn("IRA", income["taxable_pension"]["description"])
        self.assertIn("losses", income["gambling_winnings"]["description"])
        self.assertIn("taxable_pension", person["total_pension"]["description"])


class WrongNameTest(unittest.TestCase):
    """A supported type under another name is corrected; everything else is refused."""

    def test_a_pension_or_gambling_name_gets_the_right_one(self):
        for wrong, right in (("pension", "taxable_pension"), ("annuity_income", "taxable_pension"), ("total_pension", "total_pension"),
                             ("disability_pension", DISABILITY), ("disability_retirement_pay", DISABILITY),
                             ("gambling", "gambling_winnings"), ("lottery", "gambling_winnings"), ("gambling_losses", "never reduce AGI")):
            with self.subTest(wrong=wrong):
                r = calculate(_ann({"wages": 9000, wrong: 500}), ["eitc"], 2025)
                self.assertEqual((r["status"], r["programs"]), ("input_error", {}))
                self.assertEqual(r["refusals"][0]["path"], f"household.people[0].income.{wrong}")
                self.assertIn(right, r["refusals"][0]["reason"])

    def test_other_income_is_refused(self):
        for kind in ("social_security_benefits", "social_security_retirement", "railroad_retirement", "capital_gains", "rental_income",
                     "ira_distribution", "alimony", "canceled_debt"):
            with self.subTest(kind=kind):
                r = calculate(_ann({"wages": 9000, kind: 500}), ["eitc"], 2025)
                self.assertEqual((r["status"], r["programs"]), ("refused", {}))
                self.assertIn("not supported", r["refusals"][0]["reason"])


if __name__ == "__main__":
    unittest.main()
