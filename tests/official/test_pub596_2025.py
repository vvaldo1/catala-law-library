"""2025 IRS Publication 596 worked examples, run through the household entry point.

Each example in pub596_2025_examples.json is a household plus the conclusions
Pub 596 states, keyed by dotted paths into evaluate_eitc's result. Conclusions
for years the EITC does not cover yet are expected to fail until it does.
"""

import json
import unittest
from pathlib import Path

from tests.official.household_paths import household_fact

DATA_PATH = Path(__file__).with_name("pub596_2025_examples.json")
_MISSING = "<missing>"


def _resolve(result, path):
    node = result
    for key in path.split("."):
        if not isinstance(node, dict) or key not in node:
            return _MISSING
        node = node[key]
    return node


def _run(test, example, household, tax_year, expected):
    from laws.federal.eitc import evaluate_eitc  # noqa: PLC0415
    result = evaluate_eitc(household, tax_year)
    actual = {path: _resolve(result, path) for path in expected}
    test.assertEqual(actual, expected,
                     f"{example['id']} (p.{example['page']}, {tax_year}): refusals={result.get('refusals')}"
                     + (f"; {example['label']}: {example['label_reason']}" if "label" in example else ""))
    return result


class Pub596Examples2025Test(unittest.TestCase):
    """One test per example; alternatives and other years are separate tests."""

    def test_constructed_lists_name_household_facts(self):
        for ex in _DOC["examples"]:
            for variant in [ex] + ([ex["alternative"]] if "alternative" in ex else []):
                for path in variant["constructed"]:
                    with self.subTest(example=ex["id"], path=path):
                        household_fact(variant["household"], path)


def _make(example, variant, tax_year, expected):
    def test_fn(self):
        result = _run(self, example, variant["household"], tax_year, expected)
        for fact in variant.get("expected_missing_facts", []):
            self.assertIn(fact, [m["fact"] for m in result["missing_facts"]])
        mentions = variant.get("expected_refusal_mentions", [])
        if mentions:
            reasons = " ".join(r["reason"] for r in result["refusals"])
            for word in mentions:
                self.assertIn(word, reasons)
            self.assertNotIn("eitc", result)
    return test_fn


_DOC = json.loads(DATA_PATH.read_text(encoding="utf-8"))
for _ex in _DOC["examples"]:
    _name = f"test_{_ex['id']}"
    _test = _make(_ex, _ex, _DOC["tax_year"], _ex["expected"])
    # an unexpected success fails the suite, so we notice if one ever starts to pass
    setattr(Pub596Examples2025Test, _name,
            unittest.expectedFailure(_test) if _ex.get("label") == "suspected IRS example error" else _test)
    if "alternative" in _ex:
        setattr(Pub596Examples2025Test, f"{_name}_alternative",
                _make(_ex, _ex["alternative"], _DOC["tax_year"], _ex["alternative"]["expected"]))
    for _year, _exp in _ex.get("expected_other_years", {}).items():
        _test = _make(_ex, {"household": _ex["household"]}, int(_year), _exp)
        setattr(Pub596Examples2025Test, f"{_name}_{_year}",
                unittest.expectedFailure(_test) if int(_year) > 2026 else _test)


if __name__ == "__main__":
    unittest.main()
