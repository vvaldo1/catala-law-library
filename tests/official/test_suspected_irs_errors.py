"""The three examples of Pub. 596 p. 15 labeled "suspected IRS example error" fail for that reason only.

An expected failure also hides a crash or a different wrong amount, so this checks that our credit is the one in the IRS's
own EIC Table. If an example starts to pass, unittest reports an unexpected success and the suite fails.
"""

import unittest

from laws.federal.eitc import evaluate_eitc
from tests.official import test_pub596_2025, test_pub596_2026

LABEL = "suspected IRS example error"
# id: (person, credit in the EIC Table row named in the example's label_reason)
TABLE_CREDIT = {
    "p596_p15_tie_ex6_grandparent_high_income": ("gp", 65),
    "p596_2026_p15_tie_ex6_grandparent_high_income": ("gp", 251),
    "p596_2026_p15_tie_ex7_parent_high_income": ("you", 171),
}
MODULES = ((test_pub596_2025, "Pub596Examples2025Test"), (test_pub596_2026, "Pub596Examples2026Test"))


class SuspectedIrsErrorsTest(unittest.TestCase):
    def test_exactly_these_examples_are_expected_failures(self):
        labeled, marked = set(), set()
        for module, name in MODULES:
            labeled |= {ex["id"] for ex in module._DOC["examples"] if ex.get("label") == LABEL}
            case = getattr(module, name)
            marked |= {ex["id"] for ex in module._DOC["examples"]
                       if getattr(getattr(case, f"test_{ex['id']}"), "__unittest_expecting_failure__", False)}
        self.assertEqual(labeled, set(TABLE_CREDIT))
        self.assertEqual(marked, set(TABLE_CREDIT))

    def test_our_credit_is_the_one_in_the_irs_table(self):
        for module, _ in MODULES:
            for ex in module._DOC["examples"]:
                if ex["id"] in TABLE_CREDIT:
                    with self.subTest(example=ex["id"]):
                        person, credit = TABLE_CREDIT[ex["id"]]
                        result = evaluate_eitc(ex["household"], module._DOC["tax_year"])
                        self.assertEqual(result["eitc"][person]["credit"], credit)


if __name__ == "__main__":
    unittest.main()
