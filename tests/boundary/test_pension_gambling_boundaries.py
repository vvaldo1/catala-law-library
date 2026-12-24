"""Pension and gambling income, 2025 and 2026: $1 on each side of every limit it touches.

Every household here is constructed. Expected amounts are rows of the IRS EIC Tables, looked up as EIC Worksheet A
does (2025 Form 1040 instructions, p. 46): the amount for earned income, or the amount for AGI if AGI is at least the
phase-out threshold and that amount is smaller.
"""

import unittest

from laws.federal.definitions import evaluate_definitions
from laws.federal.eitc import evaluate_eitc
from laws.household import HouseholdError
from tests.boundary.test_eitc_boundaries import _THRESHOLDS, _household, _table_credit, single

PENSION, GAMBLING = "taxable_pension", "gambling_winnings"
DISABILITY = "disability_pension_before_minimum_retirement_age"
AGI_ONLY = (PENSION, GAMBLING)
NEW = (*AGI_ONLY, DISABILITY)


def _open(result):
    """The missing facts other than support amounts, which every child without them has."""
    return [m["fact"] for m in result["missing_facts"] if not m["fact"].endswith(".support_received")]


def _worksheet_a(year, fs, kids, earned, agi):
    credit = _table_credit(year, fs, kids, earned)
    if agi >= _THRESHOLDS[year]["phase_out_start"][fs][kids]:
        credit = min(credit, _table_credit(year, fs, kids, agi))
    return credit


class EitcTest(unittest.TestCase):
    def unit(self, household, year=2025):
        r = evaluate_eitc(household, year)
        self.assertEqual((r["refusals"], _open(r)), ([], []))
        return r["eitc"]["you"]


class WhatEachTypeCountsAsTest(EitcTest):
    """26 U.S.C. § 32(c)(2), § 32(i)(2), § 61(a), § 62(a); Pub. 596 (2025) p. 9; 2025 Form 1040 instructions pp. 28, 91."""

    def counted(self, r):
        return r["earned_income"], r["agi"], r["disqualified_income"]

    def test_pension_and_gambling_are_agi_only(self):
        for kind in AGI_ONLY:
            with self.subTest(kind=kind):
                self.assertEqual(self.counted(self.unit(single({"wages": 5000, kind: 1000}))), (5000, 6000, 0))

    def test_disability_pay_before_minimum_retirement_age_is_earned_income(self):
        with self.subTest(kind=DISABILITY):
            self.assertEqual(self.counted(self.unit(single({"wages": 5000, DISABILITY: 1000}))), (6000, 6000, 0))

    def test_disability_pay_and_a_pension_in_the_same_year(self):
        """Pub. 596 p. 9: a pension from the day after minimum retirement age."""
        with self.subTest(kind=(DISABILITY, PENSION)):
            self.assertEqual(self.counted(self.unit(single({DISABILITY: 3000, PENSION: 4000}))), (3000, 7000, 0))

    def test_without_earned_income_there_is_no_credit(self):
        """26 U.S.C. § 32(a)(1); Pub. 596 p. 9, Rule 7."""
        for kind in AGI_ONLY:
            with self.subTest(kind=kind):
                self.assertEqual(self.unit(single({kind: 9000}, kids=1))["credit"], 0)
        with self.subTest(kind=DISABILITY):
            self.assertEqual(self.unit(single({DISABILITY: 9000}, kids=1))["credit"], _table_credit(2025, "single", 1, 9000))

    def test_either_spouse_counts_on_a_joint_return(self):
        for kind, earned in ((PENSION, 5000), (GAMBLING, 5000), (DISABILITY, 6000)):
            with self.subTest(kind=kind):
                h = _household("mfj", {"wages": 5000}, kids=1)
                next(p for p in h["people"] if p["id"] == "sp")["income"] = {kind: 1000}
                self.assertEqual(self.counted(self.unit(h)), (earned, 6000, 0))

    def test_a_stated_agi_must_include_them(self):
        for kind in NEW:
            for agi, refused in ((6000, False), (5999, True), (6001, True)):
                with self.subTest(kind=kind, agi=agi):
                    r = evaluate_eitc(single({"wages": 5000, kind: 1000}, agi=agi), 2025)
                    self.assertEqual(bool(r["refusals"]), refused)


class EitcLimitsTest(EitcTest):
    """26 U.S.C. § 32(a)(2), (b), (i); Rev. Proc. 2024-40 § 2.06 and Rev. Proc. 2025-32 § 4.06."""

    def limits(self, *names):
        for year, cfg in _THRESHOLDS.items():
            for name in names:
                for fs in ("single", "mfj"):
                    for kids, limit in cfg[name][fs].items():
                        for amount in (limit - 1, limit, limit + 1):
                            yield year, fs, kids, amount

    def test_agi_on_each_side_of_phase_out_start_and_end(self):
        for year, fs, kids, agi in self.limits("phase_out_start", "phase_out_end"):
            wages = _THRESHOLDS[year]["phase_in_end"][kids]
            for kind in AGI_ONLY:
                with self.subTest(year=year, fs=fs, kids=kids, agi=agi, kind=kind):
                    r = self.unit(_household(fs, {"wages": wages, kind: agi - wages}, kids=kids), year)
                    self.assertEqual(r["credit"], _worksheet_a(year, fs, kids, wages, agi))

    def test_disability_pay_on_each_side_of_every_earned_income_limit(self):
        for year, fs, kids, amount in self.limits("phase_out_start", "phase_out_end"):
            with self.subTest(year=year, fs=fs, kids=kids, amount=amount):
                self.assertEqual(self.unit(_household(fs, {DISABILITY: amount}, kids=kids), year)["credit"],
                                 _table_credit(year, fs, kids, amount))
        for year, cfg in _THRESHOLDS.items():
            for kids, limit in cfg["phase_in_end"].items():
                for amount in (limit - 1, limit, limit + 1):
                    with self.subTest(year=year, kids=kids, amount=amount):
                        self.assertEqual(self.unit(single({DISABILITY: amount}, kids=kids), year)["credit"],
                                         _table_credit(year, "single", kids, amount))

    def test_investment_income_limit_does_not_apply(self):
        for year, cfg in _THRESHOLDS.items():
            for kind in AGI_ONLY:
                for amount in (cfg["investment_limit"] - 1, cfg["investment_limit"], cfg["investment_limit"] + 1):
                    with self.subTest(year=year, kind=kind, amount=amount):
                        r = self.unit(single({"wages": 5000, kind: amount}, kids=1), year)
                        self.assertEqual((r["disqualified_income"], r["credit"]), (0, _table_credit(year, "single", 1, 5000)))


class TieBreakerAgiTest(unittest.TestCase):
    """26 U.S.C. § 152(c)(4)(A)(ii), (B)(ii), (C): the higher AGI, with $1 on each side."""

    def winner(self, a_is, b_is, a_claims, kind, amount, year):
        """a has $20,000 of wages, b $10,000 of wages and the amount of the other income."""
        h = {"people": [
            {"id": "a", "age_at_end_of_year": 50, "income": {"wages": 20000},
             "tax_return": {"claims_as_qualifying_child": ["kid"] if a_claims else []}},
            {"id": "b", "age_at_end_of_year": 50, "income": {"wages": 10000, kind: amount},
             "tax_return": {"claims_as_qualifying_child": ["kid"]}},
            {"id": "kid", "age_at_end_of_year": 8, "support_received": [{"provider": "other", "amount": 5000}]}],
            "relationships": [{"person": "kid", "is": a_is, "of": "a"}, {"person": "kid", "is": b_is, "of": "b"}],
            "living_together": [{"people": [p, "kid"], "months": 12, "nights": 365} for p in ("a", "b")]}
        r = evaluate_definitions(h, year)
        self.assertEqual((r["refusals"], _open(r)), ([], []))
        return r["qualifying_child_claims"]["kid"]["winner_for_eitc"]

    def test_the_other_income_decides(self):
        for year in (2025, 2026):
            for kind in NEW:
                for rule, args, expected in (
                        ("parents with equal nights", ("child", "child", True), ("a", None, "b")),
                        ("no parent", ("niece_or_nephew", "grandchild", True), ("a", None, "b")),
                        ("parent does not claim", ("child", "grandchild", False), (None, None, "b"))):
                    for amount, want in zip((9999, 10000, 10001), expected):
                        with self.subTest(year=year, kind=kind, rule=rule, amount=amount):
                            self.assertEqual(self.winner(*args, kind, amount, year), want)


class QualifyingRelativeLimitTest(unittest.TestCase):
    """26 U.S.C. § 152(d)(1)(B), § 61(a); Pub. 501 (2025) p. 19; Rev. Proc. 2023-34 § 3.24, 2024-40 § 2.24, 2025-32 § 4.23."""

    def test_gross_income_must_be_less_than_the_limit(self):
        for year, limit in {2024: 5050, 2025: 5200, 2026: 5300}.items():
            for kind in NEW:
                for amount, meets in ((limit - 1, True), (limit, False), (limit + 1, False)):
                    with self.subTest(year=year, kind=kind, amount=amount):
                        r = evaluate_definitions({
                            "people": [{"id": "you", "age_at_end_of_year": 45, "tax_return": {}},
                                       {"id": "mom", "age_at_end_of_year": 70, "income": {kind: amount},
                                        "support_received": [{"provider": "you", "amount": 20000}]}],
                            "relationships": [{"person": "mom", "is": "parent", "of": "you"}]}, year)
                        mom = r["taxpayers"]["you"]["persons"]["mom"]
                        self.assertEqual((mom["qualifying_relative"]["meets_gross_income_test"],
                                          mom["dependent"]["can_claim_as_dependent"]), (meets, meets))


class TaxablePartTest(unittest.TestCase):
    """26 U.S.C. § 72(b): the total alone does not give the taxable part."""

    def test_only_the_total_is_a_missing_fact_with_no_result(self):
        for evaluate in (evaluate_eitc, evaluate_definitions):
            with self.subTest(evaluate=evaluate.__name__):
                r = evaluate(single({"wages": 5000}, total_pension=9000), 2025)
                self.assertEqual(([m["fact"] for m in r["missing_facts"]], r["refusals"]), (["you.income.taxable_pension"], []))
                self.assertFalse({"eitc", "taxpayers", "people"} & set(r))

    def test_the_taxable_part_settles_it_and_only_that_part_counts(self):
        with self.subTest(taxable=4000, total=9000):
            r = evaluate_eitc(single({"wages": 5000, PENSION: 4000}, total_pension=9000), 2025)
            self.assertEqual((r["missing_facts"], r["eitc"]["you"]["agi"]), ([], 9000))

    def test_the_taxable_part_is_at_most_the_total(self):
        for income in ({PENSION: 9000}, {PENSION: 4000, DISABILITY: 5000}):
            with self.subTest(income=income, total=9000):
                self.assertEqual(evaluate_eitc(single(income, total_pension=9000), 2025)["eitc"]["you"]["agi"], 9000)
            with self.subTest(income=income, total=8999), self.assertRaisesRegex(HouseholdError, "total_pension"):
                evaluate_eitc(single(income, total_pension=8999), 2025)

    def test_a_kind_not_given_is_reported(self):
        for given, reported in (({PENSION: 1000}, True), ({PENSION: 1000, DISABILITY: 0}, False), ({"wages": 1000}, False)):
            with self.subTest(given=given):
                r = evaluate_eitc(single(given), 2025)
                self.assertEqual({"person": "you", "defaults": {DISABILITY: 0}} in r["assumed"], reported)


class OtherIncomeIsStillRefusedTest(unittest.TestCase):
    def test_refused_by_name(self):
        for kind in ("social_security_benefits", "capital_gains", "rental_income", "ira_distribution", "alimony", "pension",
                     "gambling_losses", "total_pension"):
            with self.subTest(kind=kind):
                r = evaluate_eitc(single({"wages": 5000, kind: 100}), 2025)
                self.assertNotIn("eitc", r)
                self.assertIn(repr(kind), r["refusals"][0]["reason"])


if __name__ == "__main__":
    unittest.main()
