"""EITC boundary cases for 2025, $1 / one day on each side of each cutoff.

Every household here is constructed. Expected amounts are rows of the 2025 EIC
Table (tests/official/fixtures/eitc_table_2025.json); eligibility cutoffs are from Pub 596 (2025)
and Rev. Proc. 2024-40 § 2.06.
"""

import json
import unittest
from pathlib import Path

from laws.federal.eitc import evaluate_eitc

DATA_DIR = Path(__file__).resolve().parents[2] / "tests" / "official" / "fixtures"


def _load_eic_table(year):
    doc = json.loads((DATA_DIR / f"eitc_table_{year}.json").read_text(encoding="utf-8"))
    splits = {(f["at_least"], f["column"]): f for f in doc["footnote_splits"]}
    return doc, splits


def _table_credit(year, filing_status, kids, amount):
    doc, splits = _TABLES[year]
    col_kids = min(kids, 3)
    col = f"{filing_status}_{col_kids}"
    idx = doc["columns"].index(col)
    if amount < 1:
        return 0
    for row in doc["rows"]:
        low, high = row[0], row[1]
        if low <= amount < high:
            val = row[2 + idx]
            if val is None:
                f = splits[(low, col)]
                return f["credit_below_split"] if amount < f["split_at"] else f["credit_at_or_above_split"]
            return val
    return 0


_TABLES = {2025: _load_eic_table(2025), 2026: _load_eic_table(2026)}


def _household(filing_status, income, kids=0, **person):
    h = single(income, kids=kids, **person)
    if filing_status == "mfj":
        h["people"][0]["marital"] = {"married_at_year_end": True, "spouse": "sp"}
        h["people"][0]["tax_return"]["joint_with"] = "sp"
        h["people"].append({
            "id": "sp",
            "age_at_end_of_year": 30,
            "marital": {"married_at_year_end": True, "spouse": "you"},
        })
        children = [f"c{i}" for i in range(1, kids + 1)]
        h["relationships"].extend({"person": c, "is": "child", "of": "sp"} for c in children)
        h["living_together"].extend({"people": ["sp", c], "months": 12} for c in children)
        h["living_together"].append({"people": ["you", "sp"], "months": 12})
    return h


def single(income, kids=0, **person):
    children = [f"c{i}" for i in range(1, kids + 1)]
    you = {"id": "you", "income": income, "tax_return": {"claims_as_qualifying_child": children}}
    you.update(person)
    if "birth_date" not in you:
        you["age_at_end_of_year"] = 30
    return {
        "people": [you] + [{"id": c, "age_at_end_of_year": 5} for c in children],
        "relationships": [{"person": c, "is": "child", "of": "you"} for c in children],
        "living_together": [{"people": ["you", c], "months": 12} for c in children],
    }


def credit(household):
    r = evaluate_eitc(household, 2025)
    assert r["refusals"] == [], r["refusals"]
    return r["eitc"]["you"]["credit"]


class InvestmentIncomeLimitTest(unittest.TestCase):
    """26 U.S.C. § 32(i); Rev. Proc. 2024-40 § 2.06(2): more than $11,950 bars the credit."""

    def test_11950_is_allowed(self):
        with self.subTest(taxable_interest=11950):
            # EIC Table row 5,000-5,050, single, 1 child: $1,709
            self.assertEqual(credit(single({"wages": 5000, "taxable_interest": 11950}, kids=1)), 1709)

    def test_limit_applies_to_disqualified_income_only(self):
        with self.subTest(unemployment=11951):
            self.assertEqual(credit(single({"wages": 5000, "unemployment": 11951}, kids=1)), 1709)

    def test_one_dollar_over_bars_the_credit(self):
        with self.subTest(tax_exempt_interest=11951):
            self.assertEqual(credit(single({"wages": 5000, "tax_exempt_interest": 11951}, kids=1)), 0)

    def test_dividends_at_limit_keep_the_credit(self):
        with self.subTest(dividends=11950):
            self.assertEqual(credit(single({"wages": 5000, "dividends": 11950}, kids=1)), 1709)


class NoChildAgeTest(unittest.TestCase):
    """26 U.S.C. § 32(c)(1)(A)(ii)(II); Pub 596 (2025) Rule 11: born after
    December 31, 1960, and before January 2, 2001."""

    def test_born_january_1_2001_meets_age_25(self):
        with self.subTest(birth_date="2001-01-01"):
            # EIC Table row 5,000-5,050, single, no children: $384
            self.assertEqual(credit(single({"wages": 5000}, birth_date="2001-01-01")), 384)

    def test_born_january_2_2001_is_too_young(self):
        with self.subTest(birth_date="2001-01-02"):
            self.assertEqual(credit(single({"wages": 5000}, birth_date="2001-01-02")), 0)

    def test_born_january_1_1961_is_under_65(self):
        with self.subTest(birth_date="1961-01-01"):
            self.assertEqual(credit(single({"wages": 5000}, birth_date="1961-01-01")), 384)

    def test_born_december_31_1960_is_65(self):
        with self.subTest(birth_date="1960-12-31"):
            self.assertEqual(credit(single({"wages": 5000}, birth_date="1960-12-31")), 0)


class AgiLookupThresholdTest(unittest.TestCase):
    """2025 Form 1040 instructions, EIC Worksheet A, line 5: AGI is looked up only
    when it is at least $23,350 (single, 1 or more children)."""

    def test_agi_below_threshold_uses_earned_income_only(self):
        with self.subTest(agi=23349):
            # wages 20,000 -> row 20,000-20,050, single, 1 child: $4,328
            self.assertEqual(credit(single({"wages": 20000, "unemployment": 3349}, kids=1)), 4328)

    def test_agi_at_threshold_takes_smaller_amount(self):
        with self.subTest(agi=23350):
            # AGI 23,350 -> row 23,350-23,400, single, 1 child: $4,324
            self.assertEqual(credit(single({"wages": 20000, "unemployment": 3350}, kids=1)), 4324)


class SeparatedSpouseTest(unittest.TestCase):
    """26 U.S.C. § 32(d); Pub 596 (2025) Rule 3."""

    def household(self, lived_apart):
        h = single({"wages": 10000}, kids=1,
                   marital={"married_at_year_end": True, "spouse": "sp",
                            "lived_apart_from_spouse_last_6_months": lived_apart})
        h["people"].append({"id": "sp", "age_at_end_of_year": 30, "tax_return": {},
                            "marital": {"married_at_year_end": True, "spouse": "you",
                                        "lived_apart_from_spouse_last_6_months": lived_apart}})
        return h

    def test_married_filing_separately_without_the_rule_gets_nothing(self):
        with self.subTest(lived_apart=False):
            self.assertEqual(credit(self.household(False)), 0)

    def test_separated_spouse_with_child_uses_single_column(self):
        with self.subTest(lived_apart=True):
            # EIC Table row 10,000-10,050, single, 1 child: $3,409
            self.assertEqual(credit(self.household(True)), 3409)


def unit(household, who="you"):
    r = evaluate_eitc(household, 2025)
    assert r["refusals"] == [], r["refusals"]
    return r["eitc"][who]


class SelfEmploymentTest(unittest.TestCase):
    """26 U.S.C. § 32(c)(2)(A)(ii), § 1401(a)-(b)(1), § 1402(a)(12), (b), § 164(f).

    Expected values follow 2025 Schedule SE lines 3-13 and 2025 EIC Worksheet B
    (Form 1040 instructions p. 47) by hand, to the cent.
    """

    def test_profit_reduced_by_half_of_self_employment_tax(self):
        with self.subTest(self_employment=10000):
            # SE line 4a 9,235.00; line 10 1,145.14; line 11 267.82; line 13 706.48.
            # Worksheet B 1e: 10,000 - 706.48 = 9,293.52; table row 9,250-9,300, single, 1 child: $3,154
            r = unit(single({"self_employment": 10000}, kids=1))
            self.assertEqual((r["earned_income"], r["agi"], r["credit"]), (9293.52, 9293.52, 3154))

    def test_net_earnings_399_88_owe_no_tax(self):
        with self.subTest(self_employment=433):
            # 433 x 92.35% = 399.88 < $400 (§ 1402(b)(2)): Worksheet B Part 2, whole profit
            self.assertEqual(unit(single({"self_employment": 433}))["earned_income"], 433)

    def test_net_earnings_400_80_owe_tax(self):
        with self.subTest(self_employment=434):
            # 434 x 92.35% = 400.80; tax 49.70 + 11.62 = 61.32; line 13 30.66; 434 - 30.66
            self.assertEqual(unit(single({"self_employment": 434}))["earned_income"], 403.34)

    def test_spouses_figure_separately(self):
        with self.subTest(self_employment=(434, 433)):
            h = single({"self_employment": 434}, marital={"married_at_year_end": True, "spouse": "sp"},
                       tax_return={"claims_as_qualifying_child": [], "joint_with": "sp"})
            h["people"].append({"id": "sp", "age_at_end_of_year": 30, "income": {"self_employment": 433},
                                "marital": {"married_at_year_end": True, "spouse": "you"}})
            h["living_together"] = [{"people": ["you", "sp"], "months": 12}]
            self.assertEqual(unit(h)["earned_income"], 836.34)

    def test_wage_base_limits_the_12_4_percent_part(self):
        with self.subTest(wages=176000, self_employment=10000):
            # line 9: 176,100 - 176,000 = 100; line 10 12.40; line 11 267.82; line 13 140.11
            r = unit(single({"wages": 176000, "self_employment": 10000}))
            self.assertEqual(r["earned_income"], 185859.89)

    def test_social_security_wages_reach_the_wage_base(self):
        with self.subTest(social_security_wages=176100):
            # W-2 box 3 of 176,100 leaves line 9 at 0: tax 267.82, line 13 133.91
            r = unit(single({"wages": 170000, "self_employment": 10000}, social_security_wages=176100))
            self.assertEqual(r["earned_income"], 179866.09)

    def test_social_security_wages_default_is_reported(self):
        with self.subTest(wages=1000, self_employment=1000):
            r = evaluate_eitc(single({"wages": 1000, "self_employment": 1000}), 2025)
            self.assertIn({"person": "you", "defaults": {"social_security_wages": 1000}}, r["assumed"])


class InvalidSsnChildTest(unittest.TestCase):
    """26 U.S.C. § 32(c)(3)(D), (m); former § 32(c)(1)(F) repealed by Pub. L. 117-2 § 9622(a).

    Pub. 596 (2025), Rules 2, 3 and 8: a qualifying child without a valid SSN is
    not counted for a higher credit, but the filer may still claim a self-only
    EIC under the rules without a qualifying child. Expected amounts from
    tests/official/fixtures/eitc_table_2025.json.
    """

    def test_only_child_without_valid_ssn_qualifies_for_self_only_credit(self):
        with self.subTest(wages=10000):
            h = single({"wages": 10000}, kids=1)
            h["people"][1]["valid_ssn"] = False
            r = unit(h)
            self.assertEqual(
                (r["eligible"], r["qualifying_children"], r["may_claim_without_qualifying_child"], r["credit"]),
                (True, [], True, 649),
            )

    def test_only_child_without_valid_ssn_exempt_from_no_child_age_test(self):
        # 26 U.S.C. § 32(c)(1)(A)(i), § 32(c)(3)(D)(i); Pub. 596 (2025) pp. 10 & 17;
        # 2025 Form 1040 instructions p. 41, EIC Step 3 Q1: skips the age 25-64 test.
        with self.subTest(wages=10000, age=24):
            h = single({"wages": 10000}, kids=1)
            h["people"][0]["age_at_end_of_year"] = 24
            h["people"][1]["valid_ssn"] = False
            r = unit(h)
            self.assertEqual(
                (r["eligible"], r["qualifying_children"], r["may_claim_without_qualifying_child"], r["credit"]),
                (True, [], True, 649),
            )

    def test_only_child_without_valid_ssn_over_no_child_income_limit(self):
        with self.subTest(wages=20000):
            h = single({"wages": 20000}, kids=1)
            h["people"][1]["valid_ssn"] = False
            r = unit(h)
            self.assertEqual(
                (r["eligible"], r["qualifying_children"], r["may_claim_without_qualifying_child"], r["credit"]),
                (True, [], False, 0),
            )

    def test_one_child_valid_ssn_one_without_counts_only_valid(self):
        with self.subTest(wages=12730, invalid_ssn="c1"):
            h = single({"wages": 12730}, kids=2)
            h["people"][1]["valid_ssn"] = False
            r = unit(h)
            self.assertEqual(
                (r["eligible"], r["qualifying_children"], r["may_claim_without_qualifying_child"], r["credit"]),
                (True, ["c2"], False, 4328),
            )

    def test_separated_spouse_with_invalid_ssn_child_still_meets_32d2(self):
        with self.subTest(wages=10000, lived_apart=True):
            # Pub 596 (2025), Rule 3 (p. 6): applies whether or not the qualifying child has a valid SSN
            h = single(
                {"wages": 10000},
                kids=1,
                marital={
                    "married_at_year_end": True,
                    "spouse": "sp",
                    "lived_apart_from_spouse_last_6_months": True,
                },
            )
            h["people"][1]["valid_ssn"] = False
            h["people"].append({
                "id": "sp",
                "age_at_end_of_year": 30,
                "income": {},
                "marital": {"married_at_year_end": True, "spouse": "you"},
            })
            r = unit(h)
            self.assertEqual(
                (r["eligible"], r["qualifying_children"], r["may_claim_without_qualifying_child"], r["credit"]),
                (True, [], True, 649),
            )


class Eitc2026BoundariesTest(unittest.TestCase):
    """2026 EITC thresholds: Rev. Proc. 2025-32 § 4.06 and 2026 Schedule SE line 7."""

    def test_investment_income_12200_is_allowed(self):
        with self.subTest(year=2026, taxable_interest=12200):
            # 2026 EIC Table row 5,000-5,050, single, 1 child: $1,709 (AGI $17,200 < phaseout $23,890)
            r = evaluate_eitc(single({"wages": 5000, "taxable_interest": 12200}, kids=1), 2026)
            self.assertEqual(r["refusals"], [])
            self.assertEqual(r["eitc"]["you"]["credit"], 1709)

    def test_investment_income_12201_is_barred(self):
        with self.subTest(year=2026, taxable_interest=12201):
            r = evaluate_eitc(single({"wages": 5000, "taxable_interest": 12201}, kids=1), 2026)
            self.assertEqual(r["refusals"], [])
            self.assertEqual(r["eitc"]["you"]["credit"], 0)

    def test_self_employment_wage_base_184500(self):
        with self.subTest(year=2026, wages=184400, self_employment=10000):
            # 2026 Schedule SE line 7: $184,500; line 9: $100; line 10: $12.40;
            # line 11: $267.82; line 13: $140.11; 184,400 + 10,000 - 140.11 = 194,259.89
            r = evaluate_eitc(single({"wages": 184400, "self_employment": 10000}), 2026)
            self.assertEqual(r["refusals"], [])
            self.assertEqual(r["eitc"]["you"]["earned_income"], 194259.89)


# Rev. Proc. 2024-40 § 2.06 (2025) and Rev. Proc. 2025-32 § 4.06 (2026);
# Schedule SE (Form 1040) line 7 for 2025 and 2026.
_THRESHOLDS = {
    2025: {
        "phase_in_end": {0: 8490, 1: 12730, 2: 17880, 3: 17880, 4: 17880},
        "phase_out_start": {
            "single": {0: 10620, 1: 23350, 2: 23350, 3: 23350, 4: 23350},
            "mfj": {0: 17730, 1: 30470, 2: 30470, 3: 30470, 4: 30470},
        },
        "phase_out_end": {
            "single": {0: 19104, 1: 50434, 2: 57310, 3: 61555, 4: 61555},
            "mfj": {0: 26214, 1: 57554, 2: 64430, 3: 68675, 4: 68675},
        },
        "investment_limit": 11950,
        "se_wage_base": 176100,
        # Pub. 596 (2025) Rule 11: born before 2001-01-02 and after 1960-12-31
        "age_25_ok": "2001-01-01",
        "age_25_no": "2001-01-02",
        "age_65_ok": "1961-01-01",
        "age_65_no": "1960-12-31",
    },
    2026: {
        "phase_in_end": {0: 8680, 1: 13020, 2: 18290, 3: 18290, 4: 18290},
        "phase_out_start": {
            "single": {0: 10860, 1: 23890, 2: 23890, 3: 23890, 4: 23890},
            "mfj": {0: 18140, 1: 31160, 2: 31160, 3: 31160, 4: 31160},
        },
        "phase_out_end": {
            "single": {0: 19540, 1: 51593, 2: 58629, 3: 62974, 4: 62974},
            "mfj": {0: 26820, 1: 58863, 2: 65899, 3: 70244, 4: 70244},
        },
        "investment_limit": 12200,
        "se_wage_base": 184500,
        # Pub. 596 (2026) Rule 11: born before 2002-01-02 and after 1961-12-31
        "age_25_ok": "2002-01-01",
        "age_25_no": "2002-01-02",
        "age_65_ok": "1962-01-01",
        "age_65_no": "1961-12-31",
    },
}


class FullThresholdBoundarySweep2025And2026Test(unittest.TestCase):
    """$1 / 1 day on each side of every 2025 and 2026 EITC threshold."""

    def _credit(self, year, fs, income, kids=0, **person):
        r = evaluate_eitc(_household(fs, income, kids=kids, **person), year)
        self.assertEqual(r["refusals"], [], r["refusals"])
        return r["eitc"]["you"]["credit"]

    def test_phase_in_end_both_sides(self):
        for year, cfg in _THRESHOLDS.items():
            for fs in ("single", "mfj"):
                for kids, threshold in cfg["phase_in_end"].items():
                    for offset in (-1, 0, 1):
                        wages = threshold + offset
                        expected = _table_credit(year, fs, kids, wages)
                        with self.subTest(year=year, fs=fs, kids=kids, wages=wages):
                            self.assertEqual(self._credit(year, fs, {"wages": wages}, kids=kids), expected)

    def test_phase_out_start_both_sides(self):
        for year, cfg in _THRESHOLDS.items():
            for fs in ("single", "mfj"):
                for kids, threshold in cfg["phase_out_start"][fs].items():
                    for offset in (-1, 0, 1):
                        wages = threshold + offset
                        expected = _table_credit(year, fs, kids, wages)
                        with self.subTest(year=year, fs=fs, kids=kids, wages=wages):
                            self.assertEqual(self._credit(year, fs, {"wages": wages}, kids=kids), expected)

    def test_phase_out_end_both_sides(self):
        for year, cfg in _THRESHOLDS.items():
            for fs in ("single", "mfj"):
                for kids, threshold in cfg["phase_out_end"][fs].items():
                    for offset in (-1, 0, 1):
                        wages = threshold + offset
                        expected = _table_credit(year, fs, kids, wages)
                        with self.subTest(year=year, fs=fs, kids=kids, wages=wages):
                            actual = self._credit(year, fs, {"wages": wages}, kids=kids)
                            self.assertEqual(actual, expected)
                            # Printed 2025 EIC Table footnote splits show $0 below
                            # the split for single_0 ($19,100-$19,104) and mfj_1
                            # ($57,550-$57,554); all other splits are > $0.
                            if offset < 0:
                                self.assertEqual(actual > 0, expected > 0)
                            else:
                                self.assertEqual(actual, 0)

    def test_investment_income_limit_both_sides(self):
        for year, cfg in _THRESHOLDS.items():
            limit = cfg["investment_limit"]
            expected_allowed = _table_credit(year, "single", 1, 5000)
            for kind in ("taxable_interest", "tax_exempt_interest", "dividends"):
                for offset, expected in ((-1, expected_allowed), (0, expected_allowed), (1, 0)):
                    with self.subTest(year=year, kind=kind, amount=limit + offset):
                        actual = self._credit(year, "single", {"wages": 5000, kind: limit + offset}, kids=1)
                        self.assertEqual(actual, expected)
            # Non-disqualified income control
            with self.subTest(year=year, kind="unemployment", amount=limit + 1):
                self.assertEqual(
                    self._credit(year, "single", {"wages": 5000, "unemployment": limit + 1}, kids=1),
                    expected_allowed,
                )

    def test_no_child_age_cutoffs_both_years(self):
        for year, cfg in _THRESHOLDS.items():
            expected_ok = _table_credit(year, "single", 0, 5000)
            for key, expected in (
                ("age_25_ok", expected_ok),
                ("age_25_no", 0),
                ("age_65_ok", expected_ok),
                ("age_65_no", 0),
            ):
                bday = cfg[key]
                with self.subTest(year=year, key=key, birth_date=bday):
                    self.assertEqual(
                        self._credit(year, "single", {"wages": 5000}, birth_date=bday),
                        expected,
                    )

    def test_se_wage_base_both_sides(self):
        # SE profit 10,000 -> line 4a = 9,235.00; line 11 = 267.82.
        # At base - 1: line 9 = 1, line 10 = 0.12, line 13 = (0.12 + 267.82)/2 = 133.97
        # At base / base + 1: line 9 = 0, line 10 = 0.00, line 13 = 267.82/2 = 133.91
        for year, cfg in _THRESHOLDS.items():
            base = cfg["se_wage_base"]
            for offset, deduction in ((-1, 133.97), (0, 133.91), (1, 133.91)):
                wages = base + offset
                expected_ei = round(wages + 10000 - deduction, 2)
                with self.subTest(year=year, wages=wages):
                    r = evaluate_eitc(single({"wages": wages, "self_employment": 10000}), year)
                    self.assertEqual(r["refusals"], [], r["refusals"])
                    self.assertEqual(r["eitc"]["you"]["earned_income"], expected_ei)


if __name__ == "__main__":
    unittest.main()
