"""Boundary cases for the federal definitions, $1 / 1 night / 1 day on each side.

Every household here is constructed: no IRS example states these facts.
"""

import unittest

from laws.federal.definitions import evaluate_definitions


def two_parents(nights_a, nights_b, agi_a=20000, agi_b=30000):
    living = [{"people": ["a", "kid"], "months": 9}, {"people": ["b", "kid"], "months": 9}]
    if nights_a is not None:
        living[0]["nights"] = nights_a
    if nights_b is not None:
        living[1]["nights"] = nights_b
    return {
        "people": [
            {"id": "a", "age_at_end_of_year": 35, "agi": agi_a,
             "tax_return": {"claims_as_qualifying_child": ["kid"]}},
            {"id": "b", "age_at_end_of_year": 35, "agi": agi_b,
             "tax_return": {"claims_as_qualifying_child": ["kid"]}},
            {"id": "kid", "age_at_end_of_year": 8,
             "support_received": [{"provider": "a", "amount": 5000}, {"provider": "b", "amount": 5000}]},
        ],
        "relationships": [{"person": "kid", "is": "child", "of": "a"}, {"person": "kid", "is": "child", "of": "b"}],
        "living_together": living,
    }


def child_born(birth_date, student=False):
    return {
        "people": [
            {"id": "you", "age_at_end_of_year": 45, "tax_return": {}},
            {"id": "kid", "birth_date": birth_date, "full_time_student": student,
             "support_received": [{"provider": "you", "amount": 8000}]},
        ],
        "relationships": [{"person": "kid", "is": "child", "of": "you"}],
        "living_together": [{"people": ["you", "kid"], "months": 12}],
    }


class TieBreakerNightsTest(unittest.TestCase):
    """26 U.S.C. § 152(c)(4)(B): parents claiming the same child, equal months."""

    def winner(self, household):
        return evaluate_definitions(household, 2025)["qualifying_child_claims"]["kid"]["winner"]

    def test_one_more_night_wins_despite_lower_agi(self):
        for nights, expected in (((273, 272), "a"), ((272, 273), "b")):
            with self.subTest(nights=nights):
                self.assertEqual(self.winner(two_parents(*nights)), expected)

    def test_equal_nights_go_to_higher_agi(self):
        with self.subTest(nights=(273, 273)):
            self.assertEqual(self.winner(two_parents(273, 273)), "b")

    def test_agi_from_self_employment_is_after_the_164f_deduction(self):
        # b: 10,000 of profit less 706.48 (2025 Schedule SE line 13) = AGI 9,293.52
        for a_wages, expected in ((9294, "a"), (9293, "b")):
            h = two_parents(273, 273)
            for p, income in zip(h["people"], ({"wages": a_wages}, {"self_employment": 10000})):
                del p["agi"]
                p["income"] = income
            with self.subTest(a_wages=a_wages):
                self.assertEqual(self.winner(h), expected)

    def test_missing_nights_is_a_missing_fact(self):
        with self.subTest(nights=(273, None)):
            result = evaluate_definitions(two_parents(273, None), 2025)
            self.assertIsNone(result["qualifying_child_claims"]["kid"]["winner"])
            self.assertIn("b.living_together.kid.nights", [m["fact"] for m in result["missing_facts"]])


class AgeDayBeforeBirthdayTest(unittest.TestCase):
    """A person reaches an age on the day before the birthday (2025 Pub 501 p. 3)."""

    def age_test(self, household):
        r = evaluate_definitions(household, 2025)
        return r["people"]["kid"]["age_at_end_of_year"], \
            r["taxpayers"]["you"]["persons"]["kid"]["qualifying_child"]["meets_age_test"]

    def test_born_january_1_2007_is_19(self):
        with self.subTest(birth_date="2007-01-01"):
            self.assertEqual(self.age_test(child_born("2007-01-01")), (19, False))

    def test_born_january_2_2007_is_18(self):
        with self.subTest(birth_date="2007-01-02"):
            self.assertEqual(self.age_test(child_born("2007-01-02")), (18, True))

    def test_student_born_january_1_2002_is_24(self):
        with self.subTest(birth_date="2002-01-01", student=True):
            self.assertEqual(self.age_test(child_born("2002-01-01", student=True)), (24, False))

    def test_student_born_january_2_2002_is_23(self):
        with self.subTest(birth_date="2002-01-02", student=True):
            self.assertEqual(self.age_test(child_born("2002-01-02", student=True)), (23, True))


def parent_with_income(interest):
    return {
        "people": [
            {"id": "you", "age_at_end_of_year": 45, "tax_return": {}},
            {"id": "mom", "age_at_end_of_year": 70, "income": {"taxable_interest": interest},
             "support_received": [{"provider": "you", "amount": 20000}]},
        ],
        "relationships": [{"person": "mom", "is": "parent", "of": "you"}],
    }


class QualifyingRelativeGrossIncomeTest(unittest.TestCase):
    """26 U.S.C. § 152(d)(1)(B): gross income less than the exemption amount."""

    LIMITS = {2024: 5050, 2025: 5200, 2026: 5300}

    def meets(self, interest, year):
        r = evaluate_definitions(parent_with_income(interest), year)
        return r["taxpayers"]["you"]["persons"]["mom"]["qualifying_relative"]["meets_gross_income_test"]

    def test_one_dollar_under_the_limit_passes(self):
        for year, limit in self.LIMITS.items():
            with self.subTest(year=year):
                self.assertTrue(self.meets(limit - 1, year))

    def test_the_limit_itself_fails(self):
        for year, limit in self.LIMITS.items():
            with self.subTest(year=year):
                self.assertFalse(self.meets(limit, year))


if __name__ == "__main__":
    unittest.main()
