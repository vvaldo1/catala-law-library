"""eval/heldout_sensitivity.py: re-grades stored answers and prints totals, leads and intervals, nothing about a question or an answer."""

import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from eval import heldout_sensitivity as sens
from eval import run_eval

SECRET = "zzsecret"


def _scenario(n, category="clean"):
    return {"id": f"{SECRET}-{n}", "category": category, "tax_year": 2025, "prompt": f"{SECRET} question",
            "expected": {"eitc": {f"{SECRET}_adult": {"eligible": True, "credit": 54321}}}}


def _row(arm, n, credit):
    return {"arm": arm, "scenario_id": f"{SECRET}-{n}", "error": None,
            "response": {"eitc": {f"{SECRET}_adult": {"eligible": True, "credit": credit}}, "note": SECRET}}


class HeldoutSensitivityTest(unittest.TestCase):
    def _run(self, rows, *args, scenarios=None):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "heldout").mkdir()
            questions, run = Path(tmp) / "heldout" / "a.json", Path(tmp) / "run.jsonl"
            questions.write_text(json.dumps({"scenarios": scenarios or [_scenario(n) for n in range(4)]}))
            run.write_text("\n".join(map(json.dumps, rows)))
            before, out = (questions.read_bytes(), run.read_bytes()), io.StringIO()
            with mock.patch.object(run_eval, "SCENARIOS_DIR", Path(tmp)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                try:
                    code = sens.main([str(run), *(args or ("--split", "heldout", "--confirm-heldout"))])
                except SystemExit as exc:
                    code = exc.code
            self.assertEqual((questions.read_bytes(), run.read_bytes()), before)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["heldout", "run.jsonl"])
        return code, out.getvalue()

    ROWS = [*(_row("catala_mcp", n, 54321) for n in range(4)), *(_row("alone", n, 54321 if n < 1 else 7) for n in range(4)),
            *(_row("policyengine_mcp", n, 54320) for n in range(4))]

    def test_totals_leads_and_intervals(self):
        code, out = self._run(self.ROWS)
        self.assertEqual(code, 0, out)
        for line in ("| `alone` | 1 | 1 | 4 |", "| `catala_mcp` | 4 | 4 | 4 |", "| `policyengine_mcp` | 0 | 4 | 4 |"):
            self.assertIn(line, out)
        self.assertRegex(out, r"\| `alone` \| exact \| 100\.0% \| 25\.0% \| \+75\.0 \| \+25\.0 to \+100\.0 \|")
        self.assertRegex(out, r"\| `policyengine_mcp` \| within \$10 \| 100\.0% \| 100\.0% \| \+0\.0 \| \+0\.0 to \+0\.0 \|")
        self.assertIn("information only", out)

    def test_nothing_else_is_printed_and_there_is_no_verdict(self):
        _, out = self._run(self.ROWS)
        self.assertNotIn(SECRET, out)
        self.assertNotIn("54321", out)
        self.assertIsNone(re.search("passed|not passed|gate", out, re.I))

    def test_a_missing_row_stops_it(self):
        code, out = self._run(self.ROWS[:-1])
        self.assertNotEqual(code, 0)
        self.assertIn("11 of 12", out)
        self.assertNotIn(SECRET, out)

    def test_heldout_needs_the_confirmation(self):
        code, _ = self._run(self.ROWS, "--split", "heldout")
        self.assertNotEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
