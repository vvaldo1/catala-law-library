"""Official 2026 IRS EIC Table tests (every cell), through the household entry point.

Source: tests/official/fixtures/eitc_table_2026.json, extracted from 2026 Pub 596 (pp. 28-39).
Single final IRS source (no second final 2026 IRS PDF published yet).
Statute: 26 U.S.C. § 32(f).

One test per cell: 11,232 standard cells (1,405 rows x 8 columns minus the 8
asterisk cells) and both halves of each of the 8 asterisk cells: 11,248 tests.

Each household is constructed (the table states only income, filing status and
number of children): the taxpayer (and spouse) are 30, all income is wages of
"you" at the lowest amount of the row, and each child is the taxpayer's 5-year-old
child who lived with the taxpayer all year in the United States with a valid SSN.
With wages only, earned income equals AGI, so the table amount is the credit.
"""

import json
import unittest
from pathlib import Path

TABLE_PATH = Path(__file__).resolve().parent / "fixtures" / "eitc_table_2026.json"


def household(filing_status, kids, wages):
    children = [f"c{i}" for i in range(1, kids + 1)]
    you = {"id": "you", "age_at_end_of_year": 30, "income": {"wages": wages},
           "tax_return": {"claims_as_qualifying_child": children}}
    people = [you]
    parents = ["you"]
    if filing_status == "mfj":
        you["marital"] = {"married_at_year_end": True, "spouse": "sp"}
        you["tax_return"]["joint_with"] = "sp"
        people.append({"id": "sp", "age_at_end_of_year": 30,
                       "marital": {"married_at_year_end": True, "spouse": "you"}})
        parents.append("sp")
    people += [{"id": c, "age_at_end_of_year": 5} for c in children]
    return {
        "people": people,
        "relationships": [{"person": c, "is": "child", "of": p} for c in children for p in parents],
        "living_together": [{"people": [p, c], "months": 12} for c in children for p in parents]
                           + ([{"people": ["you", "sp"], "months": 12}] if filing_status == "mfj" else []),
    }


def _build_cases():
    doc = json.loads(TABLE_PATH.read_text(encoding="utf-8"))
    splits = {(f["at_least"], f["column"]): f for f in doc["footnote_splits"]}
    cases = []
    for row in doc["rows"]:
        low, high = row[0], row[1]
        for idx, col in enumerate(doc["columns"]):
            filing_status, kids = col.split("_")
            value = row[2 + idx]
            if value is None:
                f = splits[(low, col)]
                cases.append((f"test_2026_{col}_{low}_to_{f['split_at']}_star_low",
                              filing_status, int(kids), low, f["credit_below_split"]))
                cases.append((f"test_2026_{col}_{f['split_at']}_to_{high}_star_high",
                              filing_status, int(kids), f["split_at"], f["credit_at_or_above_split"]))
            else:
                cases.append((f"test_2026_{col}_{low}_to_{high}", filing_status, int(kids), low, value))
    return cases


class EicTable2026Test(unittest.TestCase):
    """One test per exact cell of the 2026 IRS EIC Table."""


def _make_test(filing_status, kids, wages, expected):
    def test_fn(self):
        from laws.federal.eitc import evaluate_eitc  # noqa: PLC0415
        result = evaluate_eitc(household(filing_status, kids, wages), 2026)
        self.assertEqual(result["refusals"], [])
        self.assertEqual(
            result["eitc"]["you"]["credit"], expected,
            f"2026 EIC Table {filing_status} {kids} QC at ${wages}: expected ${expected}",
        )
    return test_fn


for _name, _fs, _kids, _wages, _expected in _build_cases():
    setattr(EicTable2026Test, _name, _make_test(_fs, _kids, _wages, _expected))


if __name__ == "__main__":
    unittest.main()
