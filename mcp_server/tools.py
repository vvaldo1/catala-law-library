"""Pure-stdlib MCP tool handlers wrapping the public law entry points.

Reaches laws/ only through evaluate_definitions and evaluate_eitc. Never
imports the mcp SDK or PolicyEngine so standard unittest runs on system Python.
"""

from __future__ import annotations

import copy
import json
import re

from laws import COVERAGE, RULES_VERSION
from laws.federal.definitions import evaluate_definitions
from laws.federal.eitc import evaluate_eitc, no_credit_from
from laws.household import DISABILITY_PENSION, INCOME_TYPES, HouseholdError

from . import unstated
from .input_check import FIX_INPUT, NO_RESULT, household_errors, missing_argument, unknown_fact_example

LAST_VERIFIED_DATE = "2026-12-20"
NOT_LEGAL_ADVICE_NOTICE = (
    "This result is produced by automated statutory rules for informational purposes "
    "only and is not legal or tax advice."
)

_SUPPORTED_PROGRAMS = ("definitions", "eitc")

_REV_PROC_EITC = {
    2025: "Rev. Proc. 2024-40 § 2.06",
    2026: "Rev. Proc. 2025-32 § 4.06",
}

_BOOL_PERSON_FIELDS = {
    "valid_ssn": "26 U.S.C. § 32(c)(1)(E), § 32(c)(3)(D), § 32(m)",
    "full_time_student": "26 U.S.C. § 152(c)(3)(A)(ii), (f)(2)",
    "permanently_and_totally_disabled": "26 U.S.C. § 152(c)(3)(B)",
    "us_citizen_or_national": "26 U.S.C. § 152(b)(3)(A)",
    "us_resident": "26 U.S.C. § 152(b)(3)(A)",
    "nonresident_alien": "26 U.S.C. § 32(c)(1)(D)",
    "claims_foreign_earned_income_exclusion": "26 U.S.C. § 32(c)(1)(C)",
}

_BOOL_MARITAL_FIELDS = {
    "lived_apart_from_spouse_last_6_months": "26 U.S.C. § 32(d)(2)(B)(iii)(I)",
    "same_household_as_spouse_at_year_end": "26 U.S.C. § 32(d)(2)(B)(iii)(II)",
}

_PENSION_FIELDS = ("taxable_pension", DISABILITY_PENSION)

_BOOL_RETURN_FIELDS = {
    "form_8862_attached": "26 U.S.C. § 32(k)(2)",
}

_DEFINITIONS_FACTS = [
    {"fact": "people[].id", "required": True, "legal_test": "Household schema",
     "description": "Unique identifier for each person (no '.' and not a reserved party name)."},
    {"fact": "people[].birth_date | people[].age_at_end_of_year", "required": True,
     "legal_test": "26 U.S.C. § 152(c)(3), § 32(c)(1)(A)(ii)(II)",
     "description": "Exactly one of YYYY-MM-DD birth date or completed age at year end."},
    {"fact": "people[].died_on", "required": False, "default": None,
     "legal_test": "26 U.S.C. § 152(c)(1)(B), § 2(a)",
     "description": "Date of death if the person died during the tax year."},
    {"fact": "people[].full_time_student", "required": False, "default": False,
     "legal_test": "26 U.S.C. § 152(c)(3)(A)(ii), (f)(2)",
     "description": "Whether the person was a full-time student for at least 5 months."},
    {"fact": "people[].permanently_and_totally_disabled", "required": False, "default": False,
     "legal_test": "26 U.S.C. § 152(c)(3)(B)",
     "description": "Agency/medical status accepted as input, never decided here."},
    {"fact": "people[].us_citizen_or_national / us_resident / resident_of_canada_or_mexico",
     "required": False, "default": "True / True / False",
     "legal_test": "26 U.S.C. § 152(b)(3)(A)",
     "description": "Citizenship and residency status of potential dependents."},
    {"fact": "people[].income", "required": False, "default": {},
     "legal_test": "26 U.S.C. § 152(d)(1)(B), § 61, § 62",
     "description": f"Income by type (Release 1: {', '.join(INCOME_TYPES)})."},
    {"fact": "people[].total_pension", "required": False, "default": None,
     "legal_test": "26 U.S.C. § 72(b), § 402(a)",
     "description": "All pension and annuity payments, when the taxable part (income.taxable_pension) is not known; it is then a missing fact."},
    {"fact": "people[].self_employment_gross_income", "required": False, "default": "income.self_employment",
     "legal_test": "26 U.S.C. § 152(d)(1)(B)",
     "description": "Gross business income for gross income rules."},
    {"fact": "people[].social_security_wages", "required": False, "default": "income.wages",
     "legal_test": "26 U.S.C. § 1402(b)",
     "description": "W-2 box 3 Social Security wages used to cap self-employment Social Security tax."},
    {"fact": "people[].agi", "required": False, "default": "derived from income",
     "legal_test": "26 U.S.C. § 152(c)(4)(B)(ii), (c)(4)(C)",
     "description": "Stated AGI (joint AGI on the filer holding the return)."},
    {"fact": "people[].support_received", "required": False, "default": None,
     "legal_test": "26 U.S.C. § 152(c)(1)(D), § 152(d)(1)(C)",
     "description": "Itemized support amounts and providers ('self' for own funds)."},
    {"fact": "people[].marital.*", "required": False, "default": "unmarried",
     "legal_test": "26 U.S.C. § 7703, § 2(a)-(b), § 152(c)(1)(C)",
     "description": "Marital status, spouse id, legal separation decree, living apart last 6 months, spouse death date."},
    {"fact": "people[].tax_return.*", "required": False, "default": "does not file",
     "legal_test": "26 U.S.C. § 152(b)(2), § 152(c)(4), § 2",
     "description": "Filing flags, joint_with spouse id, and claims_as_qualifying_child (omitting means unknown)."},
    {"fact": "relationships[]", "required": False, "default": [],
     "legal_test": "26 U.S.C. § 152(c)(2), § 152(d)(2)",
     "description": "Directed relationship edges ({person, is, of, placed_by_authorized_agency})."},
    {"fact": "living_together[].months", "required": True,
     "legal_test": "26 U.S.C. § 152(c)(1)(B)",
     "description": "Months (0-12) two people shared a principal place of abode during the tax year."},
    {"fact": "living_together[].nights", "required": False, "default": None,
     "legal_test": "26 U.S.C. § 152(c)(4)(B)(i); Treas. Reg. § 1.152-4(d)",
     "description": "Nights the child slept with each parent; required when two parents compete with equal months."},
    {"fact": "living_together[].months_in_united_states", "required": False, "default": "months",
     "legal_test": "26 U.S.C. § 32(c)(3)(C)",
     "description": "Months the shared home was in the United States."},
    {"fact": "homes[].upkeep_paid_by", "required": False, "default": {},
     "legal_test": "26 U.S.C. § 2(a)-(b)",
     "description": "Cost of keeping up each home and amounts paid by each person or party."},
    {"fact": "custody[]", "required": False, "default": [],
     "legal_test": "26 U.S.C. § 152(e); Treas. Reg. § 1.152-4",
     "description": "Divorced/separated parent custody facts, night blocks, and Form 8332 release."},
]

_EITC_EXTRA_FACTS = [
    {"fact": "people[].valid_ssn", "required": False, "default": True,
     "legal_test": "26 U.S.C. § 32(c)(1)(E), (c)(3)(D), (m)",
     "description": "SSN valid for employment for EITC purposes (pass null or unknown_facts to branch)."},
    {"fact": "people[].nonresident_alien", "required": False, "default": False,
     "legal_test": "26 U.S.C. § 32(c)(1)(D)",
     "description": "Whether the person was a nonresident alien during any part of the year."},
    {"fact": "people[].claims_foreign_earned_income_exclusion", "required": False, "default": False,
     "legal_test": "26 U.S.C. § 32(c)(1)(C)",
     "description": "Whether the filer or spouse files Form 2555."},
    {"fact": "people[].months_main_home_in_united_states", "required": False, "default": 12,
     "legal_test": "26 U.S.C. § 32(c)(1)(A)(ii)(I)",
     "description": "Months the filer's (and spouse's on joint return) main home was in the US."},
    {"fact": "people[].marital.lived_apart_from_spouse_last_6_months / written_separation_agreement / same_household_as_spouse_at_year_end",
     "required": False, "default": "False / False / None",
     "legal_test": "26 U.S.C. § 32(d)(2)",
     "description": "Separated-spouse exception allowing a married filer not filing jointly to claim EITC."},
    {"fact": "people[].tax_return.form_8862_attached", "required": False, "default": None,
     "legal_test": "26 U.S.C. § 32(k)(2)",
     "description": "Whether Form 8862 is attached when required after a prior disallowance."},
    {"fact": "people[].agency_determinations.eitc_disallowance / form_8862_required",
     "required": False, "default": {},
     "legal_test": "26 U.S.C. § 32(k)",
     "description": "IRS ban years and Form 8862 requirement years accepted as agency inputs."},
]


def _is_federal(state: str | None) -> bool:
    return state is None or state.strip().lower() in ("", "federal", "us", "usa")


def _base_response(period: int | None, refusals: list[dict] | None = None) -> dict:
    return {
        "period": period,
        "rules_version": RULES_VERSION,
        "coverage": {k: list(v) for k, v in COVERAGE.items()},
        "last_verified": LAST_VERIFIED_DATE,
        "refusals": list(refusals or []),
        "notice": NOT_LEGAL_ADVICE_NOTICE,
    }


def coverage() -> dict:
    """Return covered programs, jurisdictions, periods, rules version, and verification dates."""
    return {
        "rules_version": RULES_VERSION,
        "jurisdiction": "federal",
        "states": [],
        "programs": {
            "definitions": {
                "jurisdiction": "federal",
                "periods": list(COVERAGE["definitions"]),
                "statutes": ["26 U.S.C. § 2", "26 U.S.C. § 152", "Treas. Reg. § 1.152-4"],
                "last_verified": LAST_VERIFIED_DATE,
                "dependencies": {"self_employment_tax": list(COVERAGE["payroll"])},
                "notes": (
                    "Qualifying child with tie-breakers, custodial parent, qualifying relative, "
                    "dependent, and filing status including Head of Household and Qualifying Surviving Spouse."
                ),
            },
            "eitc": {
                "jurisdiction": "federal",
                "periods": list(COVERAGE["eitc"]),
                "statutes": [
                    "26 U.S.C. § 32",
                    "26 U.S.C. § 1401",
                    "26 U.S.C. § 1402",
                    "26 U.S.C. § 164(f)",
                    "26 U.S.C. § 61",
                    "26 U.S.C. § 62",
                    "26 U.S.C. § 72",
                    "26 U.S.C. § 165(d)",
                    "26 U.S.C. § 402(a)",
                ],
                "income_types": list(INCOME_TYPES),
                "last_verified": LAST_VERIFIED_DATE,
                "dependencies": {"self_employment_tax": list(COVERAGE["payroll"])},
                "notes": (
                    "Federal Earned Income Tax Credit matched to IRS EIC Tables (2025 and 2026). "
                    "Income types outside the listed set are refused with the reason."
                ),
            },
        },
        "not_covered": (
            "Release 2 (tax core, CTC, full payroll taxes, tax years 2023-2024) and Release 3 "
            "(state income taxes and benefit programs) are not yet covered."
        ),
        "notice": NOT_LEGAL_ADVICE_NOTICE,
    }


def required_facts(program: str, period: int, state: str | None = None) -> dict:
    """Return the facts needed for a program and period, with the legal test each feeds."""
    out = {
        "program": program,
        "state": state or "federal",
        **_base_response(period),
    }
    if not _is_federal(state):
        out["refusals"].append({
            "reason": f"state {state!r} is not covered in Release 1; only federal rules are available"
        })
        return out
    if program not in _SUPPORTED_PROGRAMS:
        out["refusals"].append({
            "reason": f"program {program!r} is not supported; supported programs are {', '.join(_SUPPORTED_PROGRAMS)}"
        })
        return out
    if isinstance(period, bool) or not isinstance(period, int) or period not in COVERAGE[program]:
        years = ", ".join(map(str, COVERAGE[program]))
        out["refusals"].append({
            "reason": f"tax year {period!r} is outside the years {program} covers ({years}) "
                      f"in rules version {RULES_VERSION}"
        })
        return out
    facts = list(_DEFINITIONS_FACTS)
    if program == "eitc":
        facts.extend(_EITC_EXTRA_FACTS)
        out["supported_income_types"] = list(INCOME_TYPES)
    out["facts"] = facts
    return out


def _find_person(hh: dict, pid: str) -> dict | None:
    return next((p for p in hh.get("people", []) if isinstance(p, dict) and p.get("id") == pid), None)


def _find_living(hh: dict, a: str, b: str) -> dict | None:
    target = {a, b}
    for t in hh.get("living_together", []):
        if isinstance(t, dict) and isinstance(t.get("people"), list) and set(t["people"]) == target:
            return t
    return None


def _ensure_living(hh: dict, a: str, b: str) -> dict:
    entry = _find_living(hh, a, b)
    if entry is None:
        entry = {"people": [a, b], "months": 0}
        hh.setdefault("living_together", []).append(entry)
    return entry


_TIE_NIGHTS = 183  # stand-in for the other claimant's unstated nights; only more, equal or fewer matters


def _no_result(out: dict, status: str) -> dict:
    """Close a response that holds no result: say so, and for input errors ask for a corrected call."""
    out["status"] = status
    out["refusals"].append({"reason": NO_RESULT + (FIX_INPUT if status == "input_error" else "")})
    return out


def _unknown_fact_errors(unknown_facts: list | None, ids: list[str]) -> list[dict]:
    if unknown_facts is not None and not isinstance(unknown_facts, list):
        return [{"path": "unknown_facts", "reason": f"unknown_facts: expected a list, got {json.dumps(unknown_facts)}",
                 "example": unknown_fact_example(unknown_facts, ids)}]
    errors = []
    for i, fact in enumerate(unknown_facts or []):
        for refusal in _extract_unknowns({"people": [{"id": pid} for pid in ids]}, [fact])[1]:
            errors.append({"path": f"unknown_facts[{i}]", "reason": refusal["reason"],
                           "example": unknown_fact_example(fact, ids)})
    return errors


def _no_tax_return_error(ids: list[str]) -> dict:
    return {
        "path": "household.people",
        "reason": (
            "at least one person in household.people must include a tax_return "
            "to calculate EITC; minimal shape: "
            'tax_return: {"files": true, "claims_as_qualifying_child": []} '
            "(list claimed child ids, or [] if none; omit tax_return on a joint spouse)"
        ),
        "example": {"id": ids[0] if len(ids) == 1 else f"<one of: {', '.join(ids)}>",
                    "tax_return": {"claims_as_qualifying_child": "<list of ids; [] if none>"}},
    }


def _unstated_child_facts(hh: dict) -> list[dict]:
    """Claimed children the caller gave no relationship or shared home for: the law code reads both as none."""
    related = {(r["person"], r["of"]) for r in hh.get("relationships", [])}
    notes = []
    for i, p in enumerate(hh["people"]):
        tax_return = p.get("tax_return") or {}
        filers = [f for f in (p["id"], tax_return.get("joint_with")) if f]
        for child in tax_return.get("claims_as_qualifying_child") or []:
            absent = []
            if not any((child, f) in related for f in filers):
                absent.append({"relationships": {"person": child, "is": "<relationship>", "of": p["id"]}})
            if not any(_find_living(hh, child, f) for f in filers):
                absent.append({"living_together": {"people": [p["id"], child], "months": "<whole number>"}})
            if absent:
                notes.append({
                    "household": absent,
                    "note": f"{p['id']} claims {child}, but these entries were not given, so they count as none. "
                            "If the user stated them, add them and call calculate again.",
                })
    return notes


def _unlisted_spouse_gaps(hh: dict, period: int, nights_open: set[str]) -> list[unstated.Gap]:
    """Values for the time a joint spouse, not listed in living_together, lived with someone the other lived with.

    On a joint return either spouse's time counts (26 U.S.C. § 152(c)(1)(B), § 32(c)(3)(C)), so leaving it out is
    not the same as none. nights_open: children whose tie is already branched on missing nights.
    """
    found = []
    filers = {p["id"]: p["tax_return"].get("joint_with") for p in hh["people"] if p.get("tax_return")}
    for unit, spouse in filers.items():
        for other in hh["people"] if spouse else []:
            child = other["id"]
            unlisted = [m for m in (unit, spouse) if not _find_living(hh, m, child)]
            if child in (unit, spouse) or len(unlisted) != 1 or child in nights_open:
                continue
            who = unlisted[0]
            listed = _find_living(hh, unit if who == spouse else spouse, child)
            rivals = [_find_living(hh, u, child) for u, s in filers.items() if u != unit and _find_living(hh, u, child)]
            fact = f"{who}.living_together.{child}"
            specs = []

            def add(facts, who=who, child=child, listed=listed, rivals=rivals, fact=fact):
                def mutate(h):
                    h.setdefault("living_together", []).append({"people": [who, child], **facts})
                    for t in rivals and [listed, *rivals]:
                        _find_living(h, *t["people"]).setdefault("nights", _TIE_NIGHTS if t is not listed else 0)
                specs.append(({f"{fact}.{k}": v for k, v in facts.items()}, mutate))

            nights = sorted({n for t in rivals for x in (t.get("nights", _TIE_NIGHTS),) for n in (x - 1, x, x + 1)
                             if 0 <= n <= 366}, reverse=True)
            if other.get("age_at_end_of_year") == 0 or any(
                    str(other.get(k)).startswith(str(period)) for k in ("birth_date", "died_on")):
                add({"months": listed["months"], "all_of_time_alive": True})  # Pub. 501 (2025), p. 13
            for months in (12, 7, 6):  # § 152(d)(2)(H): all year; § 152(c)(1)(B): over half; neither
                for n in nights or [None]:
                    add({"months": months} if n is None else {"months": months, "nights": n})
            found.append(unstated.Gap(
                f"{fact}.months", "26 U.S.C. § 152(c)(1)(B), § 32(c)(3)(C)" + (", § 152(c)(4)(B)(i)" if rivals else ""), specs,
                {"living_together": [{"people": [who, child], "months": "<whole number>",
                                      **({"nights": "<whole number>"} if rivals else {})}]}))
    return found


def _unlisted_spouse_facts(gaps: list[unstated.Gap], hh: dict, req_programs: list[str], period: int) -> list[dict]:
    """One entry per spouse gap, each branched on its own."""
    entries = []
    for gap in gaps:
        entry = _branch_entry(gap.fact, gap.legal_test, hh, req_programs, period, gap.values)
        outcomes: dict[str, dict] = {}
        for b in entry["branches"]:
            outcomes.setdefault(json.dumps(b["result"], sort_keys=True), b)
        entry["branches"], entry["changes_answer"] = list(outcomes.values()), len(outcomes) > 1
        example = gap.example["living_together"]
        who, child = example[0]["people"]
        entry["how_to_supply"] = {
            "path": "household.living_together",
            "note": f"{who} files jointly, and either spouse's time with {child} counts. If the user stated it, add "
                    "it and call calculate again; otherwise give every branch.",
            "example": example,
        }
        entries.append(entry)
    return entries


def _returns_without_income(hh: dict, gaps_open: bool, outcome) -> list[tuple[dict, list[dict]]]:
    """Returns on which a spouse, or nobody, has an income entry, when some income would change the answer."""
    found = []
    for p in hh["people"]:
        members = [_find_person(hh, m) for m in (p["id"], (p.get("tax_return") or {}).get("joint_with")) if m]
        without = [m["id"] for m in members if "income" not in m]
        if p.get("tax_return") is None or not without:
            continue
        who, partial = without[0], len(without) < len(members)
        results = []
        for wages in (0, *unstated._PROBE_WAGES):
            h = copy.deepcopy(hh)
            _find_person(h, who)["income"] = {"wages": wages}
            results.append({"result": outcome(h)[0]})
        if gaps_open or any(r != results[0] for r in results):
            found.append(({
                "fact": f"{who}.income", "legal_test": "26 U.S.C. § 32(a)(1), (c)(2)", "changes_answer": True, "branches": [],
                "note": f"No income was given for {who}, who files jointly, and either spouse's counts. Add it and call calculate "
                        "again. If there was none, or the question gives the couple's combined wages, leave those on the other "
                        f'spouse and give {who} "income": {{}}. Put self-employment income on the person who earned it; if the '
                        "question does not say who, ask."
                if partial else
                        "No income was given for this return, and the answer depends on the amounts. Add them and call "
                        'calculate again; if the user said there was none, give "income": {}.',
                "how_to_supply": {"example": [{"people": [{"id": who, "income": {"wages": "<amount>"}}]}]},
            }, results))
    return found


def _unsupported_unknown(raw_fact: str) -> str:
    fields = ", ".join([*_BOOL_PERSON_FIELDS, "months_main_home_in_united_states"])
    return (
        f"unsupported unknown_facts entry {raw_fact!r}; expected \"<person_id>.<field>\" with field one of {fields}; "
        f"\"<person_id>.marital.<field>\" ({', '.join(_BOOL_MARITAL_FIELDS)}); "
        f"\"<person_id>.income.<field>\" ({', '.join(_PENSION_FIELDS)}); "
        f"\"<person_id>.tax_return.<field>\" ({', '.join([*_BOOL_RETURN_FIELDS, 'claims_as_qualifying_child'])}); "
        "or \"<id>.living_together.<id>.months\" / \".nights\""
    )


def _extract_unknowns(hh: dict, unknown_facts: list[str] | None) -> tuple[list[dict], list[dict]]:
    """Strip inline nulls and validate explicit unknown_facts.

    Returns (explicit_unknowns, refusals). Each entry in explicit_unknowns has:
    {"fact", "legal_test", "kind", "target", "field", "inline_placeholder", "branches"}.
    """
    unknowns: list[dict] = []
    seen: set[str] = set()
    refusals: list[dict] = []

    def add_bool(fact: str, legal_test: str, section: str | None, pid: str, field: str, placeholder: bool) -> None:
        if fact in seen:
            return
        seen.add(fact)
        unknowns.append({
            "fact": fact,
            "legal_test": legal_test,
            "kind": "person_bool",
            "section": section,
            "pid": pid,
            "field": field,
            "placeholder": placeholder,
            "values": [True, False],
        })

    def add_months(a: str, b: str) -> None:
        fact = f"{a}.living_together.{b}.months"
        alt = f"{b}.living_together.{a}.months"
        if fact in seen or alt in seen:
            return
        seen.add(fact)
        unknowns.append({
            "fact": fact,
            "legal_test": "26 U.S.C. § 152(c)(1)(B), § 32(c)(3)(C)",
            "kind": "living_months",
            "a": a,
            "b": b,
            "placeholder": 12,
            "values": [7, 6],
        })

    def unknown_pension(person: dict, field: str) -> None:
        person.setdefault("income", {}).pop(field, None)
        if field == "taxable_pension":  # with no total either, any amount is possible
            person.setdefault("total_pension", unstated._PROBE_WAGES[1])

    # 1. Inline nulls
    for p in hh.get("people", []) if isinstance(hh.get("people"), list) else []:
        if not isinstance(p, dict) or not isinstance(p.get("id"), str):
            continue
        pid = p["id"]
        for field, cite in _BOOL_PERSON_FIELDS.items():
            if field in p and p[field] is None:
                placeholder = field in ("valid_ssn", "us_citizen_or_national", "us_resident")
                p[field] = placeholder
                add_bool(f"{pid}.{field}", cite, None, pid, field, placeholder)
        if "months_main_home_in_united_states" in p and p["months_main_home_in_united_states"] is None:
            p["months_main_home_in_united_states"] = 12
            fact = f"{pid}.months_main_home_in_united_states"
            seen.add(fact)
            unknowns.append({
                "fact": fact,
                "legal_test": "26 U.S.C. § 32(c)(1)(A)(ii)(I)",
                "kind": "person_months",
                "pid": pid,
                "field": "months_main_home_in_united_states",
                "placeholder": 12,
                "values": [7, 6],
            })
        for field in _PENSION_FIELDS:
            if field in p.get("income", {}) and p["income"][field] is None:
                unknown_pension(p, field)
        marital = p.get("marital")
        if isinstance(marital, dict):
            if "lived_apart_from_spouse_last_6_months" in marital and marital["lived_apart_from_spouse_last_6_months"] is None:
                marital["lived_apart_from_spouse_last_6_months"] = False
                add_bool(
                    f"{pid}.marital.lived_apart_from_spouse_last_6_months",
                    _BOOL_MARITAL_FIELDS["lived_apart_from_spouse_last_6_months"],
                    "marital",
                    pid,
                    "lived_apart_from_spouse_last_6_months",
                    False,
                )

    for t in hh.get("living_together", []) if isinstance(hh.get("living_together"), list) else []:
        if not isinstance(t, dict) or not isinstance(t.get("people"), list) or len(t["people"]) != 2:
            continue
        a, b = t["people"]
        if not isinstance(a, str) or not isinstance(b, str):
            continue
        if t.get("months") is None:
            t["months"] = 12
            add_months(a, b)
        if "nights" in t and t["nights"] is None:
            del t["nights"]

    # 2. Explicit unknown_facts argument
    for raw_fact in unknown_facts or []:
        if not isinstance(raw_fact, str) or not raw_fact.strip():
            refusals.append({"reason": f"invalid unknown_facts entry {raw_fact!r}"})
            continue
        parts = raw_fact.strip().split(".")
        if len(parts) == 2:
            pid, field = parts
            person = _find_person(hh, pid)
            if person is None:
                refusals.append({"reason": f"unknown person {pid!r} in unknown_facts entry {raw_fact!r}"})
                continue
            if field in _BOOL_PERSON_FIELDS:
                placeholder = field in ("valid_ssn", "us_citizen_or_national", "us_resident")
                person[field] = placeholder
                add_bool(raw_fact.strip(), _BOOL_PERSON_FIELDS[field], None, pid, field, placeholder)
            elif field == "months_main_home_in_united_states":
                person[field] = 12
                if raw_fact.strip() not in seen:
                    seen.add(raw_fact.strip())
                    unknowns.append({
                        "fact": raw_fact.strip(),
                        "legal_test": "26 U.S.C. § 32(c)(1)(A)(ii)(I)",
                        "kind": "person_months",
                        "pid": pid,
                        "field": field,
                        "placeholder": 12,
                        "values": [7, 6],
                    })
            else:
                refusals.append({"reason": _unsupported_unknown(raw_fact)})
        elif len(parts) == 3 and parts[1] == "income" and parts[2] in _PENSION_FIELDS:
            person = _find_person(hh, parts[0])
            if person is None:
                refusals.append({"reason": f"unknown person {parts[0]!r} in unknown_facts entry {raw_fact!r}"})
                continue
            unknown_pension(person, parts[2])
        elif len(parts) == 3 and parts[1] in ("marital", "tax_return"):
            pid, section, field = parts
            person = _find_person(hh, pid)
            if person is None:
                refusals.append({"reason": f"unknown person {pid!r} in unknown_facts entry {raw_fact!r}"})
                continue
            sec_obj = person.setdefault(section, {})
            if section == "marital" and field in _BOOL_MARITAL_FIELDS:
                if field == "same_household_as_spouse_at_year_end":
                    sec_obj[field] = None
                else:
                    sec_obj[field] = False
                    add_bool(raw_fact.strip(), _BOOL_MARITAL_FIELDS[field], section, pid, field, False)
            elif section == "tax_return" and field in _BOOL_RETURN_FIELDS:
                sec_obj[field] = None
            elif section == "tax_return" and field == "claims_as_qualifying_child":
                sec_obj.pop(field, None)
            else:
                refusals.append({"reason": _unsupported_unknown(raw_fact)})
        elif len(parts) == 4 and parts[1] == "living_together" and parts[3] in ("months", "nights"):
            a, _, b, field = parts
            if _find_person(hh, a) is None or _find_person(hh, b) is None:
                refusals.append({"reason": f"unknown person in unknown_facts entry {raw_fact!r}"})
                continue
            if field == "months":
                entry = _ensure_living(hh, a, b)
                entry["months"] = 12
                add_months(a, b)
            else:
                entry = _find_living(hh, a, b)
                if entry is not None:
                    entry.pop("nights", None)
        else:
            refusals.append({"reason": _unsupported_unknown(raw_fact)})

    return unknowns, refusals


def _has_self_employment(hh: dict) -> bool:
    return any(p.get("income", {}).get("self_employment", 0) > 0 for p in hh.get("people", []))


def _has_investment_income(hh: dict) -> bool:
    return any(
        p.get("income", {}).get(k, 0) > 0
        for p in hh.get("people", [])
        for k in ("taxable_interest", "tax_exempt_interest", "dividends")
    )


def _income_cites(hh: dict) -> list[str]:
    """The sections that decide how pension and gambling income counts, if there is any."""
    def has(*kinds):
        return any(p.get("income", {}).get(k) for p in hh.get("people", []) for k in kinds)
    pension, gambling = has(*_PENSION_FIELDS), has("gambling_winnings")
    return [cite for cite, used in (("26 U.S.C. § 61", pension or gambling), ("26 U.S.C. § 72", pension),
                                    ("26 U.S.C. § 165(d)", gambling)) if used]


def _has_separated_spouse(hh: dict) -> bool:
    return any(
        p.get("marital", {}).get("married_at_year_end")
        and not p.get("tax_return", {}).get("joint_with")
        and (
            p.get("marital", {}).get("lived_apart_from_spouse_last_6_months")
            or p.get("marital", {}).get("written_separation_agreement")
        )
        for p in hh.get("people", [])
    )


def _has_agency_32k(hh: dict) -> bool:
    return any(
        bool(p.get("agency_determinations", {}).get("eitc_disallowance"))
        or bool(p.get("agency_determinations", {}).get("form_8862_required"))
        for p in hh.get("people", [])
    )


def _has_invalid_ssn_person(hh: dict) -> bool:
    return any(p.get("valid_ssn") is False for p in hh.get("people", []))


def _format_programs(raw: dict, req_programs: list[str], hh: dict, period: int) -> tuple[dict, list[str]]:
    defs = raw["definitions"] if "definitions" in raw else raw
    programs: dict = {}
    citations: set[str] = set()

    if "definitions" in req_programs:
        def_cites = ["26 U.S.C. § 2", "26 U.S.C. § 152"]
        if hh.get("custody") or any("nights" in t for t in hh.get("living_together", [])):
            def_cites.append("Treas. Reg. § 1.152-4")
        if _has_self_employment(hh):
            def_cites.extend(["26 U.S.C. § 1401", "26 U.S.C. § 1402", "26 U.S.C. § 164(f)"])
        def_cites += _income_cites(hh)
        citations.update(def_cites)
        taxpayers = {}
        for uid, t in defs.get("taxpayers", {}).items():
            persons = t.get("persons", {})
            taxpayers[uid] = {
                "filing_status": t["filing_status"],
                "qualifies_head_of_household": t["qualifies_head_of_household"],
                "qualifies_qualifying_surviving_spouse": t["qualifies_qualifying_surviving_spouse"],
                "qualifying_children": [pid for pid, info in persons.items() if info["treated_as_qualifying_child"]],
                "qualifying_relatives": [pid for pid, info in persons.items() if info["qualifying_relative"]["is_qualifying_relative"]],
                "dependents": [pid for pid, info in persons.items() if info["dependent"]["can_claim_as_dependent"]],
                "can_be_claimed_as_dependent_by_another": t["can_be_claimed_as_dependent_by_another"],
            }
        def_out: dict = {
            "taxpayers": taxpayers,
            "qualifying_child_claims": copy.deepcopy(defs.get("qualifying_child_claims", {})),
            "citations": def_cites,
        }
        if defs.get("custody"):
            def_out["custody"] = copy.deepcopy(defs["custody"])
        programs["definitions"] = def_out

    if "eitc" in req_programs:
        eitc_cites = ["26 U.S.C. § 32", "26 U.S.C. § 152(c)"]
        if period in _REV_PROC_EITC:
            eitc_cites.append(_REV_PROC_EITC[period])
        if _has_self_employment(hh):
            eitc_cites.extend(["26 U.S.C. § 1401", "26 U.S.C. § 1402", "26 U.S.C. § 164(f)"])
        eitc_cites += _income_cites(hh)
        if _has_investment_income(hh):
            eitc_cites.append("26 U.S.C. § 32(i)")
        if _has_separated_spouse(hh):
            eitc_cites.append("26 U.S.C. § 32(d)(2)")
        if _has_agency_32k(hh):
            eitc_cites.append("26 U.S.C. § 32(k)")
        if _has_invalid_ssn_person(hh):
            eitc_cites.append("26 U.S.C. § 32(c)(3)(D)")
        citations.update(eitc_cites)
        units = {}
        for uid, u in raw.get("eitc", {}).items():
            units[uid] = {
                "eligible": u["eligible"],
                "credit": u["credit"],
                "qualifying_children": list(u["qualifying_children"]),
                "earned_income": u["earned_income"],
                "agi": u["agi"],
                "disqualified_income": u["disqualified_income"],
                "may_claim_without_qualifying_child": u["may_claim_without_qualifying_child"],
                "table_amount_at_earned_income": u["table_amount_at_earned_income"],
                "table_amount_at_agi": u["table_amount_at_agi"],
                "disallowed_under_32k": u["disallowed_under_32k"],
                "form_8862_required": u["form_8862_required"],
                "meets_no_child_age_test": u["meets_no_child_age_test"],
            }
        programs["eitc"] = {"units": units, "citations": eitc_cites}

    return programs, sorted(citations)


def _compact_outcome(raw: dict, req_programs: list[str]) -> dict:
    defs = raw["definitions"] if "definitions" in raw else raw
    out: dict = {}
    if "definitions" in req_programs:
        out["definitions"] = {
            "taxpayers": {
                uid: {
                    "filing_status": t["filing_status"],
                    "qualifying_children": [pid for pid, info in t.get("persons", {}).items()
                                            if info["treated_as_qualifying_child"]],
                    "dependents": [pid for pid, info in t.get("persons", {}).items()
                                   if info["dependent"]["can_claim_as_dependent"]],
                }
                for uid, t in defs.get("taxpayers", {}).items()
            },
            "qualifying_child_claims": {
                cid: {
                    "winner": c.get("winner"),
                    "winner_for_eitc": c.get("winner_for_eitc"),
                }
                for cid, c in defs.get("qualifying_child_claims", {}).items()
            },
        }
    if "eitc" in req_programs:
        out["eitc"] = {
            "units": {
                uid: {
                    "eligible": u["eligible"],
                    "credit": u["credit"],
                    "qualifying_children": list(u["qualifying_children"]),
                    "may_claim_without_qualifying_child": u["may_claim_without_qualifying_child"],
                }
                for uid, u in raw.get("eitc", {}).items()
            }
        }
    return out


def _outcome_key(outcome: dict) -> str:
    """Canonical decision key omitting EITC counted-child lists when credit/eligibility match."""
    if "refusals" in outcome:
        return json.dumps(outcome, sort_keys=True)
    key_obj = copy.deepcopy(outcome)
    if "eitc" in key_obj:
        for unit in key_obj["eitc"]["units"].values():
            unit.pop("qualifying_children", None)
    return json.dumps(key_obj, sort_keys=True)


def _eval_programs(hh: dict, req_programs: list[str], period: int) -> dict:
    if "eitc" in req_programs:
        return evaluate_eitc(hh, period)
    return evaluate_definitions(hh, period)


def _still_missing(raw: dict) -> list[str]:
    return sorted({m["fact"] for m in raw["missing_facts"] if not m["fact"].endswith(".support_received")})


def _native_gaps(raw_missing: list[dict], hh: dict, claims_map: dict) -> tuple[list[unstated.Gap], list[dict]]:
    """Missing facts the law code itself reports, as gaps with values to try, and entries for those that have none."""
    found: list[unstated.Gap] = []
    unbranched: list[dict] = []
    nights_by_child: dict[str, list[str]] = {}

    def setter(pid, section, field, value):
        return lambda h: _find_person(h, pid).setdefault(section, {}).update({field: copy.copy(value)})

    legal_tests: dict[str, str] = {}
    for mf in raw_missing:
        legal_tests.setdefault(mf["fact"], mf["legal_test"])
    for fact, legal_test in legal_tests.items():
        pid, *rest = fact.split(".")
        if rest in (["tax_return", "form_8862_attached"], ["marital", "same_household_as_spouse_at_year_end"]):
            values = [True, False]
        elif rest == ["tax_return", "claims_as_qualifying_child"]:
            values = [[cid for cid, c in claims_map.items() if pid in c.get("candidates", [])], []]
        elif len(rest) == 3 and rest[0] == "living_together" and rest[2] == "nights":
            nights_by_child.setdefault(rest[1], []).append(pid)
            continue
        else:
            unbranched.append({"fact": fact, "legal_test": legal_test, "changes_answer": None, "branches": [],
                               **({"note": "Dollar support amounts are not automatically enumerated; provide support_received "
                                           "items to resolve."} if rest == ["support_received"] else {})})
            continue
        found.append(unstated.Gap(fact, legal_test, [({fact: v}, setter(pid, *rest, v)) for v in values], {"fact": fact}))

    # Missing tie-breaker nights are grouped by child: only more, equal or fewer than the other parent matters
    for child, missing_who in nights_by_child.items():
        cite = "26 U.S.C. § 152(c)(4)(B)(i)"
        cands = claims_map.get(child, {}).get("candidates", [])
        if len(cands) != 2:
            unbranched += [{"fact": f"{w}.living_together.{child}.nights", "legal_test": cite, "changes_answer": None,
                            "branches": []} for w in missing_who]
            continue
        known = [(_find_living(hh, u, child) or {}).get("nights") for u in cands]
        base = next((n for n in known if n is not None), _TIE_NIGHTS)
        if known == [None, None]:
            cases = [(base + 1, base), (base, base), (base, base + 1)]
        else:
            cases = [(n, base) if known[0] is None else (base, n) for n in (base + 1, base, max(0, base - 1))]
            cases = cases if known[0] is None else cases[::-1]

        def add(case, cands=cands, child=child):
            def mutate(h):
                for who, n in zip(cands, case):
                    _apply_nights(h, who, child, n)
            return mutate
        found.append(unstated.Gap(
            " vs ".join(f"{w}.living_together.{child}.nights" for w in missing_who), cite,
            [({f"{u}.living_together.{child}.nights": n for u, n in zip(cands, case) if u in missing_who}, add(case))
             for case in cases],
            {"living_together": [{**(_find_living(hh, w, child) or {"people": [w, child]}), "nights": "<whole number>"}
                                 for w in missing_who]}))
    return found, unbranched


def _custody_nights(hh: dict, raw: dict, unknown: set[frozenset]) -> tuple[list[dict], list[dict]]:
    """Copy nights given only under custody to living_together, where the tie-breaker reads them.

    Returns (errors for parents whose two numbers differ, notes on the nights copied). The nights are the ones the law
    code credits to each parent (26 CFR § 1.152-4(d)); it credits none after emancipation, so those are not copied.
    unknown: pairs of people whose nights the caller marked unknown; a number under custody does not settle those.
    """
    errors, notes = [], []
    credited = raw.get("definitions", raw).get("custody", {})
    for i, c in enumerate(hh.get("custody", [])):
        child, blocks = c["child"], c.get("nights", [])
        if any(b.get("after_emancipation") for b in blocks):
            continue
        for who in c["parents"]:
            entry = _find_living(hh, who, child)
            if entry is None or not any(who in (b.get("at_home_of"), b.get("with_parent"), b.get("would_have_been_with")) for b in blocks):
                continue
            nights = credited[child]["credited_nights"][who]
            if entry.get("nights") is None:
                marked = frozenset((who, child)) in unknown
                if not marked:
                    entry["nights"] = nights
                notes.append({"fact": f"{who}.living_together.{child}.nights",
                              "read_as": f"unknown, as marked; the {nights} nights under custody[{i}] were not used" if marked
                              else f"{nights}, from custody[{i}].nights",
                              "legal_test": "26 U.S.C. § 152(c)(4)(B)(i)", "can_change": ["tie_breaker_winner"]})
            elif entry["nights"] != nights:
                errors.append({
                    "path": f"household.living_together[{hh['living_together'].index(entry)}].nights",
                    "reason": f"{who} and {child}: {entry['nights']} nights here, but custody[{i}].nights counts {nights} for "
                              f"{who}. Both mean the same nights: give the number the user stated in both places, or in one.",
                    "example": {**entry, "nights": "<the number the user stated>"},
                })
    return errors, notes


def _together(hh: dict, dims: list[unstated.Gap], outcome) -> tuple[dict | None, list[dict] | None]:
    """(entry for the facts that change the answer in some combination, its branches or None if too many to try)."""
    entries, _, branches = unstated.resolve(hh, dims, [], outcome, key=_outcome_key)
    facts = [f for e in entries for f in e["fact"].split(" and ")]
    if not facts:
        return None, []
    listed = len(entries) == 1
    return {
        "fact": " and ".join(facts),
        "legal_test": "; ".join(dict.fromkeys(e["legal_test"] for e in entries)),
        "changes_answer": True,
        "branches": entries[0]["branches"] if listed else [],
        "note": "These facts are unknown at the same time. " + (
            "Each different outcome is listed once, with one combination that leads to it." if listed else
            "Too many possible outcomes to list. Add the facts the user stated; otherwise ask for them."),
    }, branches


def _branch_entry(fact: str, legal_test: str, hh_base: dict, req_programs: list[str],
                  period: int, specs: list[tuple[dict, callable]]) -> dict:
    branches = []
    seen_outcomes: set[str] = set()
    known_missing = _still_missing(_eval_programs(hh_base, req_programs, period))
    for assumption, mutate in specs:
        hh_copy = copy.deepcopy(hh_base)
        mutate(hh_copy)
        raw_b = _eval_programs(hh_copy, req_programs, period)
        if raw_b.get("refusals"):
            outcome = {"refusals": raw_b["refusals"]}
        else:
            outcome = _compact_outcome(raw_b, req_programs)
        seen_outcomes.add(_outcome_key(outcome))
        still = [f for f in _still_missing(raw_b) if f not in known_missing]
        branches.append({"assumption": assumption, "result": outcome, **({"still_missing": still} if still else {})})
    return {
        "fact": fact,
        "legal_test": legal_test,
        "changes_answer": len(seen_outcomes) > 1,
        "branches": branches,
    }


def _filter_assumed(assumed: list[dict], masked: set[tuple[str, str, str | None]]) -> list[dict]:
    if not masked:
        return assumed
    filtered = []
    for entry in assumed:
        pid = entry.get("person")
        if pid is None:
            filtered.append(entry)
            continue
        copy_entry = dict(entry)
        if "defaults" in copy_entry:
            defs = {k: v for k, v in copy_entry["defaults"].items() if (pid, k, None) not in masked}
            if defs:
                copy_entry["defaults"] = defs
            else:
                copy_entry.pop("defaults")
        if "tax_return_defaults" in copy_entry:
            tdefs = {k: v for k, v in copy_entry["tax_return_defaults"].items() if (pid, k, "tax_return") not in masked}
            if tdefs:
                copy_entry["tax_return_defaults"] = tdefs
            else:
                copy_entry.pop("tax_return_defaults")
        if "defaults" in copy_entry or "tax_return_defaults" in copy_entry or "living_together" in copy_entry:
            filtered.append(copy_entry)
    return filtered


def _apply_living_months(hh: dict, a: str, b: str, months: int) -> None:
    entry = _ensure_living(hh, a, b)
    entry["months"] = months
    if "months_in_united_states" in entry and entry["months_in_united_states"] > months:
        entry["months_in_united_states"] = months


def _apply_nights(hh: dict, who: str, child: str, nights: int) -> None:
    entry = _ensure_living(hh, who, child)
    entry["nights"] = nights


def _mask_changed_fields(programs: dict, branch_entry: dict) -> None:
    """When an inline/explicit unknown changes a field across branches, set that field to None."""
    if not branch_entry["changes_answer"]:
        return
    branches = branch_entry["branches"]
    if "eitc" in programs:
        for uid, unit_out in programs["eitc"]["units"].items():
            vals = [b["result"].get("eitc", {}).get("units", {}).get(uid, {}) for b in branches]
            for key in ("eligible", "credit", "qualifying_children", "may_claim_without_qualifying_child"):
                if len({json.dumps(v.get(key), sort_keys=True) for v in vals}) > 1:
                    unit_out[key] = None
    if "definitions" in programs:
        for uid, tp_out in programs["definitions"]["taxpayers"].items():
            vals = [b["result"].get("definitions", {}).get("taxpayers", {}).get(uid, {}) for b in branches]
            for key in ("filing_status", "qualifying_children", "dependents"):
                if len({json.dumps(v.get(key), sort_keys=True) for v in vals}) > 1:
                    tp_out[key] = None
        for cid, claim_out in programs["definitions"]["qualifying_child_claims"].items():
            vals = [b["result"].get("definitions", {}).get("qualifying_child_claims", {}).get(cid, {}) for b in branches]
            for key in ("winner", "winner_for_eitc"):
                if len({json.dumps(v.get(key), sort_keys=True) for v in vals}) > 1:
                    claim_out[key] = None


def _blank_unknown_income(programs: dict, hh: dict, open_parts: list[str], open_kinds: set[str]) -> None:
    """State no AGI for a return with an unknown taxable pension, and no earned income while the kind of pension is open."""
    for uid, unit in programs.get("eitc", {}).get("units", {}).items():
        filers = {uid, _find_person(hh, uid)["tax_return"].get("joint_with")}
        if filers & set(open_parts):
            unit.update(agi=None, table_amount_at_agi=None)
        if filers & open_kinds:
            unit.update(earned_income=None, table_amount_at_earned_income=None)


def _mask_all(programs: dict) -> None:
    """Too many combinations to try: no answer that depends on the household is given."""
    for unit in programs.get("eitc", {}).get("units", {}).values():
        unit.update(eligible=None, credit=None, qualifying_children=None, may_claim_without_qualifying_child=None)
    for taxpayer in programs.get("definitions", {}).get("taxpayers", {}).values():
        taxpayer.update(filing_status=None, qualifying_children=None, dependents=None)
    for claim in programs.get("definitions", {}).get("qualifying_child_claims", {}).values():
        claim.update(winner=None, winner_for_eitc=None)


def calculate(
    household: dict | None = None,
    programs: list[str] | None = None,
    period: int | None = None,
    state: str | None = None,
    unknown_facts: list[str] | None = None,
) -> dict:
    """Evaluate requested federal programs for a household and tax year with citations and missing-fact branches."""
    out = {
        **_base_response(period),
        "programs": {},
        "citations": [],
        "assumed": [],
        "missing_facts": [],
        "determined": False,
        "status": "refused",
    }
    if not _is_federal(state):
        out["refusals"].append({
            "reason": f"state {state!r} is not covered in Release 1; only federal rules are available"
        })
        return _no_result(out, "refused")
    errors, ids = household_errors(household)
    errors += _unknown_fact_errors(unknown_facts, ids)
    if programs is None:
        errors.append(missing_argument("programs", "household and period", list(_SUPPORTED_PROGRAMS)))
        programs = []
    elif not isinstance(programs, list) or not programs:
        errors.append({
            "path": "programs",
            "reason": f"programs must be a non-empty list from {', '.join(_SUPPORTED_PROGRAMS)}",
            "example": list(_SUPPORTED_PROGRAMS),
        })
        programs = []
    bad = [p for p in programs if p not in _SUPPORTED_PROGRAMS]
    if bad:
        out["refusals"].append({
            "reason": f"unsupported program(s) {bad}; supported programs are {', '.join(_SUPPORTED_PROGRAMS)} "
                      "(definitions returns filing status, dependents and who may claim each child)"
        })
    req_programs = [p for p in _SUPPORTED_PROGRAMS if p in programs]
    if period is None:
        errors.append(missing_argument("period", "household and programs", "<tax year, such as 2025>"))
    for prog in req_programs if period is not None else ():
        if isinstance(period, bool) or not isinstance(period, int) or period not in COVERAGE[prog]:
            years = ", ".join(map(str, COVERAGE[prog]))
            out["refusals"].append({
                "reason": f"tax year {period!r} is outside the years {prog} covers ({years}) "
                          f"in rules version {RULES_VERSION}"
            })
    no_return = "eitc" in req_programs and ids and not any(
        isinstance(p, dict) and isinstance(p.get("tax_return"), dict) for p in household["people"]
    )
    if errors:
        if no_return and "tax_return" not in household:
            errors.append(_no_tax_return_error(ids))
        out["refusals"].extend(errors)
        return _no_result(out, "input_error")
    if out["refusals"]:
        return _no_result(out, "refused")

    hh = copy.deepcopy(household)
    explicit_unknowns, _ = _extract_unknowns(hh, unknown_facts)
    married = unstated.read_marriage(hh)
    try:
        raw = _eval_programs(hh, req_programs, period)
    except HouseholdError as e:  # a rule input_check does not know: one error at a time
        out["refusals"].append({"path": "household", "reason": str(e), "example": None})
        return _no_result(out, "input_error")

    open_parts = [m["fact"].split(".")[0] for m in raw["missing_facts"] if m["fact"].endswith(".income.taxable_pension")]
    if open_parts:  # 0 stands in until taxable_parts() has tried every kind of answer
        for pid in open_parts:
            _find_person(hh, pid).setdefault("income", {})["taxable_pension"] = 0
            for p in hh["people"]:  # a stated AGI can only be checked once the taxable part is known
                if pid in (p["id"], (p.get("tax_return") or {}).get("joint_with")):
                    p.pop("agi", None)
        raw = _eval_programs(hh, req_programs, period)

    custody_notes: list[dict] = []
    if not raw["refusals"] and hh.get("custody"):
        errors, custody_notes = _custody_nights(hh, raw, {
            *(frozenset(t["people"]) for t in household.get("living_together", []) if "nights" in t and t["nights"] is None),
            *(frozenset(f.strip().split(".")[::2]) for f in unknown_facts or [] if f.strip().endswith(".nights"))})
        if errors:
            out["refusals"].extend(errors)
            return _no_result(out, "input_error")
        if custody_notes:
            raw = _eval_programs(hh, req_programs, period)

    out["coverage"] = dict(raw["coverage"])
    if raw["refusals"]:
        out["refusals"].extend(raw["refusals"])
        out["assumed"] = list(raw["assumed"])
        return _no_result(out, "refused")

    if no_return:
        out["refusals"].append(_no_tax_return_error(ids))
        out["assumed"] = list(raw["assumed"])
        return _no_result(out, "input_error")

    formatted, citations = _format_programs(raw, req_programs, hh, period)
    masked: set[tuple[str, str, str | None]] = set()
    missing_entries: list[dict] = []
    determined = True

    # Facts the caller's entries call for but leave out, in every combination with the facts marked unknown
    defs = raw["definitions"] if "definitions" in raw else raw
    age_of = {pid: p["age_at_end_of_year"] for pid, p in defs["people"].items()}

    def outcome(h):
        result = _eval_programs(h, req_programs, period)
        if result["refusals"]:
            return {"refusals": result["refusals"]}, []
        return _compact_outcome(result, req_programs), _still_missing(result)

    native, unbranched = _native_gaps(raw["missing_facts"], hh, defs.get("qualifying_child_claims", {}))

    base, _ = outcome(hh)

    def same_answer(result):
        """The answers for the returns and children in the call: another person's added return is not itself a change."""
        def kept(new, old):
            return {k: kept(v, old[k]) if k in ("units", "taxpayers", "qualifying_child_claims", "eitc", "definitions")
                    else v for k, v in new.items() if k in old}
        return json.dumps(result if "refusals" in result else kept(result, base), sort_keys=True)

    # Branch explicit / inline unknown facts
    marked: list[unstated.Gap] = []
    for unk in explicit_unknowns:
        kind = unk["kind"]
        if kind == "person_bool":
            masked.add((unk["pid"], unk["field"], unk["section"]))
            specs = []
            for val in unk["values"]:
                def _make_bool(pid=unk["pid"], section=unk["section"], field=unk["field"], v=val):
                    def _mut(h):
                        p = _find_person(h, pid)
                        if section is None:
                            p[field] = v
                        else:
                            p.setdefault(section, {})[field] = v
                    return _mut
                specs.append(({unk["fact"]: val}, _make_bool()))
        elif kind == "person_months":
            masked.add((unk["pid"], unk["field"], None))
            specs = []
            for val in unk["values"]:
                def _make_pm(pid=unk["pid"], field=unk["field"], v=val):
                    def _mut(h):
                        _find_person(h, pid)[field] = v
                    return _mut
                specs.append(({unk["fact"]: val}, _make_pm()))
        elif kind == "living_months":
            specs = []
            for val in unk["values"]:
                def _make_lm(a=unk["a"], b=unk["b"], v=val):
                    def _mut(h):
                        _apply_living_months(h, a, b, v)
                    return _mut
                specs.append(({unk["fact"]: val}, _make_lm()))
        else:
            continue
        marked.append(unstated.Gap(unk["fact"], unk["legal_test"], specs, {"fact": unk["fact"]}))

    nights_open = {m["fact"].split(".")[2] for m in raw["missing_facts"] if m["fact"].endswith(".nights")}
    spouse_gaps = _unlisted_spouse_gaps(hh, period, nights_open)
    open_gaps = unstated.gaps(hh, period, age_of)
    if open_gaps or len(spouse_gaps) > 1:  # facts that interact are tried together
        open_gaps, spouse_gaps = open_gaps + spouse_gaps, []
    gap_entries, settled_gaps, gap_branches = unstated.resolve(hh, open_gaps, marked + native, outcome, same_answer)
    if gap_branches is None and native:  # each branch then names the native facts as still missing
        gap_entries, settled_gaps, gap_branches = unstated.resolve(hh, open_gaps, marked, outcome, same_answer)
    if gap_entries:
        determined = False
        if gap_branches is None:
            _mask_all(formatted)
        else:
            _mask_changed_fields(formatted, {"changes_answer": True, "branches": gap_branches})
    combined = {f for e in gap_entries for f in e["fact"].split(" and ")}
    for gap in marked:
        if gap.fact in combined:
            continue
        entry = _branch_entry(gap.fact, gap.legal_test, hh, req_programs, period, gap.values)
        missing_entries.append(entry)
        if entry["changes_answer"]:
            determined = False
            _mask_changed_fields(formatted, entry)
    missing_entries.extend(gap_entries)

    for entry, branches in _returns_without_income(hh, bool(gap_entries), outcome):
        missing_entries.append(entry)
        determined = False
        _mask_changed_fields(formatted, {"changes_answer": True, "branches": branches})

    for gap in native:
        if gap.fact in combined:
            continue
        entry = _branch_entry(gap.fact, gap.legal_test, hh, req_programs, period, gap.values)
        if "living_together" in gap.example:
            entry["how_to_supply"] = {
                "path": "household.living_together",
                "note": "If the user stated the nights, add them and call calculate again; otherwise give every branch.",
                "example": gap.example["living_together"],
            }
        missing_entries.append(entry)
        determined = False
    missing_entries.extend(unbranched)
    determined = determined and all(m["fact"].endswith(".support_received") for m in unbranched)

    settled = []
    for entry in _unlisted_spouse_facts(spouse_gaps, hh, req_programs, period):
        if entry["changes_answer"]:
            missing_entries.append(entry)
            determined = False
            _mask_changed_fields(formatted, entry)
        else:
            settled.append({
                "household": [{"living_together": {k: v for k, v in e.items() if k != "nights"}}
                              for e in entry["how_to_supply"]["example"]],
                "note": "Time not given for this spouse on a joint return; no value changes this result.",
            })

    dims = [g for g in [*marked, *native, *spouse_gaps] if g.fact not in combined]
    joint, joint_branches = _together(hh, dims, outcome) if len(dims) > 1 else (None, [])
    alone = next((m for m in missing_entries if joint and m["fact"] == joint["fact"]), None)
    if alone:  # one fact decides: its outcomes, now that the other unknown facts are filled in too
        if any(b["result"] not in [x["result"] for x in alone["branches"]] for b in joint["branches"]):
            alone.update(changes_answer=True, branches=joint["branches"])
            determined = False
            _mask_changed_fields(formatted, alone)
    elif joint:
        determined = False
        if joint_branches is None:
            _mask_all(formatted)
        else:
            _mask_changed_fields(formatted, {"changes_answer": True, "branches": joint_branches})
        for entry in missing_entries:
            if entry["fact"] in joint["fact"].split(" and ") and not entry["changes_answer"]:
                entry["changes_answer"] = True
                entry["note"] = "Alone it changes nothing, but together with the other unknown facts it does: see the first entry."
        missing_entries.insert(0, joint)

    if open_parts:
        evaluate = lambda h: _eval_programs(h, req_programs, period)  # noqa: E731

        def probe(h):
            result = evaluate(h)
            if result["refusals"]:
                return {"refusals": result["refusals"]}, {}
            return _compact_outcome(result, req_programs), unstated._standing(result)

        def extras(h):
            result = evaluate(h)
            return [unstated.conditions(h, result, evaluate), unstated.claims_to_confirm(h, result, evaluate, True)]
        others = [m for m in missing_entries if not m["fact"].endswith(".support_received")]
        part_entries, part_results = unstated.taxable_parts(
            hh, open_parts, bool(others), probe, extras, {u: (v["agi"], v["earned_income"]) for u, v in raw.get("eitc", {}).items()},
            no_credit_from(period) if "eitc" in req_programs else 0)
        if part_entries:
            determined = False
            if part_results is None:
                _mask_all(formatted)
            else:
                _mask_changed_fields(formatted, {"changes_answer": True, "branches": [{"result": r} for r in part_results]})
            for entry in others:
                entry.update(changes_answer=None, branches=[], note="Its outcomes depend on the taxable part of the pension: add that first.")
            missing_entries[:0] = part_entries
        else:
            settled += [{"fact": f"{pid}.income.taxable_pension", "read_as": "not given; no taxable part changes this result",
                         "legal_test": unstated.TAXABLE_PART, "can_change": []} for pid in open_parts]
    settled += [{"fact": g.fact, "read_as": "none", "legal_test": g.legal_test, "can_change": []} for g in settled_gaps]
    reported = {m["fact"] for m in missing_entries} | combined
    open_kinds = {p["id"] for p in hh["people"] if DISABILITY_PENSION not in p.get("income", {})
                  and (p["id"] in open_parts or f"{p['id']}.income.{DISABILITY_PENSION}" in combined)}
    masked |= {(pid, DISABILITY_PENSION, None) for pid in open_kinds}
    _blank_unknown_income(formatted, hh, open_parts, open_kinds)
    readings = [a for a in unstated.readings(hh, raw, lambda h: _eval_programs(h, req_programs, period))
                if a["fact"] not in reported and a["fact"] not in {u["fact"] for u in explicit_unknowns}]
    unknown = {u["fact"] for u in explicit_unknowns}
    open_values = [m for g in [*open_gaps, *marked, *native, *spouse_gaps] for _, m in g.values]
    entered = unstated.entered_as_given(hh, unknown, open_values, lambda h: _eval_programs(h, req_programs, period))
    out["facts_used"] = unstated.facts_used(hh, unknown, age_of, entered)
    totals = [f"{pid}: total_pension {_find_person(household, pid)['total_pension']}, taxable part not given" for pid in open_parts
              if "total_pension" in _find_person(household, pid)]
    if totals:
        counted = out["facts_used"]["income_counted"]
        out["facts_used"]["income_counted"] = ([] if counted == "none" else counted) + totals
    out["programs"] = formatted
    out["citations"] = citations
    out["status"] = "calculated"
    out["assumed"] = _filter_assumed(list(raw["assumed"]), masked) + _unstated_child_facts(household) + settled + married + custody_notes + readings
    out["missing_facts"] = missing_entries
    out["determined"] = determined
    opening: dict = {}
    if determined:
        conditions = unstated.conditions(hh, raw, lambda h: _eval_programs(h, req_programs, period))
    else:
        amounts = json.dumps([raw.get("eitc", {}), missing_entries])
        open_ended = any(m["changes_answer"] and not m["branches"] for m in missing_entries)
        conditions = unstated.open_conditions(hh, open_ended or re.search(r'"credit": [1-9]', amounts)) if "eitc" in req_programs else []
    if conditions:
        opening = {
            "conditional": "This answer is conditional. The call left out what conditions names, so it was counted in the filer's "
                           "favor. If the question states it, add it and call calculate again. If it does not, give the user "
                           "the whole sentence in conditions: the answer, the condition and the other outcome.",
            "conditions": conditions,
        }
        for c in conditions:
            if "filer" in c:
                formatted["eitc"]["units"][c["filer"]]["credit_condition"] = c["text"]
    to_confirm = unstated.claims_to_confirm(hh, raw, lambda h: _eval_programs(h, req_programs, period), determined)
    if to_confirm:
        opening = {
            "confirm": "Check that the question actually says that each person in claims_to_confirm claims nobody. If it does not "
                       "say so, leave claims_as_qualifying_child out for that person and call calculate again.",
            "claims_to_confirm": to_confirm,
            **opening,
        }
    if determined:
        return {**opening, **out}
    named = [m["fact"] for m in missing_entries if m["changes_answer"]] or [
        m["fact"] for m in missing_entries if not m["fact"].endswith(".support_received")]
    facts = list(dict.fromkeys(f for fact in named for f in fact.split(" and ")))
    return {
        "not_final": f"This answer is not final: {len(facts)} fact(s) missing: {'; '.join(facts)}. If the question states any of "
                     "them, add them and call calculate again. If it does not, say what is missing and give every outcome "
                     "listed in missing_facts; do not choose one."
                     + (" The credit is given as a range: pass it on as a range, not as one amount and not as two possible amounts."
                        if any("credit_range" in m for m in missing_entries) else ""),
        "missing_facts": out.pop("missing_facts"),
        **opening,
        **out,
    }
