# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 vvaldo1
#
# This file is free software: you can redistribute it and/or modify it under the
# terms of the GNU Affero General Public License as published by the Free Software
# Foundation, either version 3 of the License, or (at your option) any later
# version. It is distributed WITHOUT ANY WARRANTY; without even the implied warranty
# of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See LICENSE in the root
# folder. It imports PolicyEngine (AGPL-3.0); see NOTICE.

"""Compare evaluate_eitc against PolicyEngine on 2025 and 2026 boundary cases.

Run with the test-only PolicyEngine environment:

    .venv-policyengine/bin/python -m tests.policyengine.compare_eitc_boundaries

PolicyEngine (AGPL-3.0) is a comparison only; official IRS sources decide what
is correct. Writes tests/policyengine/eitc_boundary_comparison_2025_2026.json,
or with --pension-gambling the cases of tests/boundary/test_pension_gambling_boundaries.py
to tests/policyengine/pension_gambling_comparison_2025_2026.json.
"""

from __future__ import annotations

import datetime
import importlib.metadata
import json
import sys
from collections import Counter
from pathlib import Path

from policyengine_us import Simulation

from laws import RULES_VERSION
from laws.federal.definitions import evaluate_definitions
from laws.federal.eitc import evaluate_eitc
from tests.boundary.test_eitc_boundaries import _THRESHOLDS, _household, _table_credit, single
from tests.boundary.test_pension_gambling_boundaries import AGI_ONLY, DISABILITY, NEW, EitcLimitsTest, _worksheet_a, relative

OUT_PATH = Path(__file__).resolve().parent / "eitc_boundary_comparison_2025_2026.json"
PENSION_GAMBLING_PATH = OUT_PATH.with_name("pension_gambling_comparison_2025_2026.json")


def _separated_household(lived_apart: bool, invalid_ssn: bool = False) -> dict:
    h = single(
        {"wages": 10000},
        kids=1,
        marital={
            "married_at_year_end": True,
            "spouse": "sp",
            "lived_apart_from_spouse_last_6_months": lived_apart,
        },
    )
    if invalid_ssn:
        h["people"][1]["valid_ssn"] = False
    h["people"].append({
        "id": "sp",
        "age_at_end_of_year": 30,
        "income": {},
        "marital": {
            "married_at_year_end": True,
            "spouse": "you",
            "lived_apart_from_spouse_last_6_months": lived_apart,
        },
    })
    return h


def collect_cases() -> list[dict]:
    """Return all 241 boundary cases from tests/boundary/test_eitc_boundaries.py."""
    cases: list[dict] = []

    def add(case_id: str, group: str, tax_year: int, household: dict, expected_credit: int | None = None,
            expected_ei: float | None = None, note: str = "") -> None:
        cases.append({
            "id": case_id,
            "group": group,
            "tax_year": tax_year,
            "household": household,
            "expected_credit": expected_credit,
            "expected_ei": expected_ei,
            "note": note,
        })

    # --- 2025 standalone classes (24 cases) ---
    # InvestmentIncomeLimitTest (4)
    add("2025_inv_taxable_interest_11950", "InvestmentIncomeLimitTest", 2025,
        single({"wages": 5000, "taxable_interest": 11950}, kids=1), 1709)
    add("2025_inv_unemployment_11951", "InvestmentIncomeLimitTest", 2025,
        single({"wages": 5000, "unemployment": 11951}, kids=1), 1709)
    add("2025_inv_tax_exempt_interest_11951", "InvestmentIncomeLimitTest", 2025,
        single({"wages": 5000, "tax_exempt_interest": 11951}, kids=1), 0)
    add("2025_inv_dividends_11950", "InvestmentIncomeLimitTest", 2025,
        single({"wages": 5000, "dividends": 11950}, kids=1), 1709)

    # NoChildAgeTest (4)
    add("2025_age_2001_01_01", "NoChildAgeTest", 2025,
        single({"wages": 5000}, birth_date="2001-01-01"), 384)
    add("2025_age_2001_01_02", "NoChildAgeTest", 2025,
        single({"wages": 5000}, birth_date="2001-01-02"), 0)
    add("2025_age_1961_01_01", "NoChildAgeTest", 2025,
        single({"wages": 5000}, birth_date="1961-01-01"), 384)
    add("2025_age_1960_12_31", "NoChildAgeTest", 2025,
        single({"wages": 5000}, birth_date="1960-12-31"), 0)

    # AgiLookupThresholdTest (2)
    add("2025_agi_threshold_23349", "AgiLookupThresholdTest", 2025,
        single({"wages": 20000, "unemployment": 3349}, kids=1), 4328)
    add("2025_agi_threshold_23350", "AgiLookupThresholdTest", 2025,
        single({"wages": 20000, "unemployment": 3350}, kids=1), 4324)

    # SeparatedSpouseTest (2)
    add("2025_separated_lived_apart_false", "SeparatedSpouseTest", 2025,
        _separated_household(False), 0)
    add("2025_separated_lived_apart_true", "SeparatedSpouseTest", 2025,
        _separated_household(True), 3409)

    # SelfEmploymentTest (7)
    add("2025_se_profit_10000", "SelfEmploymentTest", 2025,
        single({"self_employment": 10000}, kids=1), 3154, 9293.52)
    add("2025_se_profit_433", "SelfEmploymentTest", 2025,
        single({"self_employment": 433}), _table_credit(2025, "single", 0, 433), 433.0)
    add("2025_se_profit_434", "SelfEmploymentTest", 2025,
        single({"self_employment": 434}), _table_credit(2025, "single", 0, 403.34), 403.34)
    h_spouses = single(
        {"self_employment": 434},
        marital={"married_at_year_end": True, "spouse": "sp"},
        tax_return={"claims_as_qualifying_child": [], "joint_with": "sp"},
    )
    h_spouses["people"].append({
        "id": "sp", "age_at_end_of_year": 30, "income": {"self_employment": 433},
        "marital": {"married_at_year_end": True, "spouse": "you"},
    })
    h_spouses["living_together"] = [{"people": ["you", "sp"], "months": 12}]
    add("2025_se_spouses_434_433", "SelfEmploymentTest", 2025,
        h_spouses, _table_credit(2025, "mfj", 0, 836.34), 836.34)
    add("2025_se_wage_base_176000", "SelfEmploymentTest", 2025,
        single({"wages": 176000, "self_employment": 10000}), 0, 185859.89)
    add("2025_se_ss_wages_override_176100", "SelfEmploymentTest", 2025,
        single({"wages": 170000, "self_employment": 10000}, social_security_wages=176100), 0, 179866.09)
    add("2025_se_ss_wages_default_1000", "SelfEmploymentTest", 2025,
        single({"wages": 1000, "self_employment": 1000}),
        _table_credit(2025, "single", 0, 1929.35), 1929.35)

    # InvalidSsnChildTest (5)
    h_inv1 = single({"wages": 10000}, kids=1)
    h_inv1["people"][1]["valid_ssn"] = False
    add("2025_invalid_ssn_only_child", "InvalidSsnChildTest", 2025, h_inv1, 649)

    h_inv2 = single({"wages": 10000}, kids=1)
    h_inv2["people"][0]["age_at_end_of_year"] = 24
    h_inv2["people"][1]["valid_ssn"] = False
    add("2025_invalid_ssn_only_child_age_24", "InvalidSsnChildTest", 2025, h_inv2, 649)

    h_inv3 = single({"wages": 20000}, kids=1)
    h_inv3["people"][1]["valid_ssn"] = False
    add("2025_invalid_ssn_only_child_over_limit", "InvalidSsnChildTest", 2025, h_inv3, 0)

    h_inv4 = single({"wages": 12730}, kids=2)
    h_inv4["people"][1]["valid_ssn"] = False
    add("2025_invalid_ssn_one_valid_one_invalid", "InvalidSsnChildTest", 2025, h_inv4, 4328)

    add("2025_invalid_ssn_separated_spouse", "InvalidSsnChildTest", 2025,
        _separated_household(True, invalid_ssn=True), 649)

    # --- 2026 standalone class (3 cases) ---
    add("2026_inv_taxable_interest_12200", "Eitc2026BoundariesTest", 2026,
        single({"wages": 5000, "taxable_interest": 12200}, kids=1), 1709)
    add("2026_inv_taxable_interest_12201", "Eitc2026BoundariesTest", 2026,
        single({"wages": 5000, "taxable_interest": 12201}, kids=1), 0)
    add("2026_se_wage_base_184400", "Eitc2026BoundariesTest", 2026,
        single({"wages": 184400, "self_employment": 10000}), 0, 194259.89)

    # --- FullThresholdBoundarySweep2025And2026Test (214 cases) ---
    for year, cfg in _THRESHOLDS.items():
        for fs in ("single", "mfj"):
            for kids, threshold in cfg["phase_in_end"].items():
                for offset in (-1, 0, 1):
                    wages = threshold + offset
                    add(f"{year}_phase_in_end_{fs}_k{kids}_w{wages}", "phase_in_end", year,
                        _household(fs, {"wages": wages}, kids=kids),
                        _table_credit(year, fs, kids, wages))

        for fs in ("single", "mfj"):
            for kids, threshold in cfg["phase_out_start"][fs].items():
                for offset in (-1, 0, 1):
                    wages = threshold + offset
                    add(f"{year}_phase_out_start_{fs}_k{kids}_w{wages}", "phase_out_start", year,
                        _household(fs, {"wages": wages}, kids=kids),
                        _table_credit(year, fs, kids, wages))

        for fs in ("single", "mfj"):
            for kids, threshold in cfg["phase_out_end"][fs].items():
                for offset in (-1, 0, 1):
                    wages = threshold + offset
                    add(f"{year}_phase_out_end_{fs}_k{kids}_w{wages}", "phase_out_end", year,
                        _household(fs, {"wages": wages}, kids=kids),
                        _table_credit(year, fs, kids, wages))

        limit = cfg["investment_limit"]
        expected_allowed = _table_credit(year, "single", 1, 5000)
        for kind in ("taxable_interest", "tax_exempt_interest", "dividends"):
            for offset, expected in ((-1, expected_allowed), (0, expected_allowed), (1, 0)):
                add(f"{year}_inv_sweep_{kind}_{limit + offset}", "investment_income_limit", year,
                    single({"wages": 5000, kind: limit + offset}, kids=1), expected)
        add(f"{year}_inv_sweep_unemployment_{limit + 1}", "investment_income_limit", year,
            single({"wages": 5000, "unemployment": limit + 1}, kids=1), expected_allowed)

        expected_ok = _table_credit(year, "single", 0, 5000)
        for key, expected in (
            ("age_25_ok", expected_ok),
            ("age_25_no", 0),
            ("age_65_ok", expected_ok),
            ("age_65_no", 0),
        ):
            bday = cfg[key]
            add(f"{year}_age_sweep_{key}_{bday}", "no_child_age_cutoffs", year,
                single({"wages": 5000}, birth_date=bday), expected)

        base = cfg["se_wage_base"]
        for offset, deduction in ((-1, 133.97), (0, 133.91), (1, 133.91)):
            wages = base + offset
            expected_ei = round(wages + 10000 - deduction, 2)
            add(f"{year}_se_wage_base_w{wages}", "se_wage_base", year,
                single({"wages": wages, "self_employment": 10000}), 0, expected_ei)

    return cases


def collect_pension_gambling_cases() -> list[dict]:
    """The credit cases of EitcLimitsTest: $1 on each side of every EITC limit, by income type."""
    cases = []

    def add(group, year, fs, kids, income, earned):
        agi = sum(income.values())
        name = "_".join(f"{k}{v}" for k, v in income.items())
        cases.append({"id": f"{year}_{group}_{fs}_k{kids}_{name}", "group": group, "tax_year": year,
                      "household": _household(fs, income, kids=kids),
                      "expected_credit": _worksheet_a(year, fs, kids, earned, agi), "expected_ei": earned, "note": "",
                      "same_limit_as": f"{year}_{group}_{fs}_k{kids}_w{agi}"})  # the wages-only case, which has its label

    limits = EitcLimitsTest().limits
    for name in ("phase_out_start", "phase_out_end"):
        for year, fs, kids, amount in limits(name):
            wages = _THRESHOLDS[year]["phase_in_end"][kids]
            for kind in AGI_ONLY:
                add(name, year, fs, kids, {"wages": wages, kind: amount - wages}, wages)
            add(name, year, fs, kids, {DISABILITY: amount}, amount)
    for year, cfg in _THRESHOLDS.items():
        for kids, limit in cfg["phase_in_end"].items():
            for amount in (limit - 1, limit, limit + 1):
                add("phase_in_end", year, "single", kids, {DISABILITY: amount}, amount)
        for kind in AGI_ONLY:
            for amount in (cfg["investment_limit"] - 1, cfg["investment_limit"], cfg["investment_limit"] + 1):
                add("investment_income_limit", year, "single", 1, {"wages": 5000, kind: amount}, 5000)
    return cases


def compare_relatives() -> list[dict]:
    """The gross income limit for a qualifying relative, $1 on each side; PolicyEngine is told who the dependent is."""
    results = []
    for year, limit in {2025: 5200, 2026: 5300}.items():  # Rev. Proc. 2024-40 § 2.24, 2025-32 § 4.23
        cases = [(kind, amount) for kind in NEW for amount in (limit - 1, limit, limit + 1)]
        situation = {"people": {}, "tax_units": {}, "households": {}, "marital_units": {}, "families": {}}
        for i, (kind, amount) in enumerate(cases):
            you, mom = members = [f"you{i}", f"mom{i}"]
            situation["people"][you] = {"age": {year: 45}, "employment_income": {year: 40000}}
            situation["people"][mom] = {"age": {year: 70}, "is_tax_unit_dependent": {year: True}}
            _map_income(situation["people"][mom], {kind: amount}, year)
            for group in ("tax_units", "families"):
                situation[group][f"{group}{i}"] = {"members": members}
            situation["households"][f"h{i}"] = {"members": members, "state_name": {year: "TX"}}
            situation["marital_units"].update({f"mu_{m}": {"members": [m]} for m in members})
        sim = Simulation(situation=situation)
        ids = list(sim.populations["person"].ids)
        meets, income = (sim.calculate(v, year) for v in ("is_qualifying_relative_dependent", "dependent_gross_income"))
        for i, (kind, amount) in enumerate(cases):
            ours = evaluate_definitions(relative(kind, amount), year)["taxpayers"]["you"]["persons"]["mom"]["qualifying_relative"]
            at = ids.index(f"mom{i}")
            entry = {"id": f"{year}_relative_{kind}_{amount}", "tax_year": year, "expected": amount < limit,
                     "ours": ours["meets_gross_income_test"], "policyengine": bool(meets[at]),
                     "policyengine_gross_income": float(income[at])}
            assert entry["ours"] == entry["expected"] == entry["policyengine"], f"label this difference: {entry}"
            results.append(entry)
    return results


def _pe_age(person: dict, tax_year: int) -> tuple[int, bool]:
    """Return (age_for_pe, used_birth_year_fallback).

    PolicyEngine represents age as a numeric completed-years value with no
    birth_date input or day-before-birthday rule.
    """
    if "age_at_end_of_year" in person:
        return person["age_at_end_of_year"], False
    birth_year = int(person["birth_date"].split("-")[0])
    return tax_year - birth_year, True


def _map_income(person_pe: dict, income: dict, tax_year: int) -> None:
    if income.get("wages"):
        person_pe["employment_income"] = {tax_year: income["wages"]}
    if income.get("self_employment"):
        person_pe["self_employment_income"] = {tax_year: income["self_employment"]}
    if income.get("unemployment"):
        person_pe["unemployment_compensation"] = {tax_year: income["unemployment"]}
    if income.get("taxable_interest"):
        person_pe["taxable_interest_income"] = {tax_year: income["taxable_interest"]}
    if income.get("tax_exempt_interest"):
        person_pe["tax_exempt_interest_income"] = {tax_year: income["tax_exempt_interest"]}
    if income.get("dividends"):
        # ordinary_dividend_income sums qualified + non-qualified dividends;
        # PolicyEngine rejects setting sum-alias variables directly only if
        # needed, so set non_qualified_dividend_income (same EITC treatment).
        person_pe["non_qualified_dividend_income"] = {tax_year: income["dividends"]}
    if income.get("taxable_pension"):
        person_pe["taxable_private_pension_income"] = {tax_year: income["taxable_pension"]}
    if income.get("gambling_winnings"):
        person_pe["gambling_winnings"] = {tax_year: income["gambling_winnings"]}
    if income.get(DISABILITY):
        # gross income comes from the first, EITC earned income from the second
        person_pe["disability_benefits"] = {tax_year: income[DISABILITY]}
        person_pe["disability_benefits_before_minimum_retirement_age"] = {tax_year: income[DISABILITY]}


def build_batched_situation(cases: list[dict], tax_year: int) -> tuple[dict, list[str], dict[str, list[str]]]:
    """Build one PolicyEngine Situation containing all cases for tax_year."""
    situation: dict = {
        "people": {},
        "tax_units": {},
        "families": {},
        "marital_units": {},
        "households": {},
    }
    tu_ids: list[str] = []
    mapping_notes: dict[str, list[str]] = {}

    for case in cases:
        cid = case["id"]
        h = case["household"]
        notes: list[str] = []
        people_by_id = {p["id"]: p for p in h["people"]}
        you = people_by_id["you"]
        joint_with = you.get("tax_return", {}).get("joint_with")
        marital = you.get("marital", {})
        is_married = bool(marital.get("married_at_year_end"))
        is_mfs = is_married and not joint_with
        lived_apart = marital.get("lived_apart_from_spouse_last_6_months")

        pe_you_id = f"{cid}__you"
        tu_members = [pe_you_id]

        for p in h["people"]:
            pid = p["id"]
            pe_pid = f"{cid}__{pid}"
            if pid == "sp" and is_mfs:
                continue
            age_val, used_bday = _pe_age(p, tax_year)
            if used_bday:
                notes.append(f"birth_date {p['birth_date']} mapped to age={age_val} (tax_year - birth_year; PE has no birth_date)")
            person_pe: dict = {"age": {tax_year: age_val}}
            _map_income(person_pe, p.get("income", {}), tax_year)
            if "social_security_wages" in p:
                notes.append(
                    f"social_security_wages={p['social_security_wages']} has no separate PE input override; "
                    f"PE uses employment_income={p.get('income', {}).get('wages', 0)}"
                )
            if p.get("valid_ssn") is False:
                person_pe["ssn_card_type"] = {tax_year: "NONE"}
            if pid == "you" and is_mfs:
                person_pe["is_separated"] = {tax_year: True}
            situation["people"][pe_pid] = person_pe
            if pid != "you":
                tu_members.append(pe_pid)

        tu_id = f"{cid}__tu"
        tu_obj: dict = {"members": tu_members}
        if is_mfs:
            tu_obj["eitc_spouses_lived_apart_last_six_months"] = {tax_year: bool(lived_apart)}
            # PolicyEngine requires explicit marital separation note for MFS.
            notes.append(
                f"MFS mapped as separate tax unit with is_separated=True and "
                f"eitc_spouses_lived_apart_last_six_months={bool(lived_apart)}"
            )
        situation["tax_units"][tu_id] = tu_obj
        situation["families"][f"{cid}__fam"] = {"members": tu_members}

        if joint_with:
            sp_id = f"{cid}__{joint_with}"
            situation["marital_units"][f"{cid}__mu_you"] = {"members": [pe_you_id, sp_id]}
            for m in tu_members:
                if m not in (pe_you_id, sp_id):
                    situation["marital_units"][f"{cid}__mu_{m}"] = {"members": [m]}
        else:
            for m in tu_members:
                situation["marital_units"][f"{cid}__mu_{m}"] = {"members": [m]}

        situation["households"][f"{cid}__hh"] = {
            "members": tu_members,
            "state_name": {tax_year: "TX"},
        }
        tu_ids.append(tu_id)
        mapping_notes[cid] = notes

    return situation, tu_ids, mapping_notes


ALLOWED_LABELS = (
    "IRS table rounding",
    "PolicyEngine simplification",
    "PolicyEngine bug",
    "our bug",
)

OUR_BUG_CASES: dict[str, str] = {}

# PolicyEngine models age as completed years with no birth_date input, so it
# cannot apply the Pub. 596 Rule 11 day-before-birthday rule for Jan 1 births
# turning 25. (For age 65, Pub. 596 p. 17 uses the 65th birthday itself, so
# tax_year - birth_year matches age eligibility for Jan 1 age-65 births.)
PE_SIMPLIFICATION_BIRTH_DATE_CASES = {
    "2025_age_2001_01_01": (
        "PolicyEngine has no birth_date input or day-before-birthday rule (Pub. 596 "
        "(2025) Rule 11); mapping 2001-01-01 via tax_year - birth_year gives age 24 "
        "instead of 25, so PolicyEngine returns $0 instead of $384."
    ),
    "2025_age_sweep_age_25_ok_2001-01-01": (
        "PolicyEngine has no birth_date input or day-before-birthday rule (Pub. 596 "
        "(2025) Rule 11); mapping 2001-01-01 via tax_year - birth_year gives age 24 "
        "instead of 25, so PolicyEngine returns $0 instead of $384."
    ),
    "2026_age_sweep_age_25_ok_2002-01-01": (
        "PolicyEngine has no birth_date input or day-before-birthday rule (Pub. 596 "
        "(2026) Rule 11); mapping 2002-01-01 via tax_year - birth_year gives age 24 "
        "instead of 25, so PolicyEngine returns $0 instead of $384."
    ),
}

# Under Rev. Proc. 2024-40 § 2.06(1), Rev. Proc. 2025-32 § 4.06(1), Form 1040
# EIC Step 1 Q1, and the IRS EIC Table, the credit is $0 at or above the
# completed phaseout amount. PolicyEngine's eitc.py omits that cutoff (its
# eitc_agi_limit variable is documented as unused for EITC computations),
# leaving a $0.02-$0.06 residual from the continuous formula.
PE_BUG_COMPLETED_PHASEOUT_CASES = {
    "2025_phase_out_end_single_k2_w57310": (
        "At the 2025 completed phaseout amount ($57,310, Rev. Proc. 2024-40 § 2.06(1)), "
        "credit is $0 under Form 1040 EIC Step 1 and the EIC Table; PolicyEngine omits "
        "that cutoff and pays $0.02 (7152 - 0.2106*(57310 - 23350))."
    ),
    "2025_phase_out_end_single_k3_w61555": (
        "At the 2025 completed phaseout amount ($61,555, Rev. Proc. 2024-40 § 2.06(1)), "
        "credit is $0 under Form 1040 EIC Step 1 and the EIC Table; PolicyEngine omits "
        "that cutoff and pays $0.03 (8046 - 0.2106*(61555 - 23350))."
    ),
    "2025_phase_out_end_single_k4_w61555": (
        "At the 2025 completed phaseout amount ($61,555, Rev. Proc. 2024-40 § 2.06(1)), "
        "credit is $0 under Form 1040 EIC Step 1 and the EIC Table; PolicyEngine omits "
        "that cutoff and pays $0.03 (8046 - 0.2106*(61555 - 23350))."
    ),
    "2025_phase_out_end_mfj_k2_w64430": (
        "At the 2025 completed phaseout amount ($64,430, Rev. Proc. 2024-40 § 2.06(1)), "
        "credit is $0 under Form 1040 EIC Step 1 and the EIC Table; PolicyEngine omits "
        "that cutoff and pays $0.02 (7152 - 0.2106*(64430 - 30470))."
    ),
    "2025_phase_out_end_mfj_k3_w68675": (
        "At the 2025 completed phaseout amount ($68,675, Rev. Proc. 2024-40 § 2.06(1)), "
        "credit is $0 under Form 1040 EIC Step 1 and the EIC Table; PolicyEngine omits "
        "that cutoff and pays $0.03 (8046 - 0.2106*(68675 - 30470))."
    ),
    "2025_phase_out_end_mfj_k4_w68675": (
        "At the 2025 completed phaseout amount ($68,675, Rev. Proc. 2024-40 § 2.06(1)), "
        "credit is $0 under Form 1040 EIC Step 1 and the EIC Table; PolicyEngine omits "
        "that cutoff and pays $0.03 (8046 - 0.2106*(68675 - 30470))."
    ),
    "2026_phase_out_end_single_k1_w51593": (
        "At the 2026 completed phaseout amount ($51,593, Rev. Proc. 2025-32 § 4.06(1)), "
        "credit is $0 under Form 1040 EIC Step 1 and the EIC Table; PolicyEngine omits "
        "that cutoff and pays $0.06 (4427 - 0.1598*(51593 - 23890))."
    ),
    "2026_phase_out_end_mfj_k1_w58863": (
        "At the 2026 completed phaseout amount ($58,863, Rev. Proc. 2025-32 § 4.06(1)), "
        "credit is $0 under Form 1040 EIC Step 1 and the EIC Table; PolicyEngine omits "
        "that cutoff and pays $0.06 (4427 - 0.1598*(58863 - 31160))."
    ),
}


def label_credit_disagreement(case_id: str, ours: dict, pe: dict, expected_credit: int | None) -> tuple[str, str]:
    if case_id in OUR_BUG_CASES:
        return "our bug", OUR_BUG_CASES[case_id]
    if case_id in PE_SIMPLIFICATION_BIRTH_DATE_CASES:
        return "PolicyEngine simplification", PE_SIMPLIFICATION_BIRTH_DATE_CASES[case_id]
    if case_id in PE_BUG_COMPLETED_PHASEOUT_CASES:
        return "PolicyEngine bug", PE_BUG_COMPLETED_PHASEOUT_CASES[case_id]
    assert ours["credit"] == expected_credit, f"{case_id}: ours={ours['credit']} != expected={expected_credit}"
    assert ours["eligible"] == pe["eligible"], f"{case_id}: eligibility mismatch"
    assert ours["child_count"] == pe["child_count"], f"{case_id}: child_count mismatch"
    diff = round(ours["credit"] - pe["credit"], 2)
    assert abs(diff) <= 10, f"{case_id}: unexpected large diff {diff}"
    return (
        "IRS table rounding",
        f"IRS EIC Table (§ 32(f) $50-bracket midpoint/breakpoint/split rounded to whole dollars) "
        f"gives ${ours['credit']}; PolicyEngine continuous § 32(a)-(b) formula gives ${pe['credit']:.2f} "
        f"(diff ${diff:+.2f}).",
    )


def label_earned_income_disagreement(case_id: str, ours_ei: float, pe_ei: float) -> tuple[str, str]:
    if case_id == "2025_se_ss_wages_override_176100":
        return (
            "PolicyEngine simplification",
            f"PolicyEngine has no separate W-2 box 3 social_security_wages input override, so it uses "
            f"employment_income ($170,000) instead of $176,100 for the Social Security cap "
            f"(ours ${ours_ei:,.2f} vs PE ${pe_ei:,.2f}; credit agrees at $0).",
        )
    raise AssertionError(f"Unlabeled earned income disagreement: {case_id} ({ours_ei} vs {pe_ei})")


def run_comparison(cases: list[dict]) -> dict:
    results = []

    for year in (2025, 2026):
        year_cases = [c for c in cases if c["tax_year"] == year]
        situation, tu_ids, mapping_notes = build_batched_situation(year_cases, year)
        sim = Simulation(situation=situation)

        pe_eitc = sim.calculate("eitc", year)
        pe_ei = sim.calculate("eitc_earned_income", year)
        pe_agi = sim.calculate("adjusted_gross_income", year)
        pe_eligible = sim.calculate("eitc_eligible", year)
        pe_child_count = sim.calculate("eitc_child_count", year)
        pe_inv = sim.calculate("eitc_relevant_investment_income", year)
        pe_fs = sim.calculate("filing_status", year)

        entity_ids = list(sim.populations["tax_unit"].ids)
        id_to_idx = {eid: idx for idx, eid in enumerate(entity_ids)}

        for c in year_cases:
            cid = c["id"]
            ours_full = evaluate_eitc(c["household"], year)
            assert ours_full["refusals"] == [], ours_full["refusals"]
            ours = ours_full["eitc"]["you"]

            i = id_to_idx[f"{cid}__tu"]
            pe_val = {
                "credit": round(float(pe_eitc[i]), 2),
                "earned_income": round(float(pe_ei[i]), 2),
                "agi": round(float(pe_agi[i]), 2),
                "eligible": bool(pe_eligible[i]),
                "child_count": int(pe_child_count[i]),
                "investment_income": round(float(pe_inv[i]), 2),
                "filing_status": str(pe_fs.decode_to_str()[i]) if hasattr(pe_fs, "decode_to_str") else str(pe_fs[i]),
            }
            ours_val = {
                "credit": ours["credit"],
                "earned_income": ours["earned_income"],
                "agi": ours["agi"],
                "eligible": ours["eligible"],
                "child_count": len(ours["qualifying_children"]),
                "may_claim_without_qualifying_child": ours["may_claim_without_qualifying_child"],
            }

            credit_diff = round(ours_val["credit"] - pe_val["credit"], 2)
            ei_diff = round(ours_val["earned_income"] - pe_val["earned_income"], 2)
            agrees_credit = credit_diff == 0.0
            agrees_ei = abs(ei_diff) <= 0.01
            assert not agrees_ei or abs(ours_val["agi"] - pe_val["agi"]) <= 0.01, f"{cid}: AGI {ours_val['agi']} vs {pe_val['agi']}"

            label = None
            reason = None
            if not agrees_credit:
                label, reason = label_credit_disagreement(c.get("same_limit_as", cid), ours_val, pe_val, c["expected_credit"])
                assert label in ALLOWED_LABELS, f"Invalid label {label!r} for {cid}"

            ei_label = None
            ei_reason = None
            if not agrees_ei:
                ei_label, ei_reason = label_earned_income_disagreement(
                    cid, ours_val["earned_income"], pe_val["earned_income"]
                )
                assert ei_label in ALLOWED_LABELS, f"Invalid EI label {ei_label!r} for {cid}"

            entry = {
                "id": cid,
                "group": c["group"],
                "tax_year": year,
                "expected_credit": c["expected_credit"],
                "expected_ei": c["expected_ei"],
                "ours": ours_val,
                "policyengine": pe_val,
                "credit_diff": credit_diff,
                "earned_income_diff": ei_diff,
                "agrees_credit": agrees_credit,
                "agrees_earned_income": agrees_ei,
                "mapping_notes": mapping_notes[cid],
            }
            if label is not None:
                entry["label"] = label
                entry["reason"] = reason
            if ei_label is not None:
                entry["earned_income_label"] = ei_label
                entry["earned_income_reason"] = ei_reason
            results.append(entry)

    summary_by_year = {}
    overall_labels: Counter[str] = Counter()
    overall_ei_labels: Counter[str] = Counter()
    for year in (2025, 2026):
        yr = [r for r in results if r["tax_year"] == year]
        credit_agree = sum(1 for r in yr if r["agrees_credit"])
        ei_agree = sum(1 for r in yr if r["agrees_earned_income"])
        lbl_counts = Counter(r["label"] for r in yr if not r["agrees_credit"])
        ei_lbl_counts = Counter(r["earned_income_label"] for r in yr if not r["agrees_earned_income"])
        overall_labels.update(lbl_counts)
        overall_ei_labels.update(ei_lbl_counts)
        summary_by_year[str(year)] = {
            "total": len(yr),
            "credit_agree": credit_agree,
            "credit_disagree": len(yr) - credit_agree,
            "earned_income_agree": ei_agree,
            "earned_income_disagree": len(yr) - ei_agree,
            "credit_disagreements_by_label": {k: lbl_counts[k] for k in ALLOWED_LABELS if lbl_counts[k]},
            "earned_income_disagreements_by_label": {k: ei_lbl_counts[k] for k in ALLOWED_LABELS if ei_lbl_counts[k]},
        }

    return {
        "metadata": {
            "date": datetime.date.today().isoformat(),
            "rules_version": RULES_VERSION,
            "policyengine_us_version": importlib.metadata.version("policyengine-us"),
            "policyengine_core_version": importlib.metadata.version("policyengine-core"),
            "total_cases": len(results),
            "source_comparison_note": (
                "PolicyEngine (AGPL-3.0) is a comparison only; official IRS sources decide what is correct."
            ),
        },
        "summary_by_year": summary_by_year,
        "credit_disagreements_by_label": {k: overall_labels[k] for k in ALLOWED_LABELS if overall_labels[k]},
        "earned_income_disagreements_by_label": {k: overall_ei_labels[k] for k in ALLOWED_LABELS if overall_ei_labels[k]},
        "results": results,
    }


def main() -> None:
    new = "--pension-gambling" in sys.argv[1:]
    path = PENSION_GAMBLING_PATH if new else OUT_PATH
    report = run_comparison(collect_pension_gambling_cases() if new else collect_cases())
    if new:
        report["qualifying_relative_gross_income"] = compare_relatives()
        report["metadata"]["not_compared"] = "Tie-breakers: PolicyEngine does not decide between two people who claim the same child."
        print(f"qualifying relative: {len(report['qualifying_relative_gross_income'])} cases, all agree")
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    meta = report["metadata"]
    print(f"Wrote {path.name}")
    print(
        f"versions: policyengine-us={meta['policyengine_us_version']} "
        f"policyengine-core={meta['policyengine_core_version']} "
        f"RULES_VERSION={meta['rules_version']} date={meta['date']}"
    )

    for year in ("2025", "2026"):
        s = report["summary_by_year"][year]
        print(
            f"{year}: {s['credit_agree']}/{s['total']} credit exact agree "
            f"({s['credit_disagree']} disagree), "
            f"{s['earned_income_agree']}/{s['total']} earned_income agree | "
            f"labels={s['credit_disagreements_by_label']}"
        )
    print(f"Overall credit disagreements by label: {report['credit_disagreements_by_label']}")
    print(f"Overall earned_income disagreements by label: {report['earned_income_disagreements_by_label']}")


if __name__ == "__main__":
    main()
