"""JSON schema of the calculate inputs: what the model receives, and what input_check validates against.

Field lists and allowed values come from laws.household. No numbers or ids from any case belong here.
"""

from __future__ import annotations

from laws.household import DISABILITY_PENSION, INCOME_TYPES, PARTIES, RELATIONSHIPS, SUPPORT_KINDS


class PersonId(dict):
    """Schema node of a string that must be the id of someone in people."""


class Party(dict):
    """Schema node of a string that must be a person id or a named party."""


class Date(dict):
    """Schema node of a YYYY-MM-DD string (no "format": the Gemini API rejects it)."""


def _obj(properties, required=(), description=None, extra=False):
    out = {"type": "object", **({"properties": properties} if properties else {}), "additionalProperties": extra}
    if required:
        out["required"] = list(required)
    if description:
        out["description"] = description
    return out


def _arr(items, description=None, **bounds):
    return {"type": "array", "items": items, **bounds, **({"description": description} if description else {})}


def _null(node, description=None):
    out = {"anyOf": [node, {"type": "null"}]}
    if description or node.get("description"):
        out["description"] = description or node["description"]
    return out


def _bool(description=None):
    return {"type": "boolean", **({"description": description} if description else {})}


def _int(low, high=None, description=None):
    return {"type": "integer", "minimum": low, **({"maximum": high} if high is not None else {}),
            **({"description": description} if description else {})}


def _amount(description="Dollars for the tax year."):
    return {"type": "number", "minimum": 0, "description": description}


def _enum(values):
    return {"type": "string", "enum": list(values)}


_UNKNOWN = "null if the user says it is unknown or leaves it open"

_INCOME_NOTES = {
    "self_employment": "Net profit.",
    "taxable_pension": "Taxable part of pensions and annuities, not of an IRA. If that part is unknown, leave it out and give "
                       f"total_pension on the person. Always say with {DISABILITY_PENSION} if it is disability pay.",
    DISABILITY_PENSION: "Taxable disability retirement pay from an employer's plan, before the employer's minimum retirement age: "
                        "earned income, kept out of taxable_pension. 0 if the user says the pension is not that; null if unknown.",
    "gambling_winnings": "Winnings in full, lotteries too; losses are never subtracted. A gambling business is self_employment.",
}
INCOME = _obj(
    {k: _null(_amount(_INCOME_NOTES[k])) if "pension" in k else _amount(_INCOME_NOTES.get(k, "Dollars for the tax year."))
     for k in INCOME_TYPES},
    description=(
        "Amount per income type. Also give any income type not listed here, under its own name: "
        "it is refused with a reason, never ignored. On a joint return both spouses need an entry. If only a couple's "
        'combined wages are known, put them on one spouse and give the other "income": {}; the credit is the same. '
        "self_employment must go on the person who earned it."
    ),
    extra=True,
)

TAX_RETURN = _obj(
    {
        "claims_as_qualifying_child": _null(_arr(PersonId(type="string")),
                                            "Ids of the children this filer claims; [] only if the question says this person claims no child; null if unknown. If the question does not say, leave it out."),
        "joint_with": _null(PersonId(type="string"), "Id of the spouse on a joint return."),
        "files": _bool("Default true."),
        "required_to_file": _bool("Default true."),
        "only_to_claim_refund": _bool("Default false."),
        "form_8862_attached": _null(_bool(), f"Form 8862 is attached to the return. Only after an IRS disallowance; {_UNKNOWN}."),
    },
    description="Put this on every person who files a return, except the spouse named in joint_with. "
                "Filing status is not an input: request program 'definitions' to get it.",
)

MARITAL = _obj(
    {
        "married_at_year_end": _bool("Default false."),
        "spouse": _null(PersonId(type="string"), "Id of the spouse."),
        "legally_separated_under_decree": _bool("Default false."),
        "lived_apart_from_spouse_last_6_months": _null(_bool(), "Lived apart from the spouse, in a different main home, during the "
                                                                f"last 6 months of the year. Default false; {_UNKNOWN}."),
        "written_separation_agreement": _bool("Default false."),
        "same_household_as_spouse_at_year_end": _null(_bool(), "Member of the same household as the spouse at the end of the year; "
                                                               f"{_UNKNOWN}."),
        "spouse_died_on": _null(Date(type="string"), "YYYY-MM-DD."),
        "remarried_after_spouse_died": _bool("Default false."),
        "could_file_jointly_in_year_spouse_died": _bool("Default false."),
    },
    description="Omit for a person who is not married or widowed.",
)

SUPPORT = _obj(
    {
        "provider": Party(type="string", description=f"A person id or one of: {', '.join(PARTIES)}."),
        "amount": _amount(),
        "kind": _enum(SUPPORT_KINDS),
        "household_total": _amount(),
        "household_size": _int(0),
        "spent_on_support": _bool(),
        "benefits_whole_household": _bool(),
        "kept_by_provider": _bool(),
        "foster_care_trade_or_business": _bool(),
        "foster_care_mainly_for_charity": _bool(),
        "authorized_by": _null(PersonId(type="string")),
    },
    ("provider", "amount"),
)

_YEARS = _arr({"type": "integer"})
AGENCY = _obj(
    {
        "eitc_disallowance": _obj(
            {"reason": _enum(("fraud", "reckless_or_intentional_disregard")), "years": _YEARS}, ("reason", "years")),
        "form_8862_required": _obj(
            {"scope": _enum(("with_qualifying_child", "any_claim")), "years": _YEARS}, ("scope", "years")),
    },
    description="Decisions the IRS has already made.",
)

PERSON = _obj(
    {
        "id": {"type": "string", "description": "Your own unique id for this person, without '.'."},
        "age_at_end_of_year": _int(0, description="Give this or birth_date, not both."),
        "birth_date": Date(type="string", description="YYYY-MM-DD. Give this or age_at_end_of_year, not both."),
        "income": INCOME,
        "tax_return": TAX_RETURN,
        "marital": MARITAL,
        "valid_ssn": _null(_bool(), f"Social security number valid for the EITC. Left out: counted as valid, and the answer names it as a condition; {_UNKNOWN}."),
        "full_time_student": _null(_bool(), f"Full-time student at a school during some part of 5 months of the year. Default false; {_UNKNOWN}."),
        "permanently_and_totally_disabled": _null(_bool(), f"Permanently and totally disabled at any time in the year. Default false; {_UNKNOWN}."),
        "us_citizen_or_national": _null(_bool(), f"Citizen or national of the United States. Default true; {_UNKNOWN}."),
        "us_resident": _null(_bool(), f"Resident of the United States. Default true; {_UNKNOWN}."),
        "resident_of_canada_or_mexico": _bool("Default false."),
        "nonresident_alien": _null(_bool(), f"Nonresident alien for any part of the year. Default false; {_UNKNOWN}."),
        "months_main_home_in_united_states": _null(
            _int(0, 12), "Months of the year this person's main home (principal place of abode) was in the United States; more than "
                         f"half the year is the test. Left out: counted as 12, and the answer names it as a condition; {_UNKNOWN}."),
        "claims_foreign_earned_income_exclusion": _null(_bool(), f"Files Form 2555 to exclude foreign earned income. Default false; {_UNKNOWN}."),
        "died_on": _null(Date(type="string"), "YYYY-MM-DD."),
        "emancipated_on": _null(Date(type="string"), "YYYY-MM-DD."),
        "agi": {"type": "number", "description": "Adjusted gross income, only if the user states it."},
        "social_security_wages": _amount("W-2 box 3. Default income.wages."),
        "self_employment_gross_income": _amount("Default income.self_employment."),
        "total_pension": _amount("All pension and annuity payments. Their taxable part goes in income.taxable_pension: asked for if it "
                                 "can change the answer, never assumed."),
        "sheltered_workshop_income": _amount(),
        "support_received": _arr(SUPPORT, "Support this person received, by provider."),
        "agency_determinations": AGENCY,
    },
    ("id",),
)

RELATIONSHIP = _obj(
    {
        "person": PersonId(type="string", description="Id of the person described, e.g. the child."),
        "is": _enum(RELATIONSHIPS),
        "of": PersonId(type="string", description="Id of the other person, e.g. the parent."),
        "placed_by_authorized_agency": _bool("foster_child only."),
    },
    ("person", "is", "of"),
    '{"person": "<id>", "is": "<relationship>", "of": "<id>"} ("person" is the <relationship> of "of")',
)

LIVING_TOGETHER = _obj(
    {
        "people": _arr(PersonId(type="string"), "Exactly two different ids.", minItems=2, maxItems=2),
        "months": _null(_int(0, 12), "Months of the tax year the two lived together in the same main home (principal place of "
                                       f"abode); more than half the year is the usual test; {_UNKNOWN}."),
        "nights": _null(_int(0, 366), "Nights the child spent with this person. Needed for each claimant when two "
                                      f"parents claim the same child; {_UNKNOWN}."),
        "months_in_united_states": _int(0, 12, "Of those months, the ones the shared home was in the United States. Default months."),
        "all_of_time_alive": _bool("One was born or died in the year and they lived together all of the time alive."),
        "relationship_violates_local_law": _bool("Default false."),
    },
    ("people", "months"),
    "One entry per pair of people.",
)

HOME = _obj(
    {
        "members": _arr(PersonId(type="string")),
        "upkeep_paid_by": _obj({}, extra=_amount(),
                               description=f"Amount paid by each person id or one of: {', '.join(PARTIES)}."),
    },
    ("members",),
)

NIGHT_BLOCK = _obj(
    {
        "nights": _int(0),
        "at_home_of": _null(PersonId(type="string")),
        "with_parent": _null(PersonId(type="string")),
        "would_have_been_with": _null(PersonId(type="string")),
        "after_emancipation": _bool(),
    },
    ("nights",),
)

CUSTODY = _obj(
    {
        "child": PersonId(type="string"),
        "parents": _arr(PersonId(type="string"), "Exactly two different ids.", minItems=2, maxItems=2),
        "parents_divorced_or_legally_separated": _bool(),
        "written_separation_agreement": _bool(),
        "parents_lived_apart_last_6_months": _bool(),
        "months_in_custody_of_parents": _int(0, 12, "Default 12."),
        "custodial_parent_released_claim": _bool("Form 8332 or similar."),
        "pre_1985_agreement_allows_noncustodial": _bool(),
        "nights": _arr(NIGHT_BLOCK),
    },
    ("child", "parents"),
)

HOUSEHOLD_SCHEMA = _obj(
    {
        "people": _arr(PERSON, "Everyone who files, is a spouse, or is claimed.", minItems=1),
        "relationships": _arr(RELATIONSHIP, "One entry for each child and each person who claims that child."),
        "living_together": _arr(LIVING_TOGETHER, "One entry for each child and each person who claims that child."),
        "homes": _arr(HOME, "Who paid to keep up each home; needed for head of household."),
        "custody": _arr(CUSTODY, "Divorced or separated parents only."),
    },
    ("people",),
    "Enter a fact only if the question states it; otherwise leave it out or mark it unknown. Never fill in a guess.",
)

PROGRAMS_SCHEMA = _arr(
    _enum(("definitions", "eitc")),
    "definitions: filing status, dependents and who may claim each child. eitc: the credit. Anything else is refused.",
    minItems=1,
)
PERIOD_SCHEMA = {"type": "integer", "description": "The tax year."}
STATE_SCHEMA = _null({"type": "string"}, "Omit: only federal rules are covered.")
UNKNOWN_FACTS_SCHEMA = _null(
    _arr({"type": "string"}),
    'Facts the user does not know, each naming the person: "<person_id>.<field>" or '
    '"<person_id>.living_together.<person_id>.months". The result then has one branch per value.',
)


def advertise_required(server, names):
    """Show calculate's arguments as required. Their defaults only let the tool itself report one that is left out."""
    parameters = server._tool_manager.get_tool("calculate").parameters
    parameters["required"] = list(names)
    for name in names:
        parameters["properties"][name].pop("default", None)
