"""eval/heldout_self_check.py: a perfect answer to every scenario passes, and nothing but counts, ids and field names is printed."""

import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from eval import heldout_self_check as check
from eval import run_eval

SECRET = "zzsecret"
GOOD = {
    "id": "fake-1", "category": "clean", "tax_year": 2025, "prompt": f"{SECRET} question",
    "household": {"people": [{"id": f"{SECRET}_adult", "age_at_end_of_year": 30, "income": {"wages": 12345}}]},
    "expected": {"eitc": {f"{SECRET}_adult": {"eligible": True, "credit": 54321}}},
}


class HeldoutSelfCheckTest(unittest.TestCase):
    def _run(self, files, *args):
        """The exit code and everything printed when the held-out folder holds `files`."""
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "heldout").mkdir()
            for name, content in files.items():
                (Path(tmp) / "heldout" / name).write_text(content if isinstance(content, str) else json.dumps({"scenarios": content}))
            out = io.StringIO()
            with mock.patch.object(run_eval, "SCENARIOS_DIR", Path(tmp)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                try:
                    code = check.main(["--split", "heldout", "--confirm-heldout", *args])
                except SystemExit as exc:
                    code = exc.code
        return code, out.getvalue()

    def test_a_perfect_answer_to_every_scorable_dev_scenario_passes(self):
        scenarios = run_eval._select_scenarios(None, "dev", skip_unscorable=True)
        self.assertEqual(check.failing(scenarios), {})

    def test_good_scenarios_feed_the_gate(self):
        code, out = self._run({"a.json": [GOOD], "b.json": [{**GOOD, "id": "fake-2"}]})
        self.assertEqual(code, 0, out)
        self.assertIn("files that load: 2 of 2", out)
        self.assertIn("perfect answers that pass: 2 of 2", out)
        self.assertIn("one run feeds the gate: yes", out)
        self.assertNotIn(SECRET, out)

    def test_a_scenario_no_answer_can_pass_is_named_with_its_field_only(self):
        stranger = copy.deepcopy(GOOD)
        stranger["id"], stranger["expected"] = "fake-3", {"eitc": {"nobody": {"credit": 54321}}}
        unknown_refusal = {**copy.deepcopy(GOOD), "id": "fake-4", "category": "refusal", "expected": {}}
        code, out = self._run({"a.json": [GOOD, stranger, unknown_refusal]})
        self.assertEqual(code, 1)
        self.assertIn("perfect answers that pass: 1 of 3", out)
        self.assertIn("fake-3: eitc", out)
        self.assertIn("fake-4: refusals", out)
        for private in (SECRET, "nobody", "54321", "12345"):
            self.assertNotIn(private, out)

    def test_a_scenario_that_grades_nothing_is_named(self):
        """Every answer would pass it, so its pass says nothing."""
        code, out = self._run({"a.json": [{**copy.deepcopy(GOOD), "expected": {"eitc": {f"{SECRET}_adult": {"earned_income": 12345}}}}]})
        self.assertEqual(code, 1)
        self.assertIn("fake-1: ", out)
        self.assertNotIn(SECRET, out)

    def test_broken_input_shows_no_content(self):
        for content in (f'{{"{SECRET}": ', json.dumps({SECRET: []}), [{"id": "fake-5", SECRET: 1}], [{**GOOD, "household": {"people": SECRET}}]):
            with self.subTest(content=str(content)[:20]):
                code, out = self._run({"a.json": content})
                self.assertEqual(code, 1)
                self.assertNotIn(SECRET, out)

    def test_heldout_needs_the_confirmation(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            check.main(["--split", "heldout"])


if __name__ == "__main__":
    unittest.main()
