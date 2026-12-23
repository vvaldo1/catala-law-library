"""eval/pe_mcp_server.py: input checking and conversion, with PolicyEngine mocked."""

import copy
import json
import re
import unittest
from types import SimpleNamespace
from unittest import mock

from eval import pe_mcp_server as pe
from eval.run_eval import _sanitize_gemini_schema

VARIABLES = {n: SimpleNamespace(entity=SimpleNamespace(key=e)) for n, e in {
    "eitc": "tax_unit", "earned_income": "person", "pension_income": "person", "rent": "person", "state_name": "household",
}.items()}


def _situation():
    return {
        "people": [{"id": "ana", "age": 44, "employment_income": 9100}, {"id": "bo", "age": 6}],
        "tax_units": [{"members": ["ana", "bo"]}],
        "households": [{"members": ["ana", "bo"], "state_name": "OH"}],
    }


class PeServerTest(unittest.TestCase):
    def _run(self, situation, year=2025, variables=None, error=None):
        """(output, situation PolicyEngine received or None)"""
        module = mock.MagicMock()
        module.Simulation.return_value.calculate.side_effect = lambda var, year: [f"{var}@{year}"]
        if error:
            module.Simulation.side_effect = error
        module.Simulation.default_tax_benefit_system_instance.variables = VARIABLES
        with mock.patch.dict("sys.modules", {"policyengine_us": module}), \
                mock.patch("eval.pe_mcp_server.importlib.metadata.version", return_value="9.9"):
            out = pe.calculate(situation, year, variables)
        return out, module.Simulation.call_args.kwargs["situation"] if module.Simulation.called else None

    def _errors(self, *args, **kwargs):
        out, sent = self._run(*args, **kwargs)
        self.assertEqual((out["status"], sent, "results" in out), ("input_error", None, False))
        last = out["refusals"][-1]["reason"]
        self.assertIn("No credit was calculated, and none should be stated from memory", last)
        self.assertIn("call calculate again", last)
        for e in out["refusals"][:-1]:
            self.assertTrue(e["path"] and e["reason"] and "example" in e, e)
        return {e["path"]: e for e in out["refusals"][:-1]}

    def test_typed_form_becomes_a_standard_situation(self):
        given = _situation()
        before = copy.deepcopy(given)
        out, sent = self._run(given)
        self.assertEqual(out["status"], "calculated")
        self.assertEqual(out["results"]["eitc"], ["eitc@2025"])
        self.assertEqual(sent, {
            "people": {"ana": {"age": {2025: 44}, "employment_income": {2025: 9100}}, "bo": {"age": {2025: 6}}},
            "tax_units": {"tax_units_1": {"members": ["ana", "bo"]}},
            "households": {"households_1": {"members": ["ana", "bo"], "state_name": {2025: "OH"}}},
        })
        self.assertEqual(given, before)

    def test_standard_situation_dict_is_passed_on_unchanged(self):
        native = {"people": {"ana": {"age": {"2025": 44}, "pension_income": {"2025": 5}}},
                  "tax_units": {"t": {"members": ["ana"]}}}
        out, sent = self._run(native)
        self.assertEqual((out["status"], sent), ("calculated", native))

    def test_all_errors_at_once_with_the_callers_ids(self):
        s = _situation()
        s["people"][0]["ssn_card_type"] = "VALID"
        s["people"][0]["bogus_income"] = 5
        del s["people"][1]["age"]
        s["tax_units"][0]["members"] = ["ana", "bob"]
        s["tax_units"][0]["filing_status"] = "single"
        errors = self._errors(s, variables=["eitc", "earned_income_tax_credit"])
        self.assertEqual(set(errors), {
            "situation.people[0].ssn_card_type", "situation.people[0].bogus_income", "situation.people[1]",
            "situation.tax_units[0].members[1]", "situation.tax_units[0].filing_status", "variables[1]"})
        self.assertEqual(errors["situation.people[1]"]["example"], {"id": "bo", "age": "<whole number>"})
        self.assertEqual(errors["situation.tax_units[0].members[1]"]["example"]["members"], ["ana", "bo"])
        self.assertIn("SINGLE", errors["situation.tax_units[0].filing_status"]["reason"])
        self.assertEqual(errors["variables[1]"]["example"], ["eitc"])

    def test_errors_in_a_standard_situation_keep_its_shape(self):
        errors = self._errors({"people": {"ana": {"age": {"2025": "old"}}}, "tax_units": {"t": {"members": ["anna"]}}})
        self.assertEqual(errors["situation.people.ana.age"]["example"], {"ana": {"age": "<whole number>"}})
        self.assertEqual(errors["situation.tax_units.t.members[0]"]["example"], {"t": {"members": ["ana"]}})

    def test_person_in_two_units_of_one_kind(self):
        s = _situation()
        s["people"].append({"id": "cy", "age": 40})
        s["tax_units"].append({"members": ["cy", "bo"]})
        error = self._errors(s)["situation.tax_units"]
        self.assertIn("bo", error["reason"])
        self.assertIn("once per", error["reason"])
        self.assertEqual(error["example"], [{"members": ["ana"]}, {"members": ["cy"]}])

    def test_missing_arguments_are_named_like_any_other_error(self):
        errors = self._errors(None, year=None)
        self.assertEqual(sorted(errors), ["situation", "year"])
        for e in errors.values():
            self.assertIn("required argument is missing", e["reason"])

    def test_year_put_inside_the_situation(self):
        errors = self._errors({**_situation(), "year": 2025}, year=None)
        self.assertIn("separate argument, beside situation", errors["situation.year"]["reason"])
        self.assertIn("year", errors)

    def test_null_is_not_a_value(self):
        s = _situation()
        s["people"][1]["ssn_card_type"] = None
        error = self._errors(s)["situation.people[1].ssn_card_type"]
        self.assertIn("once per possible value", error["reason"])

    def test_wrong_kind_of_group_and_wrong_shapes(self):
        s = _situation()
        s["people"][0]["state_name"] = "OH"
        s["tax_units_2"] = [{"members": ["bo"]}]
        errors = self._errors(s, year="2025")
        self.assertIn("households", errors["situation.people[0].state_name"]["reason"])
        self.assertEqual({"situation.tax_units_2", "year"} - set(errors), set())
        for bad in ("text", None, [], {}, {"people": "ana"}, {"people": ["ana"]}, {"people": []}):
            with self.subTest(bad=bad):
                self.assertTrue(self._errors(bad))
        self.assertTrue(self._errors(_situation(), variables="eitc"))

    def test_people_left_out_of_a_group_are_named_not_refused(self):
        s = _situation()
        s["tax_units"][0]["members"] = ["ana"]
        out, _ = self._run(s)
        self.assertEqual(out["status"], "calculated")
        self.assertIn("bo", out["notes"][0])
        self.assertNotIn("notes", self._run(_situation())[0])

    def test_policyengine_failure_says_no_credit(self):
        out, _ = self._run(_situation(), error=ValueError("boom"))
        self.assertEqual((out["status"], out["error"]), ("error", "ValueError: boom"))
        self.assertIn("No credit was calculated, and none should be stated from memory", out["refusals"][-1]["reason"])

    def test_schema_survives_the_gemini_sanitizer(self):
        sent = _sanitize_gemini_schema(pe.SITUATION_SCHEMA)
        person = sent["properties"]["people"]["items"]
        self.assertLessEqual({"id", "age", "employment_income", "self_employment_income", "unemployment_compensation",
                              "taxable_interest_income", "tax_exempt_interest_income", "qualified_dividend_income",
                              "is_tax_unit_dependent", "ssn_card_type"}, set(person["properties"]))
        self.assertEqual(person["required"], ["id", "age"])
        self.assertIn("HEAD_OF_HOUSEHOLD", sent["properties"]["tax_units"]["items"]["properties"]["filing_status"]["enum"])
        self.assertNotIn('"properties": {}', json.dumps(sent))

    def test_nothing_the_model_reads_names_a_dev_scenario(self):
        from tests.tools.test_eval_frozen import ROOT, _tool_docstrings

        text = _tool_docstrings(ROOT / "eval/pe_mcp_server.py")["calculate"] + json.dumps(
            [pe.SITUATION_SCHEMA, pe.VARIABLES_SCHEMA])
        dev = json.loads((ROOT / "eval/scenarios/dev/scenarios.json").read_text(encoding="utf-8"))["scenarios"]
        ids = {p["id"] for s in dev for p in s["household"]["people"]} - {"a"}
        amounts = {str(v) for s in dev for p in s["household"]["people"] for v in p.get("income", {}).values() if v}
        words = set(re.findall(r"[A-Za-z0-9_]+", text))
        self.assertEqual(words & {i for i in ids if i != "you"}, set())
        self.assertNotIn('"you"', text)
        self.assertEqual(words & amounts, set())


if __name__ == "__main__":
    unittest.main()
