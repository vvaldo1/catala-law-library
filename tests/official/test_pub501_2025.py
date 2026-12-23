"""2025 IRS Publication 501 worked examples, run through the household entry point.

Each example in pub501_2025_examples.json is a household plus the conclusions
Pub 501 states, keyed by dotted paths into the entry point's result. Conclusions
that need the EITC run through laws.federal.eitc.evaluate_eitc.
"""

import json
import unittest
from pathlib import Path

from tests.official.household_paths import household_fact

DATA_PATH = Path(__file__).with_name("pub501_2025_examples.json")
_MISSING = "<missing>"


def _resolve(result, path):
    node = result
    for key in path.split("."):
        if not isinstance(node, dict) or key not in node:
            return _MISSING
        node = node[key]
    return node


def _check(test, evaluate, example, tax_year, expected):
    result = evaluate(example["household"], tax_year)
    actual = {path: _resolve(result, path) for path in expected}
    test.assertEqual(
        actual, expected,
        f"{example['id']} (p.{example['page']}, {tax_year}): refusals={result.get('refusals')}",
    )


def _definitions():
    from laws.federal.definitions import evaluate_definitions  # noqa: PLC0415
    return evaluate_definitions


def _eitc():
    from laws.federal.eitc import evaluate_eitc  # noqa: PLC0415
    return evaluate_eitc


class Pub501Examples2025Test(unittest.TestCase):
    """One test per example and tax year; EITC-dependent conclusions are separate tests."""

    def test_constructed_lists_name_household_facts(self):
        for ex in _DOC["examples"]:
            for path in ex["constructed"]:
                with self.subTest(example=ex["id"], path=path):
                    household_fact(ex["household"], path)


def _make(example, tax_year, expected, loader):
    def test_fn(self):
        _check(self, loader(), example, tax_year, expected)
    return test_fn


_DOC = json.loads(DATA_PATH.read_text(encoding="utf-8"))
for _ex in _DOC["examples"]:
    _name = f"test_{_ex['id']}"
    setattr(Pub501Examples2025Test, _name, _make(_ex, _DOC["tax_year"], _ex["expected"], _definitions))
    for _year, _exp in _ex.get("expected_other_years", {}).items():
        setattr(Pub501Examples2025Test, f"{_name}_{_year}", _make(_ex, int(_year), _exp, _definitions))
    if "expected_needs_eitc" in _ex:
        setattr(Pub501Examples2025Test, f"{_name}_needs_eitc",
                _make(_ex, _DOC["tax_year"], _ex["expected_needs_eitc"], _eitc))


if __name__ == "__main__":
    unittest.main()
