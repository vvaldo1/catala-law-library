"""Tests for the pure-stdlib MCP tool handlers (mcp_server.tools).

Runs on system Python without requiring the mcp SDK package.
"""

import json
import re
import unittest

from pathlib import Path
from laws import COVERAGE, RULES_VERSION, household
from mcp_server.schema import HOUSEHOLD_SCHEMA, PROGRAMS_SCHEMA, UNKNOWN_FACTS_SCHEMA
from mcp_server.tools import calculate, coverage, required_facts


def _parent_and_child(wages=10000, parent_age=30, child_age=5, months=12, with_home_upkeep=False, **child_extra):
    kid = {"id": "kid", "age_at_end_of_year": child_age}
    kid.update(child_extra)
    h = {
        "people": [
            {
                "id": "you",
                "age_at_end_of_year": parent_age,
                "income": {"wages": wages},
                "tax_return": {"claims_as_qualifying_child": ["kid"]},
            },
            kid,
        ],
        "relationships": [{"person": "kid", "is": "child", "of": "you"}],
        "living_together": [{"people": ["you", "kid"], "months": months}],
    }
    if with_home_upkeep:
        h["homes"] = [{"members": ["you", "kid"], "upkeep_paid_by": {"you": 10000}}]
    return h


def _two_parents(nights_a=None, nights_b=None, agi_a=20000, agi_b=30000):
    living = [
        {"people": ["a", "kid"], "months": 9},
        {"people": ["b", "kid"], "months": 9},
    ]
    if nights_a is not None:
        living[0]["nights"] = nights_a
    if nights_b is not None:
        living[1]["nights"] = nights_b
    return {
        "people": [
            {
                "id": "a",
                "age_at_end_of_year": 35,
                "income": {"wages": agi_a},
                "tax_return": {"claims_as_qualifying_child": ["kid"]},
            },
            {
                "id": "b",
                "age_at_end_of_year": 35,
                "income": {"wages": agi_b},
                "tax_return": {"claims_as_qualifying_child": ["kid"]},
            },
            {
                "id": "kid",
                "age_at_end_of_year": 8,
                "support_received": [
                    {"provider": "a", "amount": 5000},
                    {"provider": "b", "amount": 5000},
                ],
            },
        ],
        "relationships": [
            {"person": "kid", "is": "child", "of": "a"},
            {"person": "kid", "is": "child", "of": "b"},
        ],
        "living_together": living,
    }


class CoverageToolTest(unittest.TestCase):
    def test_coverage_lists_programs_periods_version_and_notice(self):
        r = coverage()
        self.assertEqual(r["rules_version"], RULES_VERSION)
        self.assertEqual(r["states"], [])
        self.assertIn("definitions", r["programs"])
        self.assertIn("eitc", r["programs"])
        self.assertEqual(r["programs"]["definitions"]["periods"], list(COVERAGE["definitions"]))
        self.assertEqual(r["programs"]["eitc"]["periods"], list(COVERAGE["eitc"]))
        self.assertEqual(r["programs"]["eitc"]["jurisdiction"], "federal")
        self.assertTrue(r["programs"]["eitc"]["last_verified"])
        self.assertTrue(r["programs"]["definitions"]["last_verified"])
        self.assertIn("not legal or tax advice", r["notice"].lower())


class RequiredFactsToolTest(unittest.TestCase):
    def test_required_facts_eitc_2025_and_2026(self):
        for year in (2025, 2026):
            with self.subTest(year=year):
                r = required_facts("eitc", year)
                self.assertEqual(r["refusals"], [])
                self.assertEqual(r["period"], year)
                self.assertEqual(r["rules_version"], RULES_VERSION)
                self.assertIn("not legal or tax advice", r["notice"].lower())
                facts_by_name = {f["fact"]: f for f in r["facts"]}
                self.assertIn("people[].valid_ssn", facts_by_name)
                self.assertIn("32", facts_by_name["people[].valid_ssn"]["legal_test"])
                self.assertIn("living_together[].months", facts_by_name)
                self.assertIn("152(c)(1)(B)", facts_by_name["living_together[].months"]["legal_test"])
                self.assertIn("living_together[].nights", facts_by_name)
                self.assertIn("152(c)(4)(B)", facts_by_name["living_together[].nights"]["legal_test"])
                self.assertIn("wages", r["supported_income_types"])

    def test_required_facts_definitions_2024(self):
        r = required_facts("definitions", 2024)
        self.assertEqual(r["refusals"], [])
        self.assertEqual(r["period"], 2024)
        self.assertTrue(any("152" in f["legal_test"] for f in r["facts"]))

    def test_required_facts_refuses_unsupported_program_year_or_state(self):
        self.assertTrue(required_facts("snap", 2025)["refusals"])
        self.assertTrue(required_facts("eitc", 2027)["refusals"])
        self.assertTrue(required_facts("eitc", 2024)["refusals"])
        self.assertTrue(required_facts("eitc", 2025, state="TX")["refusals"])


class CalculateToolTest(unittest.TestCase):
    def test_calculate_eitc_and_definitions_2025_and_2026(self):
        for year, wages, expected_credit in ((2025, 10000, 3409), (2026, 5000, 1709)):
            with self.subTest(year=year, wages=wages):
                r = calculate(_parent_and_child(wages=wages, with_home_upkeep=True), ["definitions", "eitc"], year)
                self.assertEqual(r["refusals"], [])
                self.assertTrue(r["determined"])
                self.assertEqual(r["period"], year)
                self.assertEqual(r["rules_version"], RULES_VERSION)
                self.assertEqual(r["programs"]["eitc"]["units"]["you"]["credit"], expected_credit)
                self.assertTrue(r["programs"]["eitc"]["units"]["you"]["eligible"])
                self.assertEqual(r["programs"]["definitions"]["taxpayers"]["you"]["filing_status"], "head_of_household")
                self.assertTrue(any("32" in c for c in r["citations"]))
                self.assertTrue(any("152" in c for c in r["citations"]))
                self.assertTrue(r["assumed"])
                self.assertIn("not legal or tax advice", r["notice"].lower())
                # support_received is omitted, so it should be listed as missing (not branched)
                sf = [m for m in r["missing_facts"] if m["fact"] == "kid.support_received"]
                self.assertEqual(len(sf), 1)
                self.assertIsNone(sf[0]["changes_answer"])

    def test_calculate_citations_include_self_employment_and_rev_proc(self):
        h = _parent_and_child(wages=0)
        h["people"][0]["income"] = {"self_employment": 10000}
        r = calculate(h, ["eitc"], 2025)
        self.assertEqual(r["refusals"], [])
        self.assertEqual(r["programs"]["eitc"]["units"]["you"]["credit"], 3154)
        self.assertTrue(any("1401" in c for c in r["citations"]))
        self.assertTrue(any("164(f)" in c for c in r["citations"]))
        self.assertTrue(any("Rev. Proc. 2024-40" in c for c in r["citations"]))

        r26 = calculate(h, ["eitc"], 2026)
        self.assertTrue(any("Rev. Proc. 2025-32" in c for c in r26["citations"]))

    def test_calculate_refusals(self):
        # Unsupported income type
        h_bad_inc = _parent_and_child()
        h_bad_inc["people"][0]["income"]["capital_gains"] = 500
        r = calculate(h_bad_inc, ["eitc"], 2025)
        self.assertTrue(r["refusals"])
        self.assertIn("capital_gains", r["refusals"][0]["reason"])
        self.assertIn("not legal or tax advice", r["notice"].lower())

        # Unsupported year
        self.assertTrue(calculate(_parent_and_child(), ["eitc"], 2027)["refusals"])
        # Unsupported state
        self.assertTrue(calculate(_parent_and_child(), ["eitc"], 2025, state="CA")["refusals"])
        # Unsupported program
        self.assertTrue(calculate(_parent_and_child(), ["ctc"], 2025)["refusals"])
        # Malformed household (missing age/birth_date)
        bad_hh = {"people": [{"id": "you"}]}
        self.assertTrue(calculate(bad_hh, ["definitions"], 2025)["refusals"])
        # Unrecognized unknown_facts entry
        self.assertTrue(calculate(_parent_and_child(), ["eitc"], 2025, unknown_facts=["kid.favorite_color"])["refusals"])

    def test_branching_missing_months_changes_eitc(self):
        h = _parent_and_child(wages=10000, months=None)
        r = calculate(h, ["eitc"], 2025)
        self.assertEqual(r["refusals"], [])
        self.assertFalse(r["determined"])
        self.assertIsNone(r["programs"]["eitc"]["units"]["you"]["credit"])
        entry = next(m for m in r["missing_facts"] if m["fact"] == "you.living_together.kid.months")
        self.assertTrue(entry["changes_answer"])
        self.assertIn("152(c)(1)(B)", entry["legal_test"])
        credits = {
            b["assumption"]["you.living_together.kid.months"]: b["result"]["eitc"]["units"]["you"]["credit"]
            for b in entry["branches"]
        }
        self.assertEqual(credits, {7: 3409, 6: 649})

    def test_branching_missing_valid_ssn_changes_eitc_and_respects_1_1_0(self):
        # Age 24 filer: both branches eligible under RULES_VERSION 1.1.0, different credits.
        h = _parent_and_child(wages=10000, parent_age=24, valid_ssn=None)
        r = calculate(h, ["eitc"], 2025)
        self.assertEqual(r["refusals"], [])
        self.assertFalse(r["determined"])
        self.assertIsNone(r["programs"]["eitc"]["units"]["you"]["credit"])
        entry = next(m for m in r["missing_facts"] if m["fact"] == "kid.valid_ssn")
        self.assertTrue(entry["changes_answer"])
        self.assertIn("32(c)(3)(D)", entry["legal_test"])
        outcomes = {
            b["assumption"]["kid.valid_ssn"]: (
                b["result"]["eitc"]["units"]["you"]["eligible"],
                b["result"]["eitc"]["units"]["you"]["credit"],
            )
            for b in entry["branches"]
        }
        self.assertEqual(outcomes, {True: (True, 3409), False: (True, 649)})

    def test_branching_missing_valid_ssn_no_effect_at_high_income(self):
        h = _parent_and_child(wages=80000, valid_ssn=None)
        r = calculate(h, ["eitc"], 2025)
        self.assertEqual(r["refusals"], [])
        self.assertTrue(r["determined"])
        self.assertEqual(r["programs"]["eitc"]["units"]["you"]["credit"], 0)
        entry = next(m for m in r["missing_facts"] if m["fact"] == "kid.valid_ssn")
        self.assertFalse(entry["changes_answer"])

    def test_branching_explicit_unknown_facts(self):
        r = calculate(_parent_and_child(wages=10000), ["eitc"], 2025, unknown_facts=["kid.valid_ssn"])
        self.assertFalse(r["determined"])
        entry = next(m for m in r["missing_facts"] if m["fact"] == "kid.valid_ssn")
        self.assertTrue(entry["changes_answer"])
        # Ensure kid.valid_ssn is not falsely reported as assumed
        for a in r["assumed"]:
            if a.get("person") == "kid":
                self.assertNotIn("valid_ssn", a.get("defaults", {}))

    def test_branching_tie_breaker_missing_nights(self):
        r = calculate(_two_parents(nights_a=None, nights_b=None), ["definitions", "eitc"], 2025)
        self.assertEqual(r["refusals"], [])
        self.assertIsNone(r["programs"]["definitions"]["qualifying_child_claims"]["kid"]["winner"])
        entry = next(m for m in r["missing_facts"] if "nights" in m["fact"])
        self.assertTrue(entry["changes_answer"])
        self.assertIn("152(c)(4)(B)", entry["legal_test"])
        winners = [
            b["result"]["definitions"]["qualifying_child_claims"]["kid"]["winner"]
            for b in entry["branches"]
        ]
        self.assertEqual(sorted(winners), ["a", "b", "b"])

    def test_branching_native_missing_form_8862(self):
        h = _parent_and_child(wages=10000)
        h["people"][0]["agency_determinations"] = {
            "form_8862_required": {"years": [2025], "scope": "with_qualifying_child"}
        }
        r = calculate(h, ["eitc"], 2025)
        self.assertEqual(r["refusals"], [])
        self.assertIsNone(r["programs"]["eitc"]["units"]["you"]["credit"])
        entry = next(m for m in r["missing_facts"] if m["fact"] == "you.tax_return.form_8862_attached")
        self.assertTrue(entry["changes_answer"])
        credits = {
            b["assumption"]["you.tax_return.form_8862_attached"]: b["result"]["eitc"]["units"]["you"]["credit"]
            for b in entry["branches"]
        }
        self.assertEqual(credits, {True: 3409, False: 0})

    def test_branching_native_missing_same_household_separated_spouse(self):
        h = _parent_and_child(wages=10000)
        h["people"][0]["marital"] = {
            "married_at_year_end": True,
            "spouse": "sp",
            "written_separation_agreement": True,
            "lived_apart_from_spouse_last_6_months": False,
        }
        h["people"].append({
            "id": "sp",
            "age_at_end_of_year": 30,
            "marital": {"married_at_year_end": True, "spouse": "you"},
        })
        r = calculate(h, ["eitc"], 2025)
        self.assertEqual(r["refusals"], [])
        entry = next(m for m in r["missing_facts"] if m["fact"] == "you.marital.same_household_as_spouse_at_year_end")
        self.assertTrue(entry["changes_answer"])
        credits = {
            b["assumption"]["you.marital.same_household_as_spouse_at_year_end"]: b["result"]["eitc"]["units"]["you"]["credit"]
            for b in entry["branches"]
        }
        self.assertEqual(credits, {True: 0, False: 3409})

    def test_branching_native_missing_claims_as_qualifying_child(self):
        h = _two_parents(nights_a=200, nights_b=150)
        del h["people"][0]["tax_return"]["claims_as_qualifying_child"]
        r = calculate(h, ["definitions"], 2025)
        self.assertEqual(r["refusals"], [])
        entry = next(m for m in r["missing_facts"] if m["fact"] == "a.tax_return.claims_as_qualifying_child")
        self.assertTrue(entry["changes_answer"])
        winners = {
            tuple(b["assumption"]["a.tax_return.claims_as_qualifying_child"]):
                b["result"]["definitions"]["qualifying_child_claims"]["kid"]["winner"]
            for b in entry["branches"]
        }
        self.assertEqual(winners, {("kid",): "a", (): "b"})

    def test_calculate_eitc_without_any_tax_return_refuses(self):
        hh = {
            "people": [
                {"id": "you", "age_at_end_of_year": 30, "income": {"wages": 10000}},
            ]
        }
        for progs in (["eitc"], ["definitions", "eitc"]):
            with self.subTest(programs=progs):
                r = calculate(hh, progs, 2025)
                self.assertFalse(r["determined"])
                self.assertEqual(r["programs"], {})
                self.assertTrue(r["refusals"])
                reason = r["refusals"][0]["reason"]
                self.assertIn("tax_return", reason)
                self.assertIn('"files"', reason)
                self.assertIn('"claims_as_qualifying_child"', reason)

        # definitions alone without tax_return is still allowed
        r_def = calculate(hh, ["definitions"], 2025)
        self.assertEqual(r_def["refusals"], [])
        self.assertTrue(r_def["determined"])

        # unsupported income refusal is preserved even when tax_return is omitted
        hh_bad_inc = {
            "people": [
                {"id": "you", "age_at_end_of_year": 30, "income": {"wages": 10000, "capital_gains": 500}},
            ]
        }
        r_inc = calculate(hh_bad_inc, ["eitc"], 2025)
        self.assertTrue(r_inc["refusals"])
        self.assertIn("capital_gains", r_inc["refusals"][0]["reason"])

        # the advertised minimal tax_return shape is accepted by calculate
        hh_min = {
            "people": [
                {
                    "id": "you",
                    "age_at_end_of_year": 30,
                    "income": {"wages": 10000},
                    "tax_return": {"files": True, "claims_as_qualifying_child": []},
                },
            ]
        }
        r_ok = calculate(hh_min, ["eitc"], 2025)
        self.assertEqual(r_ok["refusals"], [])
        self.assertTrue(r_ok["determined"])
        self.assertIn("you", r_ok["programs"]["eitc"]["units"])

    def test_calculate_relationship_missing_fields_error_shows_shape(self):
        cases = [
            ({"is": "child", "of": "you"}, ("person",)),
            ({"person": "kid", "is": "child"}, ("of",)),
            ({"person": "kid", "of": "you"}, ("is",)),
            ({"person": None, "is": "child", "of": "you"}, ("person",)),
            ({"person": "kid", "is": None, "of": "you"}, ("is",)),
            ({"person": "kid", "is": "child", "of": None}, ("of",)),
            ({}, ("person", "is", "of")),
        ]
        for rel, missing in cases:
            with self.subTest(rel=rel):
                h = _parent_and_child()
                h["relationships"] = [rel]
                r = calculate(h, ["eitc"], 2025)
                self.assertFalse(r["determined"])
                self.assertTrue(r["refusals"])
                reason = r["refusals"][0]["reason"]
                self.assertNotIn("unknown person None", reason)
                for key in missing:
                    self.assertIn(key, reason)
                self.assertIn('{"person": "<id>", "is": "<relationship>", "of": "<id>"}', reason)

        # Unknown non-None person id keeps its existing error message
        h_unknown = _parent_and_child()
        h_unknown["relationships"] = [{"person": "ghost", "is": "child", "of": "you"}]
        r_unknown = calculate(h_unknown, ["eitc"], 2025)
        self.assertIn("unknown person 'ghost'", r_unknown["refusals"][0]["reason"])

    def test_relationship_error_names_entry_index_and_received_entry(self):
        h = _parent_and_child()
        h["relationships"].append({"is": "child", "of": "you"})
        reason = calculate(h, ["eitc"], 2025)["refusals"][0]["reason"]
        self.assertIn("relationships[1]", reason)
        self.assertIn('{"is": "child", "of": "you"}', reason)

    def test_unknown_facts_error_states_accepted_forms(self):
        r = calculate(_parent_and_child(), ["eitc"], 2025, unknown_facts=["valid_ssn"])
        reason = r["refusals"][0]["reason"]
        self.assertIn('"<person_id>.<field>"', reason)
        self.assertIn("valid_ssn", reason.split(";", 1)[1])
        self.assertIn("living_together", reason)

    def test_input_error_refusal_says_nothing_was_calculated(self):
        h = _parent_and_child()
        h["relationships"] = [{"is": "child", "of": "you"}]
        for r in (calculate(h, ["eitc"], 2025),
                  calculate(_parent_and_child(), ["eitc"], 2025, unknown_facts=["valid_ssn"])):
            with self.subTest(reason=r["refusals"][0]["reason"]):
                self.assertEqual(r["programs"], {})
                self.assertIn("Nothing was calculated", r["refusals"][-1]["reason"])

    def test_server_calculate_docstring_shows_tie_breaker_and_unknown_fact_inputs(self):
        import ast
        src = (Path(__file__).resolve().parents[2] / "mcp_server" / "server.py").read_text(encoding="utf-8")
        doc = next(ast.get_docstring(n) for n in ast.walk(ast.parse(src))
                   if isinstance(n, ast.FunctionDef) and n.name == "calculate")
        self.assertIn('"nights"', doc)
        self.assertIn('unknown_facts=["<person_id>.valid_ssn"]', doc)
        self.assertIn("each with its own", doc)

    def test_server_calculate_docstring_has_minimal_household_example(self):
        server_src = (Path(__file__).resolve().parents[2] / "mcp_server" / "server.py").read_text(encoding="utf-8")
        self.assertIn('"relationships"', server_src)
        self.assertIn('"living_together"', server_src)
        self.assertIn('"income"', server_src)


def _errors(r):
    """{path: refusal} for every input error of a result."""
    return {e["path"]: e for e in r["refusals"] if "path" in e}


class CalculateSchemaTest(unittest.TestCase):
    """The schema the model receives names every field the household reader accepts, and nothing else."""

    @staticmethod
    def _props(node):
        node = node.get("anyOf", [node])[0]
        return node.get("items", node)["properties"]

    def test_schema_fields_equal_the_reader_fields(self):
        hh = HOUSEHOLD_SCHEMA["properties"]
        person = self._props(hh["people"])
        self.assertEqual(set(hh), {"people", "relationships", "living_together", "homes", "custody"})
        self.assertEqual(set(person), household.PERSON_KEYS)
        self.assertEqual(set(self._props(person["tax_return"])), household.RETURN_KEYS)
        self.assertEqual(set(self._props(person["marital"])), household.MARITAL_KEYS)
        self.assertEqual(set(self._props(person["income"])), set(household.INCOME_TYPES))
        self.assertEqual(set(self._props(person["support_received"])),
                         set(household.ITEM_DEFAULTS) | {"provider", "amount"})
        self.assertEqual(set(self._props(person["agency_determinations"])), household.AGENCY_KEYS)
        self.assertEqual(set(self._props(hh["custody"])), household.CUSTODY_KEYS)
        self.assertEqual(set(self._props(self._props(hh["custody"])["nights"])), household.NIGHT_KEYS)

    def test_required_fields_and_allowed_values(self):
        hh = HOUSEHOLD_SCHEMA["properties"]
        self.assertEqual(HOUSEHOLD_SCHEMA["required"], ["people"])
        self.assertEqual(hh["people"]["items"]["required"], ["id"])
        rel = hh["relationships"]["items"]
        self.assertEqual(rel["required"], ["person", "is", "of"])
        self.assertEqual(rel["properties"]["is"]["enum"], list(household.RELATIONSHIPS))
        self.assertEqual(hh["living_together"]["items"]["required"], ["people", "months"])
        self.assertIn("nights", hh["living_together"]["items"]["properties"])

    def test_gemini_conversion_keeps_types_required_and_enums(self):
        from eval.run_eval import _sanitize_gemini_schema
        rel = _sanitize_gemini_schema(HOUSEHOLD_SCHEMA)["properties"]["relationships"]["items"]
        self.assertEqual(rel["required"], ["person", "is", "of"])
        self.assertIn("child", rel["properties"]["is"]["enum"])
        self.assertNotIn('"properties": {}', json.dumps(HOUSEHOLD_SCHEMA))  # the Gemini API refuses empty objects
        self.assertNotIn("additionalProperties", json.dumps(_sanitize_gemini_schema(HOUSEHOLD_SCHEMA)))

    def test_every_fact_that_can_be_unknown_has_a_plain_description(self):
        def nullable(node):
            for name, sub in node.get("properties", {}).items():
                if "anyOf" in sub:
                    yield name, sub.get("description", "")
                yield from nullable(sub.get("items", sub["anyOf"][0] if "anyOf" in sub else sub))
        for name, text in nullable(HOUSEHOLD_SCHEMA):
            if "null if the user" in text:
                with self.subTest(field=name):
                    self.assertGreaterEqual(len(re.sub(r"Default \w+\W|null if .*", "", text).split()), 4, text)

    def test_schema_says_where_a_couples_combined_income_goes(self):
        """User decision 2026-12-22; self-employment tax is figured per person (26 U.S.C. § 1401, § 1402(b))."""
        text = self._props(HOUSEHOLD_SCHEMA)["people"]["items"]["properties"]["income"]["description"]
        for part in ("combined wages", "one spouse", '"income": {}', "self_employment", "who earned it"):
            self.assertIn(part, text)

    def test_schema_and_docstring_hold_no_dev_scenario_ids_or_amounts(self):
        import ast
        root = Path(__file__).resolve().parents[2]
        src = (root / "mcp_server" / "server.py").read_text(encoding="utf-8")
        doc = next(ast.get_docstring(n) for n in ast.walk(ast.parse(src))
                   if isinstance(n, ast.FunctionDef) and n.name == "calculate")
        text = doc + json.dumps([HOUSEHOLD_SCHEMA, PROGRAMS_SCHEMA, UNKNOWN_FACTS_SCHEMA], ensure_ascii=False)
        dev = json.loads((root / "eval" / "scenarios" / "dev" / "scenarios.json").read_text(encoding="utf-8"))["scenarios"]
        people = [p for s in dev for p in s["household"]["people"]]
        for pid in {p["id"] for p in people}:
            self.assertNotRegex(text, rf"""["'<]{re.escape(pid)}["'.>]""")
        amounts = {v for p in people for v in p.get("income", {}).values() if v >= 100}
        amounts |= {int(n) for n in re.findall(r'"credit": (\d{3,})', json.dumps([s["expected"] for s in dev]))}
        self.assertEqual({int(n) for n in re.findall(r"\d{3,}", text)} & amounts, set())


def _joint_couple(listed, months, **entry):
    """A joint return claiming one child; only `listed` has a living_together entry with the child."""
    return {
        "people": [
            {"id": "p", "age_at_end_of_year": 41, "income": {"wages": 9100},
             "marital": {"married_at_year_end": True, "spouse": "q"},
             "tax_return": {"joint_with": "q", "claims_as_qualifying_child": ["c"]}},
            {"id": "q", "age_at_end_of_year": 41, "income": {}, "marital": {"married_at_year_end": True, "spouse": "p"}},
            {"id": "c", "age_at_end_of_year": 3},
        ],
        "relationships": [{"person": "c", "is": "child", "of": "p"}, {"person": "c", "is": "child", "of": "q"}],
        "living_together": [{"people": [listed, "c"], "months": months, **entry}],
    }


class UnlistedJointSpouseTest(unittest.TestCase):
    """Only one spouse on a joint return has a living_together entry with a child.

    26 U.S.C. § 152(c)(1)(B), § 32(c)(3)(C): over half the year with the taxpayer; on a joint return either spouse
    is the taxpayer. Amounts: 2025 EIC Table, married filing jointly, $9,100: no child $649, one child $3,103.
    """

    def _missing(self, r, fact):
        return next(m for m in r["missing_facts"] if m["fact"] == fact)

    def _credits(self, entry, unit):
        return {b["result"]["eitc"]["units"][unit]["credit"] for b in entry["branches"]}

    def test_listed_spouse_at_or_under_half_the_year_leaves_the_answer_open(self):
        for listed, other in (("p", "q"), ("q", "p")):
            for months in (0, 4, 6):
                with self.subTest(listed=listed, months=months):
                    r = calculate(_joint_couple(listed, months), ["definitions", "eitc"], 2025)
                    m = self._missing(r, f"{other}.living_together.c.months")
                    self.assertEqual((r["determined"], m["changes_answer"]), (False, True))
                    self.assertIn("§ 152(c)(1)(B)", m["legal_test"])
                    self.assertEqual(self._credits(m, "p"), {649, 3103})
                    self.assertIsNone(r["programs"]["eitc"]["units"]["p"]["credit"])
                    self.assertIsNone(r["programs"]["eitc"]["units"]["p"]["qualifying_children"])
                    # 26 U.S.C. § 1(a), § 7703: the filing status does not depend on the child
                    self.assertEqual(r["programs"]["definitions"]["taxpayers"]["p"]["filing_status"],
                                     "married_filing_jointly")
                    self.assertEqual(m["how_to_supply"]["example"],
                                     [{"people": [other, "c"], "months": "<whole number>"}])

    def test_listed_spouse_over_half_the_year_settles_it(self):
        for listed, other in (("p", "q"), ("q", "p")):
            for months in (7, 12):
                r = calculate(_joint_couple(listed, months), ["definitions", "eitc"], 2025)
                with self.subTest(listed=listed, months=months):
                    self.assertTrue(r["determined"])
                    self.assertEqual(r["programs"]["eitc"]["units"]["p"]["credit"], 3103)
                    self.assertNotIn(f"{other}.living_together.c.months", [m["fact"] for m in r["missing_facts"]])
                    note = next(a for a in r["assumed"] if "household" in a)
                    self.assertEqual(note["household"], [{"living_together": {"people": [other, "c"], "months": "<whole number>"}}])
                    self.assertIn("no value changes this result", note["note"])
                for other_months in range(13):
                    h = _joint_couple(listed, months)
                    h["living_together"].append({"people": [other, "c"], "months": other_months})
                    with self.subTest(listed=listed, months=months, other_months=other_months):
                        stated = calculate(h, ["definitions", "eitc"], 2025)
                        self.assertEqual(stated["programs"], r["programs"])

    def test_unlisted_spouse_can_decide_the_tie_with_another_parent(self):
        # 26 U.S.C. § 152(c)(4)(B)(i): the parent with whom the child lived longer
        h = _joint_couple("p", 7, nights=100)
        h["people"].append({"id": "r", "age_at_end_of_year": 41, "income": {"wages": 9100},
                            "tax_return": {"claims_as_qualifying_child": ["c"]}})
        h["relationships"][1]["is"] = "stepchild"
        h["relationships"].append({"person": "c", "is": "child", "of": "r"})
        h["living_together"].append({"people": ["r", "c"], "months": 7, "nights": 170})
        r = calculate(h, ["definitions", "eitc"], 2025)
        m = self._missing(r, "q.living_together.c.months")
        winners = {b["result"]["definitions"]["qualifying_child_claims"]["c"]["winner"] for b in m["branches"]}
        self.assertTrue({"p", "r"} <= winners)
        self.assertIn("nights", m["how_to_supply"]["example"][0])
        self.assertFalse(r["determined"])
        h["living_together"][0]["nights"] = 171
        self.assertTrue(calculate(h, ["definitions", "eitc"], 2025)["determined"])

    def test_a_changed_qualifying_child_counts_even_when_the_credit_is_the_same(self):
        h = _joint_couple("p", 4)
        h["people"][0]["income"] = {"wages": 0}
        r = calculate(h, ["eitc"], 2025)
        self.assertEqual(self._credits(self._missing(r, "q.living_together.c.months"), "p"), {0})
        self.assertEqual((r["determined"], r["programs"]["eitc"]["units"]["p"]["credit"],
                          r["programs"]["eitc"]["units"]["p"]["qualifying_children"]), (False, 0, None))

    def test_unlisted_spouse_can_have_had_a_newborn_all_its_life(self):
        # IRS Pub. 501 (2025), p. 13: a child born in the year counts if it lived with the taxpayer since birth
        h = _joint_couple("p", 1)
        h["people"][2] = {"id": "c", "birth_date": "2025-09-10"}
        m = self._missing(calculate(h, ["eitc"], 2025), "q.living_together.c.months")
        self.assertIn(True, [b["assumption"].get("q.living_together.c.all_of_time_alive") for b in m["branches"]])
        h["living_together"][0]["all_of_time_alive"] = True
        self.assertTrue(calculate(h, ["eitc"], 2025)["determined"])

    def test_no_unlisted_time_when_both_or_no_joint_return(self):
        h = _joint_couple("p", 4)
        h["living_together"].append({"people": ["q", "c"], "months": 4})
        r = calculate(h, ["eitc"], 2025)
        self.assertEqual((r["determined"], r["programs"]["eitc"]["units"]["p"]["credit"]), (True, 649))
        self.assertEqual([a for a in r["assumed"] if "household" in a], [])


class CalculateInputErrorsTest(unittest.TestCase):
    def test_all_errors_come_back_at_once_with_path_and_own_ids(self):
        h = _two_parents(nights_a=200, nights_b=100)
        h["relationships"][0].pop("person")
        h["living_together"][0]["months"] = 15
        h["living_together"][1]["people"] = ["b", "kid", "a"]
        h["people"][0]["income"] = [{"type": "wages", "amount": 1}]
        h["people"][2]["tax_return"] = {"valid_ssn": None}
        h["people"][1]["marital"] = {"married_at_year_end": None}
        r = calculate(h, ["eitc"], 2025, unknown_facts=["valid_ssn"])
        errors = _errors(r)
        self.assertEqual(set(errors), {
            "household.relationships[0]", "household.living_together[0].months",
            "household.living_together[1].people", "household.people[0].income",
            "household.people[2].tax_return.valid_ssn", "household.people[1].marital.married_at_year_end",
            "unknown_facts[0]",
        })
        self.assertEqual(r["status"], "input_error")
        self.assertEqual(r["programs"], {})
        self.assertEqual(errors["household.relationships[0]"]["example"],
                         {"person": "<one of: b, kid>", "is": "child", "of": "a"})
        self.assertEqual(errors["household.living_together[1].people"]["example"]["people"], ["b", "kid"])
        self.assertEqual(errors["household.people[0].income"]["example"], {"id": "a", "income": {"wages": "<amount>"}})
        self.assertEqual(errors["household.people[2].tax_return.valid_ssn"]["example"], {"id": "kid", "valid_ssn": None})
        self.assertEqual(errors["unknown_facts[0]"]["example"], ["a.valid_ssn", "b.valid_ssn", "kid.valid_ssn"])

    def test_examples_use_the_only_possible_id_but_never_invent_facts(self):
        h = _parent_and_child()
        h["relationships"] = [{"is": "child", "of": "you"}]
        h["people"][1].pop("age_at_end_of_year")
        errors = _errors(calculate(h, ["eitc"], 2025))
        self.assertEqual(errors["household.relationships[0]"]["example"], {"person": "kid", "is": "child", "of": "you"})
        self.assertEqual(errors["household.people[1]"]["example"],
                         {"id": "kid", "age_at_end_of_year": "<whole number>"})

    def test_corrected_example_is_accepted(self):
        h = _parent_and_child()
        h["relationships"] = [{"is": "child", "of": "you"}]
        h["people"][1]["tax_return"] = {"valid_ssn": None}
        errors = _errors(calculate(h, ["eitc"], 2025))
        h["relationships"] = [errors["household.relationships[0]"]["example"]]
        del h["people"][1]["tax_return"]
        h["people"][1].update(errors["household.people[1].tax_return.valid_ssn"]["example"])
        r = calculate(h, ["eitc"], 2025)
        self.assertEqual((r["refusals"], r["status"]), ([], "calculated"))
        self.assertIn("kid.valid_ssn", [m["fact"] for m in r["missing_facts"]])

    def test_examples_never_drop_or_deny_what_the_caller_may_have_meant(self):
        # a person whose id is also a relationship word
        h = json.loads(json.dumps(_two_parents()).replace("kid", "child"))
        h["relationships"][0].pop("person")
        example = _errors(calculate(h, ["eitc"], 2025))["household.relationships[0]"]["example"]
        self.assertEqual(example["person"], "<one of: b, child>")
        # a mistyped id stays visible as an open question
        h = _parent_and_child()
        h["people"][0]["tax_return"]["claims_as_qualifying_child"] = ["kid^"]
        errors = _errors(calculate(h, ["eitc"], 2025))
        self.assertEqual(errors["household.people[0].tax_return.claims_as_qualifying_child[0]"]["example"],
                         {"id": "you", "tax_return": {"claims_as_qualifying_child": ["kid"]}})
        # an unreadable tax_return does not become "claims no child"
        h["people"][0]["tax_return"] = "single"
        example = _errors(calculate(h, ["eitc"], 2025))["household.people[0].tax_return"]["example"]
        self.assertEqual(example["tax_return"], {"claims_as_qualifying_child": "<list of ids; [] if none>"})

    def test_living_together_with_nobody_else_listed_is_left_out(self):
        h = {"people": [{"id": "solo", "age_at_end_of_year": 41, "tax_return": {"claims_as_qualifying_child": []}}],
             "living_together": [{"people": ["solo"], "months": 12}]}
        error = _errors(calculate(h, ["eitc"], 2025))["household.living_together[0].people"]
        self.assertIn("leave living_together out", error["reason"])
        self.assertEqual(error["example"], {"living_together": []})

    def test_joint_spouse_with_own_tax_return(self):
        h = {"people": [{"id": "p", "age_at_end_of_year": 41, "tax_return": {"joint_with": "q", "claims_as_qualifying_child": []}},
                        {"id": "q", "age_at_end_of_year": 41, "tax_return": {"claims_as_qualifying_child": []}}]}
        error = _errors(calculate(h, ["eitc"], 2025))["household.people[1].tax_return"]
        self.assertIn("joint", error["reason"])

    def test_joint_return_with_one_spouse_in_living_together(self):
        h = {
            "people": [
                {"id": "p", "age_at_end_of_year": 41, "income": {"wages": 9100},
                 "marital": {"married_at_year_end": True, "spouse": "q"},
                 "tax_return": {"joint_with": "q", "claims_as_qualifying_child": ["c"]}},
                {"id": "q", "age_at_end_of_year": 41, "income": {}, "marital": {"married_at_year_end": True, "spouse": "p"}},
                {"id": "c", "age_at_end_of_year": 3},
            ],
            "relationships": [{"person": "c", "is": "child", "of": "p"}, {"person": "c", "is": "child", "of": "q"}],
        }
        for spouse in ("p", "q"):
            with self.subTest(spouse=spouse):
                r = calculate({**h, "living_together": [{"people": [spouse, "c"], "months": 12}]}, ["eitc"], 2025)
                self.assertEqual(r["status"], "calculated")
                self.assertEqual(r["programs"]["eitc"]["units"]["p"]["qualifying_children"], ["c"])

    def test_misplaced_and_misspelled_fields(self):
        h = _parent_and_child()
        h["tax_return"] = {"claims_as_qualifying_child": ["kid"]}
        h["people"][0]["tax_return"]["filing_status"] = "single"
        h["relationships"][0]["is"] = "son"
        errors = _errors(calculate(h, ["eitc"], 2025))
        self.assertIn("person object", errors["household.tax_return"]["reason"])
        self.assertEqual(errors["household.tax_return"]["example"],
                         {"id": "<one of: you, kid>", "tax_return": {"claims_as_qualifying_child": ["kid"]}})
        self.assertIn("definitions", errors["household.people[0].tax_return.filing_status"]["reason"])
        self.assertIn("stepchild", errors["household.relationships[0].is"]["reason"])

    def test_unknown_ids_duplicate_ids_and_non_objects(self):
        for label, change, path in (
            ("ghost", lambda h: h["people"][0]["tax_return"].update(claims_as_qualifying_child=["ghost"]),
             "household.people[0].tax_return.claims_as_qualifying_child[0]"),
            ("duplicate", lambda h: h["people"][1].update(id="you"), "household.people[1].id"),
            ("reserved", lambda h: h["people"][1].update(id="state"), "household.people[1].id"),
            ("same pair", lambda h: h["living_together"][0].update(people=["you", "you"]),
             "household.living_together[0].people"),
            ("null list", lambda h: h.update(relationships=None), "household.relationships"),
            ("text person", lambda h: h["people"].append("kid"), "household.people[2]"),
            ("payer", lambda h: h.update(homes=[{"members": ["you"], "upkeep_paid_by": {"you:": 5}}]),
             "household.homes[0].upkeep_paid_by"),
        ):
            with self.subTest(label=label):
                h = _parent_and_child()
                change(h)
                r = calculate(h, ["eitc"], 2025)
                self.assertIn(path, _errors(r))
                self.assertEqual(r["programs"], {})
        for bad in (None, [], "text", 5):
            with self.subTest(household=bad):
                self.assertEqual(calculate(bad, ["eitc"], 2025)["status"], "input_error")

    def test_every_input_error_has_a_path_a_reason_and_an_example(self):
        h = _two_parents()
        h["people"][0]["tax_return"] = "yes"
        h["people"][1]["died_on"] = "last May"
        h["custody"] = [{"child": "kid", "parents": ["a"]}]
        h["living_together"][0]["months_in_united_states"] = 12
        r = calculate(h, ["eitc"], 2025)
        self.assertGreaterEqual(len(_errors(r)), 4)
        for e in _errors(r).values():
            self.assertTrue(e["reason"])
            self.assertIn("example", e)

    def test_no_result_says_no_credit_and_only_input_errors_say_call_again(self):
        bad_input = _parent_and_child()
        bad_input["relationships"] = [{"is": "child", "of": "you"}]
        unsupported = _parent_and_child()
        unsupported["people"][0]["income"]["royalties"] = 5
        for label, r, status in (
            ("input", calculate(bad_input, ["eitc"], 2025), "input_error"),
            ("no tax_return", calculate({"people": [{"id": "you", "age_at_end_of_year": 30}]}, ["eitc"], 2025), "input_error"),
            ("income", calculate(unsupported, ["eitc"], 2025), "refused"),
            ("year", calculate(_parent_and_child(), ["eitc"], 2027), "refused"),
            ("state", calculate(_parent_and_child(), ["eitc"], 2025, state="CA"), "refused"),
            ("program", calculate(_parent_and_child(), ["ctc"], 2025), "refused"),
        ):
            with self.subTest(label=label):
                last = r["refusals"][-1]["reason"]
                self.assertEqual(r["status"], status)
                self.assertIn("No credit was calculated, and none should be stated from memory", last)
                self.assertEqual("call calculate again" in last, status == "input_error")

    def test_claimed_child_without_relationship_or_home_facts_is_reported_as_assumed(self):
        h = _parent_and_child()
        del h["relationships"], h["living_together"]
        r = calculate(h, ["eitc"], 2025)
        notes = json.dumps([a for a in r["assumed"] if "household" in a])
        self.assertIn("relationships", notes)
        self.assertIn("living_together", notes)

    def test_missing_nights_say_how_to_supply_them(self):
        r = calculate(_two_parents(), ["definitions"], 2025)
        entry = next(m for m in r["missing_facts"] if "nights" in m["fact"])
        self.assertIn("household.living_together", entry["how_to_supply"]["path"])
        self.assertEqual(entry["how_to_supply"]["example"], [
            {"people": ["a", "kid"], "months": 9, "nights": "<whole number>"},
            {"people": ["b", "kid"], "months": 9, "nights": "<whole number>"},
        ])

    def test_household_is_not_changed_by_the_call(self):
        h = _parent_and_child()
        h["relationships"] = [{"is": "child", "of": "you"}]
        before = json.dumps(h)
        calculate(h, ["eitc"], 2025, unknown_facts=["kid.valid_ssn"])
        self.assertEqual(json.dumps(h), before)


if __name__ == "__main__":
    unittest.main()
