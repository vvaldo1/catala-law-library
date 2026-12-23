"""Unit tests for eval/analyze_tool_use.py on constructed result rows; no model calls."""

import json
import tempfile
import unittest
from pathlib import Path

from eval import analyze_tool_use as atu

HOUSEHOLD = {"people": [{"id": "h1", "age_at_end_of_year": 41, "income": {"wages": 1111}}]}
CLEAN = {"id": "c", "category": "clean", "tax_year": 2025, "prompt": "I am 41.", "household": HOUSEHOLD,
         "expected": {"eitc": {"h1": {"credit": 700}}}}
INCOMPLETE = {**CLEAN, "id": "i", "category": "incomplete", "expected": {"determined": False, "missing_facts": [
    {"fact_contains": "h1.valid_ssn", "unit": "h1", "branch_credits": [700, 90]}]}}
TIE = {**CLEAN, "id": "t", "category": "qualifying_child_tiebreaker", "expected": {"definitions": {}}}
PEOPLE = {"me": {"age": 41, "wages": 1111}}


def _call(result, tool="calculate"):
    return {"tool": tool, "arguments": {}, "result": result}


def _catala(*credits):
    return _call({"status": "calculated", "refusals": [], "programs": {"eitc": {"units": {"me": {"credit": credits[0]}}}},
                  "missing_facts": [{"branches": [{"result": {"eitc": {"units": {"me": {"credit": c}}}}} for c in credits[1:]]}]})


def _row(sid="c", arm="catala_mcp", calls=(), credit=None, branches=None, **extra):
    response = {"people": PEOPLE, "eitc": {"me": {"credit": credit}}}
    if branches:
        response["missing_facts"] = [{"fact": "ssn", "branch_credits": {"me": branches}}]
    return {"arm": arm, "scenario_id": sid, "tool_calls": list(calls), "response": response, "error": None, **extra}


def _report(*rows):
    return atu.analyze(rows, {s["id"]: s for s in (CLEAN, INCOMPLETE, TIE)})


class CallOutcomeTest(unittest.TestCase):
    def test_new_and_old_rows_and_policyengine(self):
        for want, result in (
            ("result", {"status": "calculated", "programs": {"eitc": {}}}),
            ("rejected", {"status": "input_error", "programs": {}, "refusals": [{"reason": "x"}]}),
            ("refused", {"status": "refused", "programs": {}, "refusals": [{"reason": "x"}]}),
            ("result", {"programs": {"eitc": {}}, "refusals": []}),
            ("rejected", {"programs": {}, "refusals": [{"reason": "h1.income: expected an object"}]}),
            ("refused", {"programs": {}, "refusals": [{"reason": "income type 'royalties' is not supported; Release 1 covers wages"}]}),
            ("refused", {"programs": {}, "refusals": [{"reason": "unsupported program(s) ['ctc']; supported"}]}),
            ("refused", {"programs": {}, "refusals": [{"reason": "tax year 2019 is outside the years eitc covers"}]}),
            ("result", {"results": {"eitc": [573.75]}}),
            ("rejected", {"error": "ValueError: Variable x does not exist."}),
            ("rejected", None),
        ):
            with self.subTest(result=result):
                self.assertEqual(atu.call_outcome(_call(result)), want)
        self.assertIsNone(atu.call_outcome(_call({"programs": {}}, tool="coverage")))


class AnalyzeTest(unittest.TestCase):
    def test_counts_rejected_calls_and_scenarios_without_a_result(self):
        bad = _call({"status": "input_error", "programs": {}, "refusals": []})
        refused = _call({"status": "refused", "programs": {}, "refusals": []})
        r = _report(_row(calls=[bad, bad, _catala(700)], credit=700), _row("t", calls=[bad]), _row("i", calls=[refused]))["catala_mcp"]
        self.assertEqual((r["calls"], r["rejected"], r["refused"]), (5, 3, 1))
        self.assertEqual(r["never_result"], ["t", "i"])
        self.assertEqual(r["never_result_refused"], ["i"])

    def test_amounts_differing_from_the_tool_split_by_official_amount(self):
        pe = _call({"results": {"eitc": [698.4]}})
        r = _report(_row(arm="policyengine_mcp", calls=[pe], credit=700))["policyengine_mcp"]
        self.assertEqual((r["differ_correct"], r["differ_incorrect"]), (["c: 700 (tool: 698.4)"], []))
        r = _report(_row(calls=[_catala(700)], credit=650))["catala_mcp"]
        self.assertEqual((r["differ_correct"], r["differ_incorrect"]), ([], ["c: 650 (tool: 700)"]))
        r = _report(_row(calls=[_catala(700)], credit=700))["catala_mcp"]
        self.assertEqual((r["amounts"], r["differ_correct"], r["differ_incorrect"]), (1, [], []))

    def test_whole_dollar_rounding_of_the_tool_amount_is_not_a_difference(self):
        r = _report(_row(arm="policyengine_mcp", calls=[_call({"results": {"eitc": [698.75]}})], credit=699))
        self.assertEqual(r["policyengine_mcp"]["differ_incorrect"], [])

    def test_branch_amounts_and_amounts_with_no_tool_result(self):
        r = _report(_row("i", calls=[_catala(None, 700, 90)], branches=[700, 80]))["catala_mcp"]
        self.assertEqual((r["amounts"], r["differ_incorrect"]), (2, ["i: 80 (tool: 90, 700)"]))
        r = _report(_row(credit=700), _row("i", branches=[1, 90]))["catala_mcp"]
        self.assertEqual((r["no_tool_correct"], r["no_tool_incorrect"]), (["c: 700", "i: 90"], ["i: 1"]))

    def test_amounts_the_sources_do_not_settle_are_listed_apart(self):
        r = _report(_row("t", calls=[_catala(5)], credit=6))["catala_mcp"]
        self.assertEqual((r["differ_correct"], r["differ_incorrect"], r["ungraded"]), ([], [], ["t: 6 (tool: 5)"]))

    def test_not_run_rows_are_left_out_and_a_resumed_row_replaces_its_error(self):
        failed = _row(calls=[_catala(1)], error="x", error_kind="not run", response=None)
        crash = _row("t", error="x", error_kind="crash", response=None)
        r = _report(failed, crash)["catala_mcp"]
        self.assertEqual((r["rows"], r["not_run"], r["no_answer"], r["calls"], r["never_result"]), (1, 1, 1, 0, []))
        r = _report(failed, _row(calls=[_catala(700)], credit=700))["catala_mcp"]
        self.assertEqual((r["rows"], r["not_run"]), (1, 0))

    def test_main_prints_a_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "run.jsonl"
            path.write_text(json.dumps(_row("clean_2025_01_single_0c_wages", calls=[_catala(700)], credit=1)) + "\n", encoding="utf-8")
            out = atu.format_report(path)
        self.assertIn("| calls rejected for bad input | 0 |", out)
        self.assertIn("clean_2025_01_single_0c_wages: 1 (tool: 700)", out)


if __name__ == "__main__":
    unittest.main()
