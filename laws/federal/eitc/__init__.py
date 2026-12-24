"""Federal earned income credit (26 U.S.C. § 32) for one household and tax year.

evaluate_eitc(household, tax_year) runs the definitions (laws.federal.definitions)
on the household, reads their results, and feeds the Catala scopes generated
from eitc.catala_en. Every legal test is decided in Catala; this module only
looks up facts and collects outputs. Never imports PolicyEngine.
"""

from __future__ import annotations

from laws import COVERAGE, RULES_VERSION
from laws import household as household_schema
from laws.federal.definitions import evaluate_definitions  # loads the Catala runtime first
from laws.federal.payroll import self_employment_tax

from catala_runtime import Array, Bool, CatalaError, Date, Integer, Money, Unit  # noqa: E402

from .generated import eitc as C  # noqa: E402

_SEC_32 = "26 U.S.C. § 32"


def _enum(cls, code, payload=None):
    return cls(getattr(cls.Code, code), Unit() if payload is None else payload)


def _date(d):
    return Date((d.year, d.month, d.day))


def _money(amount):
    return Money(str(amount))


def _dollars(m):
    cents = int(m)
    return cents // 100 if cents % 100 == 0 else cents / 100


class _Refusal(Exception):
    pass


def _person(p, tax_year):
    if p is None:
        p = {"age_at_end_of_year": 0, "died_on": None, "valid_ssn": True, "nonresident_alien": False,
             "claims_foreign_earned_income_exclusion": False, "months_main_home_in_united_states": 12,
             "income": {k: 0 for k in household_schema.INCOME_TYPES}}
        se_deduction = _money(0)
    else:
        se_deduction = self_employment_tax(p, tax_year).deduction
    age = (_enum(C.EitcAge, "BornOn", _date(p["birth_date"])) if p.get("birth_date")
           else _enum(C.EitcAge, "StatedAgeAtYearEnd", Integer(p["age_at_end_of_year"])))
    died = (_enum(C.OptionalDate, "NoDate") if p["died_on"] is None
            else _enum(C.OptionalDate, "OnDate", _date(p["died_on"])))
    inc = p["income"]
    return C.EitcPerson(
        age=age, died_on=died, valid_ssn=Bool(p["valid_ssn"]),
        nonresident_alien=Bool(p["nonresident_alien"]),
        claims_foreign_earned_income_exclusion=Bool(p["claims_foreign_earned_income_exclusion"]),
        months_main_home_in_united_states=Integer(p["months_main_home_in_united_states"]),
        wages=_money(inc["wages"]),
        self_employment=_money(inc["self_employment"]),
        self_employment_tax_deduction=se_deduction,
        unemployment=_money(inc["unemployment"]),
        taxable_interest=_money(inc["taxable_interest"]),
        tax_exempt_interest=_money(inc["tax_exempt_interest"]), dividends=_money(inc["dividends"]),
        taxable_pension=_money(inc["taxable_pension"]),
        disability_pension_before_minimum_retirement_age=_money(inc["disability_pension_before_minimum_retirement_age"]),
        gambling_winnings=_money(inc["gambling_winnings"]))


def no_credit_from(tax_year: int) -> float:
    """The income from which no return has a credit, whatever its children and filing status: the largest completed phaseout amount."""
    period = C.TaxPeriod(tax_year=Integer(tax_year), year_start=Date((tax_year, 1, 1)), year_end=Date((tax_year, 12, 31)))
    return max(_dollars(C.eitc_parameters(C.EitcParametersIn(
        period_in=period, children_in=Integer(n), joint_return_in=Bool(joint))).completed_phaseout_amount)
        for n in range(4) for joint in (True, False))


def evaluate_eitc(household: dict, tax_year: int) -> dict:
    """EITC results for every return in the household, with the definitions they rest on.

    Raises HouseholdError for a malformed description. Unsupported situations
    come back as refusals with their reason and no EITC results.
    """
    h = household_schema.read(household)
    d = evaluate_definitions(household, tax_year)
    period = C.TaxPeriod(tax_year=Integer(tax_year), year_start=Date((tax_year, 1, 1)),
                         year_end=Date((tax_year, 12, 31)))
    out = {"tax_year": tax_year, "rules_version": RULES_VERSION,
           "coverage": {m: list(COVERAGE[m]) for m in ("definitions", "eitc", "payroll")},
           "refusals": list(d["refusals"]), "missing_facts": list(d["missing_facts"]),
           "assumed": list(d["assumed"]), "definitions": d}
    if not bool(C.eitc_coverage(C.EitcCoverageIn(period_in=period)).year_supported):
        out["refusals"].append({"reason": f"tax year {tax_year} is outside the years the EITC rules cover "
                                          f"({', '.join(map(str, COVERAGE['eitc']))}) in rules version {RULES_VERSION}"})
    if out["refusals"] or "taxpayers" not in d:
        return out
    try:
        out["eitc"] = {unit: _unit(h, d, period, unit, out) for unit in d["taxpayers"]}
    except _Refusal as r:
        out["refusals"].append({"reason": str(r)})
        out.pop("eitc", None)
    return out


def _unit(h, d, period, unit, out):
    holder = h.people[unit]
    spouse_id = holder.get("tax_return", {}).get("joint_with")
    members = [unit] + ([spouse_id] if spouse_id else [])
    t = d["taxpayers"][unit]
    winners = [c for c, claim in d.get("qualifying_child_claims", {}).items()
               if claim.get("winner_for_eitc") == unit]
    children = []
    for c in winners:
        p = h.people[c]
        custody = d.get("custody", {}).get(c, {})
        children.append(C.EitcChild(
            valid_ssn=Bool(p["valid_ssn"]),
            married_at_year_end=Bool(p["marital"]["married_at_year_end"]),
            taxpayer_may_claim_as_dependent=Bool(
                t["persons"][c]["dependent"]["can_claim_as_dependent"]
                or (custody.get("custodial_parent") in members
                    and custody.get("noncustodial_may_claim_as_dependent", False)))))
        for m in members:
            if h.together(c, m)["months_in_united_states_assumed"] and h.together(c, m)["months"]:
                out["assumed"].append({"living_together": [m, c],
                                       "defaults": {"months_in_united_states": h.together(c, m)["months"]}})
    marital = holder["marital"]
    if (t["filing_status"] == "married_filing_separately" and marital["written_separation_agreement"]
            and not marital["lived_apart_from_spouse_last_6_months"]
            and marital["same_household_as_spouse_at_year_end"] is None):
        out["missing_facts"].append({"fact": f"{unit}.marital.same_household_as_spouse_at_year_end",
                                     "legal_test": "26 U.S.C. § 32(d)(2)(B)(iii)(II)"})
    agency = [h.people[m]["agency_determinations"] for m in members]
    form_8862 = [a["form_8862_required"] for a in agency if "form_8862_required" in a]
    attached = holder.get("tax_return", {}).get("form_8862_attached")
    info = C.EitcInput(
        joint_return=Bool(spouse_id is not None),
        married_filing_separately=Bool(t["filing_status"] == "married_filing_separately"),
        lived_apart_from_spouse_last_6_months=Bool(marital["lived_apart_from_spouse_last_6_months"]),
        written_separation_agreement=Bool(marital["written_separation_agreement"]),
        same_household_as_spouse_at_year_end=Bool(marital["same_household_as_spouse_at_year_end"] is not False),
        resides_with_qualifying_child_over_half_year=Bool(any(
            v["qualifying_child"]["is_qualifying_child_for_eitc"] for v in t["persons"].values())),
        taxpayer=_person(holder, int(period.tax_year)),
        spouse=_person(h.people[spouse_id] if spouse_id else None, int(period.tax_year)),
        qualifying_children=Array(children),
        is_qualifying_child_of_another=Bool(any(
            d["people"][m]["qualifying_child_of_another_for_eitc"] for m in members)),
        can_be_claimed_as_dependent=Bool(t["can_be_claimed_as_dependent_by_another"]),
        disallowance_years=Array([Integer(y) for a in agency
                                  for y in a.get("eitc_disallowance", {}).get("years", [])]),
        form_8862_years=Array([Integer(y) for f in form_8862 for y in f["years"]]),
        form_8862_only_with_qualifying_child=Bool(bool(form_8862) and all(
            f["scope"] == "with_qualifying_child" for f in form_8862)),
        form_8862=_enum(C.Form8862, "Unknown" if attached is None else ("Attached" if attached else "NotAttached")))
    try:
        r = C.eitc(C.EitcIn(period_in=period, info_in=info))
    except CatalaError as e:
        raise _Refusal(f"{unit}: a date in the EITC age test cannot be computed without choosing a "
                       f"rounding (e.g. a February 29 birthday): {e}") from None
    if "agi" in holder and _money(holder["agi"]) != r.agi:
        raise _Refusal(f"{unit}: stated AGI {holder['agi']} differs from the AGI of the income given "
                       f"({_dollars(r.agi)}); other income and adjustments are outside Release 1. If the question states "
                       f"income of a covered type ({', '.join(household_schema.INCOME_TYPES)}), add it under its own type. "
                       f"Any other income or adjustment is not covered. {household_schema.NOT_SUPPORTED}")
    determined = not bool(r.form_8862_unknown)
    if not determined:
        out["missing_facts"].append({"fact": f"{unit}.tax_return.form_8862_attached",
                                     "legal_test": "26 U.S.C. § 32(k)(2)"})
    return {
        "eligible": bool(r.eligible),
        "qualifying_children": [c for c, counted in zip(winners, r.counted_flags) if bool(counted)],
        "earned_income": _dollars(r.earned_income),
        "agi": _dollars(r.agi),
        "disqualified_income": _dollars(r.disqualified_income),
        "meets_no_child_age_test": bool(r.meets_no_child_age_test),
        "is_qualifying_child_of_another": bool(info.is_qualifying_child_of_another),
        "can_be_claimed_as_dependent_by_another": bool(info.can_be_claimed_as_dependent),
        "disallowed_under_32k": bool(r.disallowed),
        "form_8862_required": bool(r.form_8862_required),
        "table_amount_at_earned_income": _dollars(r.table_amount_at_earned_income),
        "table_amount_at_agi": _dollars(r.table_amount_at_agi) if bool(r.agi_looked_up) else None,
        "credit": _dollars(r.credit) if determined else None,
        "may_claim_without_qualifying_child": bool(r.may_claim_without_qualifying_child) if determined else None,
    }
