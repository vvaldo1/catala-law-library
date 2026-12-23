"""laws.COVERAGE agrees with each module's own year check, and every answer names its rules version and coverage."""

import unittest

from laws import COVERAGE, RULES_VERSION
from laws.federal.definitions import evaluate_definitions
from laws.federal.eitc import evaluate_eitc
from laws.federal.payroll import self_employment_tax

YEARS = range(2020, 2031)


def household():
    return {"people": [{"id": "you", "age_at_end_of_year": 30, "income": {"wages": 5000}, "tax_return": {}}]}


def refused_for_year(result, module):
    return any(f"outside the years the {module}" in r["reason"] for r in result["refusals"])


class RulesCoverageTest(unittest.TestCase):
    def test_rules_version_is_one_repo_wide_semver(self):
        self.assertRegex(RULES_VERSION, r"^\d+\.\d+\.\d+$")

    def test_definitions_check_matches_coverage(self):
        for year in YEARS:
            with self.subTest(year=year):
                result = evaluate_definitions(household(), year)
                self.assertEqual(not refused_for_year(result, "definitions"), year in COVERAGE["definitions"])

    def test_eitc_check_matches_coverage(self):
        for year in YEARS:
            with self.subTest(year=year):
                result = evaluate_eitc(household(), year)
                self.assertEqual(not refused_for_year(result, "EITC"), year in COVERAGE["eitc"])

    def test_payroll_check_matches_coverage(self):
        person = {"income": {"self_employment": 1000}, "social_security_wages": 0, "nonresident_alien": False}
        for year in YEARS:
            with self.subTest(year=year):
                if year in COVERAGE["payroll"]:
                    self_employment_tax(person, year)
                else:
                    with self.assertRaisesRegex(ValueError, "the payroll rules cover"):
                        self_employment_tax(person, year)

    def test_answers_name_rules_version_and_coverage_of_modules_used(self):
        for name, evaluate, modules in (("definitions", evaluate_definitions, ("definitions", "payroll")),
                                        ("eitc", evaluate_eitc, ("definitions", "eitc", "payroll"))):
            with self.subTest(module=name):
                result = evaluate(household(), 2025)
                self.assertEqual((result["tax_year"], result["rules_version"]), (2025, RULES_VERSION))
                self.assertEqual(result["coverage"], {m: list(COVERAGE[m]) for m in modules})


if __name__ == "__main__":
    unittest.main()
