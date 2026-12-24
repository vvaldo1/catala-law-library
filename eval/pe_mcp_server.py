# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 vvaldo1
#
# This file is free software: you can redistribute it and/or modify it under the
# terms of the GNU Affero General Public License as published by the Free Software
# Foundation, either version 3 of the License, or (at your option) any later
# version. It is distributed WITHOUT ANY WARRANTY; without even the implied warranty
# of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See LICENSE in the root
# folder. It imports PolicyEngine (AGPL-3.0); see NOTICE.

"""Thin PolicyEngine MCP wrapper for the Week 6 eval comparison (eval-only).

NEVER imported by laws/ or mcp_server/. PolicyEngine is AGPL-3.0 and is used
here strictly as a baseline wrapper—without our definitions engine, IRS EIC
Table lookups, or missing-facts branching—so the 3-way comparison (AI alone vs
AI + mcp_server vs AI + PE) is fair and matches docs/PLAN.pdf pp. 7-8. Its
interface matches our calculate tool: typed inputs, every input error at once
with a corrected example, and a plain statement when no credit was calculated.
Inputs are converted to a standard PolicyEngine Situation; results are
PolicyEngine's own, unchanged.

Run the handler check directly with:

    .venv-policyengine/bin/python -m eval.pe_mcp_server --self-test

To run as a stdio MCP server, install mcp==2.4.0 into .venv-policyengine/ (with
explicit user approval first) and execute:

    .venv-policyengine/bin/python -m eval.pe_mcp_server
"""

from __future__ import annotations

import difflib
import importlib.metadata
import json
import sys
from typing import Annotated, Any

try:
    from pydantic import WithJsonSchema
except ImportError:  # the system python runs the tests without the MCP environment
    WithJsonSchema = None

from mcp_server.input_check import ARGUMENTS, FIX_INPUT, NO_RESULT, _Checker, missing_argument
from mcp_server.schema import PersonId, _amount, _arr, _bool, _enum, _int, _obj, advertise_required

DEFAULT_VARIABLES = (
    "eitc",
    "eitc_eligible",
    "eitc_child_count",
    "eitc_earned_income",
    "adjusted_gross_income",
    "filing_status",
)


_MEMBERS = _arr(PersonId(type="string"), "Ids of the people in it.", minItems=1)
_PERSON = _obj(
    {
        "id": {"type": "string", "description": "Any unique name."},
        "age": _int(0, description="Age at the end of the year."),
        "employment_income": _amount("Wages, in dollars for the year."),
        "self_employment_income": {"type": "number", "description": "Net profit, in dollars for the year."},
        "unemployment_compensation": _amount(),
        "taxable_interest_income": _amount(),
        "tax_exempt_interest_income": _amount(),
        "qualified_dividend_income": _amount(),
        "non_qualified_dividend_income": _amount(),
        "taxable_private_pension_income": _amount(
            "Taxable part of pensions and annuities, not of an IRA. If that part is unknown, call with several values from 0 to the total "
            "paid. Disability pay from before the employer's minimum retirement age goes in disability_benefits instead."),
        "taxable_public_pension_income": _amount("Taxable part of a pension from a government employer. Otherwise the same."),
        "disability_benefits": _amount("Taxable disability retirement pay from an employer's plan, kept out of the pension fields."),
        "disability_benefits_before_minimum_retirement_age": _amount(
            "The part of disability_benefits paid before the employer's minimum retirement age: earned income for the EITC. Enter the "
            "amount in disability_benefits too; alone it has no effect."),
        "gambling_winnings": _amount("Winnings in full, lotteries too; losses are not subtracted from adjusted gross income. A gambling "
                                     "business is self_employment_income."),
        "is_tax_unit_head": _bool("The filer."),
        "is_tax_unit_spouse": _bool("The filer's spouse on a joint return."),
        "is_tax_unit_dependent": _bool("Set true for each child or other dependent: without it, a member aged 18 or "
                                       "older can be read as the filer's spouse."),
        "is_full_time_student": _bool("Default false."),
        "is_permanently_and_totally_disabled": _bool("Default false."),
        "ssn_card_type": {**_enum(("CITIZEN", "NON_CITIZEN_VALID_EAD", "OTHER_NON_CITIZEN", "NONE")),
                          "description": "Default CITIZEN. The first two count as an SSN valid for the EITC."},
        "eitc_child_lived_with_taxpayer_more_than_half_year": _bool("On the child. Default true."),
        "is_separated": _bool("Married but living apart from the spouse. Default false."),
        "is_surviving_spouse": _bool("Default false."),
        "claimed_as_dependent_on_another_return": _bool("Default false."),
    },
    required=("id", "age"),
    description="One person. Any other PolicyEngine person input may be added under its own name.",
    extra=True,
)
_GROUPS = {
    "tax_units": _obj(
        {
            "members": _MEMBERS,
            "filing_status": {**_enum(("SINGLE", "JOINT", "SEPARATE", "HEAD_OF_HOUSEHOLD", "SURVIVING_SPOUSE")),
                              "description": "Leave out to have PolicyEngine work it out."},
            "eitc_spouses_lived_apart_last_six_months": _bool("Default false."),
            "eitc_legal_separation_and_apart_at_year_end": _bool("Default false."),
        },
        required=("members",), extra=True,
        description="One tax return: the filer, the spouse on a joint return, and the children claimed on it.",
    ),
    "marital_units": _obj({"members": _MEMBERS}, required=("members",), extra=True,
                          description="A married couple living together, or one unmarried person."),
    "families": _obj({"members": _MEMBERS}, required=("members",), extra=True),
    "households": _obj({"members": _MEMBERS, "state_name": {"type": "string", "description": "Two-letter state code."}},
                       required=("members",), extra=True, description="People living together."),
    "spm_units": _obj({"members": _MEMBERS}, required=("members",), extra=True),
}
SITUATION_SCHEMA = _obj(
    {"people": _arr(_PERSON, minItems=1), **{k: _arr(v) for k, v in _GROUPS.items()}},
    required=("people", "tax_units"),
    description="PolicyEngine Situation. Enter a fact only if the question states it; otherwise leave it out or treat it as unknown. Values are for the year given. A standard Situation dict, keyed by id and "
                "year, is accepted too.",
)
YEAR_SCHEMA = {"type": "integer", "description": "Tax year."}
VARIABLES_SCHEMA = {
    "anyOf": [_arr({"type": "string"}), {"type": "null"}],
    "description": f"PolicyEngine variables to return. Default: {', '.join(DEFAULT_VARIABLES)}.",
}
# PolicyEngine adds these up from their parts and does not count an amount entered as the total: {total: its taxable parts}.
_TOTALS = {
    "pension_income": ("taxable_private_pension_income", "taxable_public_pension_income", "taxable_pension_income"),
    "private_pension_income": ("taxable_private_pension_income", "taxable_pension_income"),
    "public_pension_income": ("taxable_public_pension_income", "taxable_pension_income"),
    "interest_income": ("taxable_interest_income", "tax_exempt_interest_income"),
    "retirement_distributions": ("taxable_ira_distributions", "taxable_retirement_distributions"),
}
_DISABILITY, _BEFORE_MINIMUM_AGE = "disability_benefits", "disability_benefits_before_minimum_retirement_age"
_PLURAL = {"person": "people", "tax_unit": "tax_units", "marital_unit": "marital_units", "family": "families",
           "household": "households", "spm_unit": "spm_units"}


class _SituationChecker(_Checker):
    """Checks a Situation in either form against SITUATION_SCHEMA and PolicyEngine's own variable names."""

    def __init__(self, situation, year, variables):
        self.errors = []
        self.year = year
        self.variables = variables
        self.entries = {
            kind: list(self._entries(kind, situation[kind])) for kind in ("people", *_GROUPS) if kind in situation
        } if isinstance(situation, dict) else {}
        self.ids = list(dict.fromkeys(e["id"] for _, _, e in self.entries.get("people", [])
                                      if isinstance(e, dict) and isinstance(e.get("id"), str) and e["id"]))
        self.situation = situation

    def _entries(self, kind, value):
        """(path, id in the standard form or None, entry with plain values) for each entry of one kind."""
        items = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
        for key, entry in items:
            name = key if isinstance(value, dict) else None
            if isinstance(entry, dict):
                entry = {k: self._plain(v) for k, v in entry.items()}
                if name is not None and kind == "people":
                    entry = {"id": name, **entry}
            yield f"situation.{kind}[{key}]" if name is None else f"situation.{kind}.{name}", name, entry

    def _plain(self, value):
        if isinstance(value, dict) and value:
            return value.get(self.year, value.get(str(self.year), list(value.values())[-1]))
        return value

    def walk(self, node, value, path):
        if value is None:
            yield path, "null is not a value PolicyEngine accepts; if the fact is unknown, call once per possible value"
        else:
            yield from super().walk(node, value, path)

    def check(self):
        shape = {"people": [{"id": i, "age": "<whole number>"} for i in self.ids or ["<id>"]],
                 "tax_units": [{"members": self.ids or ["<id>"]}]}
        if self.situation is None:
            self.errors.append(missing_argument("situation", "year", shape))
            return
        if not isinstance(self.situation, dict) or "people" not in self.situation:
            self.add("situation", f"expected an object with people, got {json.dumps(self.situation)}", shape)
            return
        for kind, value in self.situation.items():
            if kind in ARGUMENTS:
                self.add(f"situation.{kind}", f"{kind!r} is a separate argument, beside situation, not a field in it", {kind: value})
            elif kind not in SITUATION_SCHEMA["properties"]:
                self.add(f"situation.{kind}", f"unknown group; use one of: {', '.join(SITUATION_SCHEMA['properties'])}",
                         {k: "<unchanged>" for k in self.situation if k in SITUATION_SCHEMA["properties"]})
            elif not isinstance(value, (list, dict)) or (kind == "people" and value == []):
                self.add(f"situation.{kind}", f"expected a non-empty list, got {json.dumps(value)}",
                         {kind: shape.get(kind) or [{"members": self.ids or ["<id>"]}]})
        for kind, entries in self.entries.items():
            node = SITUATION_SCHEMA["properties"][kind]["items"]
            for path, name, entry in entries:
                self._check_entry(kind, node, path, name, entry)
        self._check_repeats()

    def _check_entry(self, kind, node, path, name, entry):
        found = list(self.walk(node, entry, path))
        unknown = [k for k in entry if k not in node["properties"]] if isinstance(entry, dict) else []
        bad = [(k, self.name_error(k, kind)) for k in unknown]
        bad = [(k, reason) for k, reason in bad if reason]
        found += [(f"{path}.{k}", reason) for k, reason in bad]
        if not found:
            return
        example = self.fix(node, entry, self._used(node, entry))
        for k, _ in bad:
            example.pop(k, None)
        if name is not None:
            example = {name: {k: v for k, v in example.items() if k != "id"}}
        for where, reason in found:
            self.add(where, reason, example)

    def _check_repeats(self):
        names = [e["id"] for _, _, e in self.entries["people"] if isinstance(e, dict) and "id" in e]
        for i in self.ids:
            if names.count(i) > 1:
                self.add("situation.people", f"id {i!r} is used more than once", [{"id": "<unique id>"}])
        for kind in _GROUPS:
            units = [[m for m in e["members"] if m in self.ids] for _, _, e in self.entries.get(kind, [])
                     if isinstance(e, dict) and isinstance(e.get("members"), list)]
            for i in self.ids:
                if sum(u.count(i) for u in units) > 1:
                    self.add(f"situation.{kind}",
                             f"{i} is listed more than once in {kind}; PolicyEngine puts each person in exactly one and "
                             f"does not decide between two. Add {i} to one of them; to compare, call once per choice",
                             [{"members": [m for m in u if m != i]} for u in units])

    def name_error(self, name, kind=None):
        """Why PolicyEngine cannot use this variable name here, or None."""
        known = self.variables()
        if name not in known:
            described = SITUATION_SCHEMA["properties"].get(kind, {}).get("items", {}).get("properties", {})
            stems = {w[:6] for w in name.lower().split("_") if len(w) > 5 and w != "income"}  # "annuity" finds the field described with "annuities"
            near = [f for f, node in described.items() if any(s in f"{f} {node.get('description', '')}".lower() for s in stems)]
            near = list(dict.fromkeys([*near[:4], *difflib.get_close_matches(name, known, 3)]))
            return f"PolicyEngine has no variable {name!r}" + (f"; similar names: {', '.join(near)}" if near else "")
        owner = _PLURAL[known[name].entity.key]
        return f"{name!r} belongs on {owner}, not {kind}" if kind and owner != kind else None

    def notes(self):
        if "tax_units" not in self.entries:
            return []
        placed = {m for _, _, e in self.entries["tax_units"] for m in e["members"]}
        return [f"{i} is in none of the tax_units given, so PolicyEngine puts {i} on a return of their own."
                for i in self.ids if i not in placed]

    def not_counted(self):
        """A sentence for each amount that PolicyEngine leaves out of the credit without saying so."""
        out = []
        for _, _, entry in self.entries["people"]:
            def amount(name):
                value = entry.get(name)  # noqa: B023 - used only within this turn of the loop
                return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0

            out += [f"{total} of {entry['id']} is not counted when entered as a total. Enter its taxable part as {parts[0]}; if that part is "
                    "unknown, call with several values from 0 to the total."
                    for total, parts in _TOTALS.items() if amount(total) and not any(p in entry for p in parts)]
            if amount(_BEFORE_MINIMUM_AGE) > amount(_DISABILITY):
                out.append(f"{_BEFORE_MINIMUM_AGE} of {entry['id']} counts only up to {_DISABILITY}. Enter the amount in both.")
        return out

    def standard(self):
        """The standard Situation: keyed by id, each plain value under the year."""
        out = {}
        for kind, value in self.situation.items():
            keyed = value if isinstance(value, dict) else {
                e["id"] if kind == "people" else f"{kind}_{n}": {k: v for k, v in e.items() if k != "id"}
                for n, e in enumerate(value, 1)}
            out[kind] = {key: {k: v if isinstance(v, dict) or k == "members" else {self.year: v} for k, v in e.items()}
                         for key, e in keyed.items()}
        return out


def _no_result(status, year, errors, **extra):
    statement = NO_RESULT + (FIX_INPUT if status == "input_error" else "")
    return {"status": status, "year": year, **extra, "refusals": [*errors, {"reason": statement}]}


def _to_jsonable(value: Any) -> Any:
    if hasattr(value, "decode_to_str"):
        return [str(x) for x in value.decode_to_str()]
    if hasattr(value, "tolist"):
        return value.tolist()
    return value


def calculate(
    situation: dict[str, Any] | None = None,
    year: int | None = None,
    variables: list[str] | None = None,
) -> dict[str, Any]:
    """Check the inputs, then run a standard PolicyEngine Simulation on the Situation for one year."""
    try:
        from policyengine_us import Simulation  # noqa: PLC0415

        checker = _SituationChecker(situation, year, lambda: Simulation.default_tax_benefit_system_instance.variables)
        checker.check()
        if year is None:
            checker.errors.append(missing_argument("year", "situation", "<tax year, such as 2025>"))
        elif isinstance(year, bool) or not isinstance(year, int):
            checker.add("year", f"expected a whole number, got {json.dumps(year)}", "<year>")
        if variables is not None and not isinstance(variables, list):
            checker.add("variables", f"expected a list, got {json.dumps(variables)}", list(DEFAULT_VARIABLES))
        else:
            wrong = {i: reason for i, v in enumerate(variables or [])
                     if (reason := checker.name_error(v) if isinstance(v, str) else f"expected text, got {json.dumps(v)}")}
            for i, reason in wrong.items():
                checker.add(f"variables[{i}]", reason,
                            [v for n, v in enumerate(variables) if n not in wrong] or list(DEFAULT_VARIABLES))
        if checker.errors:
            return _no_result("input_error", year, checker.errors)

        pe_us_ver = importlib.metadata.version("policyengine-us")
        pe_core_ver = importlib.metadata.version("policyengine-core")
        vars_to_calc = list(variables) if variables else list(DEFAULT_VARIABLES)

        sim = Simulation(situation=checker.standard())
        results: dict[str, Any] = {}
        for var in vars_to_calc:
            results[var] = _to_jsonable(sim.calculate(var, year))
    except Exception as exc:  # noqa: BLE001 - return clean error JSON instead of UnexpectedToolError
        return _no_result("error", year, [], error=f"{type(exc).__name__}: {exc}")

    notes, not_counted = checker.notes(), checker.not_counted()
    return {
        **({"not_final": "This result is not final: it leaves out an amount. " + " ".join(not_counted) + " Then call calculate again."}
           if not_counted else {}),
        "status": "calculated",
        "policyengine_us_version": pe_us_ver,
        "policyengine_core_version": pe_core_ver,
        "year": year,
        "results": results,
        **({"notes": notes} if notes else {}),
    }


def _self_test() -> None:
    out = calculate(
        situation={
            "people": {
                "you": {"age": {2025: 30}, "employment_income": {2025: 10000}},
                "kid": {"age": {2025: 5}},
            },
            "tax_units": {"tu": {"members": ["you", "kid"]}},
            "families": {"f": {"members": ["you", "kid"]}},
            "marital_units": {"m1": {"members": ["you"]}, "m2": {"members": ["kid"]}},
            "households": {"h": {"members": ["you", "kid"], "state_name": {2025: "TX"}}},
        },
        year=2025,
    )
    assert out["policyengine_us_version"] == "2.239.12", out
    assert out["results"]["eitc"] == [3400.0], out
    print(json.dumps(out, indent=2))


def main() -> None:
    if "--self-test" in sys.argv[1:]:
        _self_test()
        return

    try:
        from mcp.server.mcpserver import MCPServer  # noqa: PLC0415
    except ImportError as exc:
        raise SystemExit(
            "mcp is not installed in this environment. Install mcp==2.4.0 into "
            ".venv-policyengine/ before running eval/pe_mcp_server.py over stdio."
        ) from exc

    server = MCPServer(
        name="policyengine-baseline-wrapper",
        version=importlib.metadata.version("policyengine-us"),
        instructions=(
            "Thin wrapper over policyengine-us accepting standard PolicyEngine "
            "Situation dicts. Eval-only baseline (AGPL-3.0)."
        ),
    )

    @server.tool(name="calculate")
    def calculate_tool(
        situation: Annotated[Any, WithJsonSchema(SITUATION_SCHEMA)] = None,
        year: Annotated[Any, WithJsonSchema(YEAR_SCHEMA)] = None,
        variables: Annotated[Any, WithJsonSchema(VARIABLES_SCHEMA)] = None,
    ) -> dict[str, Any]:
        """Calculate federal tax/benefit variables using policyengine-us.

        1. List everyone in "people" with their age and income.
        2. Give one entry in "tax_units" per tax return, listing the filer, the spouse
           on a joint return, and the children claimed on it:
             {"members": ["<filer_id>", "<child_id>"]}
           Set "is_tax_unit_dependent": true on each child or other dependent.
        3. List a married couple living together as one entry in "marital_units", and
           the people who share a home as one entry in "households".
        4. Enter a fact only if the question states it; otherwise leave it out or treat it
           as unknown (see below). Never fill in a guess.
        A standard PolicyEngine Situation dict is accepted too.

        Known limits:
        - The credit comes from the statutory formula, not rounded. The IRS EIC Table,
          which returns use, can differ from it by a few dollars.
        - Each person is on one return. It does not decide who may claim a child whom
          several people could claim: call once per possible claimant to compare.
        - It does not ask for missing facts: what you leave out gets PolicyEngine's
          default. For an unknown fact, call once per possible value. For an unknown
          amount, call with several values across what it could be: the credit can be
          lowest or highest somewhere in between.
        - It does not count months or nights lived together: use
          eitc_child_lived_with_taxpayer_more_than_half_year.

        Read "status" first. "calculated": use the amounts as returned, unless "not_final"
        says that an amount was left out; then correct the input and call again.
        "input_error": nothing was calculated; every error has its path and a corrected
        example in refusals; fix them all and call again. "error": PolicyEngine failed;
        nothing was calculated. Without a calculated result, state no credit from memory.
        """
        return calculate(situation=situation, year=year, variables=variables)

    advertise_required(server, ("situation", "year"))
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
