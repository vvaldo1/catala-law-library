"""The household description every program reads (docs/PLAN.pdf, "How it's built").

A household is a JSON object:

  people: list of person objects (below), each with a unique "id".
  relationships: [{"person": id, "is": RELATIONSHIPS, "of": id,
                   "placed_by_authorized_agency": bool}]
      "person" is the RELATIONSHIP of "of" (e.g. kid is "child" of you).
      Nothing is inferred in reverse. placed_by_authorized_agency applies to
      foster_child only.
  living_together: [{"people": [id, id], "months": 0-12, "nights": 0-366,
                     "months_in_united_states": 0-12, "all_of_time_alive": bool,
                     "relationship_violates_local_law": bool}]
      Months in the tax year the two shared a main home, counting temporary
      absences as time together. all_of_time_alive: one of them was born or
      died during the year and they lived together all of the time alive.
      nights: nights the child slept in the other's home or company, with
      absences credited as Treas. Reg. § 1.152-4(d) directs; needed only
      when two parents compete for the same qualifying child.
      months_in_united_states: of those months, the months the shared home
      was in the United States (default: all; reported as assumed).
  homes: [{"members": [id, ...], "upkeep_paid_by": {id or party: amount}}]
      Cost of keeping up each home for the year and who paid it.
  custody: [{"child": id, "parents": [id, id],
             "parents_divorced_or_legally_separated": bool,
             "written_separation_agreement": bool,
             "parents_lived_apart_last_6_months": bool,
             "months_in_custody_of_parents": 0-12 (default 12),
             "custodial_parent_released_claim": bool (Form 8332 or similar),
             "pre_1985_agreement_allows_noncustodial": bool,
             "nights": [{"nights": n, "at_home_of": id, "with_parent": id,
                         "would_have_been_with": id, "after_emancipation": bool}]}]

Person:
  id; birth_date "YYYY-MM-DD" or age_at_end_of_year (one is required);
  died_on, emancipated_on: dates;
  us_citizen_or_national, us_resident, resident_of_canada_or_mexico,
  nonresident_alien, full_time_student, permanently_and_totally_disabled: bool;
  valid_ssn: SSN valid for the EITC under 26 U.S.C. § 32(m);
  claims_foreign_earned_income_exclusion: files Form 2555 (§ 32(c)(1)(C));
  months_main_home_in_united_states: 0-12;
  sheltered_workshop_income: amount;
  income: {INCOME_TYPES: amount}; any other type is refused.
      self_employment is net profit from the business (Schedule C line 31,
      Schedule F line 34; Schedule SE line 3), figured without the Schedule SE
      optional methods; losses are not supported.
      taxable_pension is the taxable part of pensions and annuities (Form 1040
      line 5b). disability_pension_before_minimum_retirement_age
      is taxable disability retirement pay from the employer's plan until that
      age (line 1h); left out beside a taxable_pension it counts as 0, reported
      in assumed. gambling_winnings are winnings in full, not from a trade or
      business (Schedule 1 line 8b).
  total_pension: all pension and annuity payments (Form 1099-R box 1). Without
      the taxable part, that part is a missing fact and nothing is calculated.
  self_employment_gross_income: gross income from the business (net sales minus
      cost of goods sold plus other business income), for gross income tests;
      default the self_employment net profit, reported in assumed.
  social_security_wages: wages for social security tax (W-2 box 3); default
      income.wages, reported in assumed when the person also has self_employment.
  agi: amount; for a joint return, the joint AGI on the filer who holds the return.
  marital: {married_at_year_end, spouse, legally_separated_under_decree,
            lived_apart_from_spouse_last_6_months, spouse_died_on,
            remarried_after_spouse_died, could_file_jointly_in_year_spouse_died,
            written_separation_agreement, same_household_as_spouse_at_year_end}
  tax_return: {files, required_to_file, only_to_claim_refund, joint_with,
               claims_as_qualifying_child: [id], form_8862_attached: bool}
      Present on the filer who holds the return; a joint spouse has none.
      Omitting claims_as_qualifying_child means it is unknown.
  support_received: [{provider: id or party, amount, kind: SUPPORT_KINDS,
                      household_total, household_size (shared_household_expense),
                      spent_on_support, benefits_whole_household,
                      kept_by_provider, foster_care_trade_or_business,
                      foster_care_mainly_for_charity, authorized_by: id}]
      "self" is the person's own funds.
  agency_determinations: {eitc_disallowance: {reason: "fraud" or
                              "reckless_or_intentional_disregard", years: [year]},
                          form_8862_required: {years: [year], scope:
                              "with_qualifying_child" or "any_claim"}}
      Accepted as decided by the agency, never decided here.

Amounts are whole or decimal dollars. Optional facts take the defaults below;
each default used is reported back as an assumption.
"""

from __future__ import annotations

import datetime
import json

INCOME_TYPES = ("wages", "self_employment", "unemployment", "taxable_interest",
                "tax_exempt_interest", "dividends", "taxable_pension",
                "disability_pension_before_minimum_retirement_age", "gambling_winnings")
DISABILITY_PENSION = "disability_pension_before_minimum_retirement_age"

RELATIONSHIPS = {
    "child": "Child", "stepchild": "Stepchild", "adopted_child": "AdoptedChild",
    "foster_child": "FosterChild", "grandchild": "DescendantOfChild",
    "sibling": "Sibling", "half_sibling": "HalfSibling", "stepsibling": "StepSibling",
    "niece_or_nephew": "NieceOrNephew",
    "grandniece_or_grandnephew": "DescendantOfNieceOrNephew",
    "parent": "Parent", "grandparent": "AncestorOfParent", "stepparent": "Stepparent",
    "aunt_or_uncle": "AuntOrUncle", "in_law": "InLaw", "spouse": "Spouse",
}

SUPPORT_KINDS = {
    "general": "General", "lodging": "Lodging",
    "shared_household_expense": "SharedHouseholdExpense", "capital_item": "CapitalItem",
    "foster_care_expense": "FosterCareExpense",
    "armed_forces_allotment": "ArmedForcesAllotment",
    "pre_1985_child_support": "Pre1985ChildSupport",
}

PARTIES = ("self", "government", "state", "agency", "other")

NOT_SUPPORTED = (  # user decision 2026-12-22: refused income was re-entered as another type
    "Do not enter it as another type and do not leave it out: tell the user that this income is not supported and that "
    "no credit was calculated"
)

TAXABLE_PART = "26 U.S.C. § 72(b), § 402(a)"

PERSON_DEFAULTS = {
    "us_citizen_or_national": True, "us_resident": True,
    "resident_of_canada_or_mexico": False, "nonresident_alien": False,
    "full_time_student": False, "permanently_and_totally_disabled": False,
    "sheltered_workshop_income": 0, "valid_ssn": True,
    "claims_foreign_earned_income_exclusion": False, "months_main_home_in_united_states": 12,
}
RETURN_DEFAULTS = {"files": True, "required_to_file": True, "only_to_claim_refund": False}
ITEM_DEFAULTS = {
    "kind": "general", "spent_on_support": True, "benefits_whole_household": False,
    "kept_by_provider": False, "foster_care_trade_or_business": False,
    "foster_care_mainly_for_charity": False, "household_total": 0, "household_size": 0,
    "authorized_by": None,
}
MARITAL_KEYS = {"married_at_year_end", "spouse", "legally_separated_under_decree",
                "lived_apart_from_spouse_last_6_months", "spouse_died_on",
                "remarried_after_spouse_died", "could_file_jointly_in_year_spouse_died",
                "written_separation_agreement", "same_household_as_spouse_at_year_end"}
PERSON_KEYS = set(PERSON_DEFAULTS) | {
    "id", "birth_date", "age_at_end_of_year", "died_on", "emancipated_on", "income", "agi",
    "social_security_wages", "self_employment_gross_income", "total_pension",
    "marital", "tax_return", "support_received", "agency_determinations"}
RETURN_KEYS = set(RETURN_DEFAULTS) | {"joint_with", "claims_as_qualifying_child", "form_8862_attached"}
CUSTODY_KEYS = {"child", "parents", "parents_divorced_or_legally_separated",
                "written_separation_agreement", "parents_lived_apart_last_6_months",
                "months_in_custody_of_parents", "custodial_parent_released_claim",
                "pre_1985_agreement_allows_noncustodial", "nights"}
NIGHT_KEYS = {"nights", "at_home_of", "with_parent", "would_have_been_with", "after_emancipation"}
AGENCY_KEYS = {"eitc_disallowance", "form_8862_required"}


class HouseholdError(ValueError):
    """The household description is malformed."""


def _check_keys(obj, allowed, where):
    if not isinstance(obj, dict):
        raise HouseholdError(f"{where}: expected an object")
    unknown = set(obj) - allowed
    if unknown:
        raise HouseholdError(f"{where}: unknown fields {sorted(unknown)}")


def _date(value, where):
    if value is None:
        return None
    try:
        return datetime.date.fromisoformat(value)
    except (TypeError, ValueError):
        raise HouseholdError(f"{where}: expected a date YYYY-MM-DD, got {value!r}") from None


def _amount(value, where):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise HouseholdError(f"{where}: expected a non-negative amount, got {value!r}")
    return value


def _nights(value, where):
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 366:
        raise HouseholdError(f"{where}: expected nights 0-366, got {value!r}")
    return value


def _months(value, where):
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 12:
        raise HouseholdError(f"{where}: expected months 0-12, got {value!r}")
    return value


class Household:
    """A validated household with lookups; build it with read()."""

    def __init__(self):
        self.people = {}
        self.order = []
        self.assumed = []
        self.refusals = []
        self.missing = []
        self._rel = {}
        self._together = {}
        self.homes = []
        self.custody = []

    def relationship(self, person, of):
        """(Catala Relationship code, placed_by_authorized_agency) of person to `of`."""
        return self._rel.get((person, of), ("NoRelationship", False))

    def together(self, a, b):
        """The living_together entry for a and b, or an empty one."""
        return self._together.get(frozenset((a, b)),
                                  {"months": 0, "nights": 0, "months_in_united_states": 0,
                                   "months_in_united_states_assumed": False,
                                   "all_of_time_alive": False,
                                   "relationship_violates_local_law": False})

    def home_of(self, person):
        return next((h for h in self.homes if person in h["members"]), None)


def read(data) -> Household:
    """Validate a household description and fill documented defaults."""
    _check_keys(data, {"people", "relationships", "living_together", "homes", "custody"}, "household")
    h = Household()
    people = data.get("people")
    if not isinstance(people, list) or not people:
        raise HouseholdError("household.people: expected a non-empty list")
    for raw in people:
        _check_keys(raw, PERSON_KEYS, "person")
        pid = raw.get("id")
        if not isinstance(pid, str) or not pid or pid in h.people or pid in PARTIES or "." in pid:
            raise HouseholdError(f"person id {pid!r} is missing, repeated, reserved or contains '.'")
        h.people[pid] = raw
        h.order.append(pid)
    for pid in h.order:
        h.people[pid] = _read_person(h, h.people[pid])
    for i, r in enumerate(data.get("relationships", [])):
        _check_keys(r, {"person", "is", "of", "placed_by_authorized_agency"}, "relationship")
        missing = [k for k in ("person", "is", "of") if r.get(k) is None]
        if missing:
            raise HouseholdError(
                f"relationship: relationships[{i}] {json.dumps(r)} is missing {', '.join(missing)}; expected "
                '{"person": "<id>", "is": "<relationship>", "of": "<id>"} '
                '("person" is the <relationship> of "of")'
            )
        _need_people(h, (r["person"], r["of"]), "relationship")
        if r["is"] not in RELATIONSHIPS:
            raise HouseholdError(f"relationship: unknown type {r['is']!r}")
        h._rel[(r["person"], r["of"])] = (RELATIONSHIPS[r["is"]], bool(r.get("placed_by_authorized_agency", False)))
    for t in data.get("living_together", []):
        _check_keys(t, {"people", "months", "nights", "months_in_united_states", "all_of_time_alive",
                        "relationship_violates_local_law"}, "living_together")
        pair = t.get("people")
        if not isinstance(pair, list) or len(pair) != 2 or pair[0] == pair[1]:
            raise HouseholdError("living_together.people: expected two different ids")
        _need_people(h, pair, "living_together")
        h._together[frozenset(pair)] = {
            "months": _months(t.get("months"), "living_together.months"),
            "nights": _nights(t["nights"], "living_together.nights") if "nights" in t else None,
            "months_in_united_states": _months(t.get("months_in_united_states", t.get("months")),
                                               "living_together.months_in_united_states"),
            "months_in_united_states_assumed": "months_in_united_states" not in t,
            "all_of_time_alive": bool(t.get("all_of_time_alive", False)),
            "relationship_violates_local_law": bool(t.get("relationship_violates_local_law", False))}
        entry = h._together[frozenset(pair)]
        if entry["months_in_united_states"] > entry["months"]:
            raise HouseholdError("living_together.months_in_united_states: more than months")
    for home in data.get("homes", []):
        _check_keys(home, {"members", "upkeep_paid_by"}, "home")
        _need_people(h, home.get("members") or [], "home.members")
        paid = home.get("upkeep_paid_by", {})
        _need_providers(h, paid, "home.upkeep_paid_by")
        h.homes.append({"members": list(home["members"]),
                        "upkeep_paid_by": {k: _amount(v, "home.upkeep_paid_by") for k, v in paid.items()}})
    for c in data.get("custody", []):
        h.custody.append(_read_custody(h, c))
    for pid in h.order:
        _check_links(h, pid)
    return h


def _need_people(h, ids, where):
    for i in ids:
        if i not in h.people:
            raise HouseholdError(f"{where}: unknown person {i!r}")


def _need_providers(h, ids, where):
    for i in ids:
        if i not in h.people and i not in PARTIES:
            raise HouseholdError(f"{where}: unknown person or party {i!r}")


def _read_person(h, raw):
    pid = raw["id"]
    p = dict(raw)
    if ("birth_date" in p) == ("age_at_end_of_year" in p):
        raise HouseholdError(f"{pid}: give exactly one of birth_date or age_at_end_of_year")
    if "birth_date" in p:
        p["birth_date"] = _date(p["birth_date"], f"{pid}.birth_date")
    elif isinstance(p["age_at_end_of_year"], bool) or not isinstance(p["age_at_end_of_year"], int) \
            or p["age_at_end_of_year"] < 0:
        raise HouseholdError(f"{pid}.age_at_end_of_year: expected a non-negative integer")
    p["died_on"] = _date(p.get("died_on"), f"{pid}.died_on")
    p["emancipated_on"] = _date(p.get("emancipated_on"), f"{pid}.emancipated_on")
    used = {k: v for k, v in PERSON_DEFAULTS.items() if k not in p}
    p.update(used)
    if used:
        h.assumed.append({"person": pid, "defaults": used})
    _amount(p["sheltered_workshop_income"], f"{pid}.sheltered_workshop_income")
    income = p.get("income", {})
    if not isinstance(income, dict):
        raise HouseholdError(f"{pid}.income: expected an object")
    for kind, amount in income.items():
        if kind not in INCOME_TYPES:
            h.refusals.append({"person": pid, "reason":
                               f"income type {kind!r} is not supported; Release 1 covers "
                               f"{', '.join(INCOME_TYPES)}. {NOT_SUPPORTED}"})
        else:
            _amount(amount, f"{pid}.income.{kind}")
    p["income"] = {k: income.get(k, 0) for k in INCOME_TYPES}
    if p["income"]["taxable_pension"] and DISABILITY_PENSION not in income:
        h.assumed.append({"person": pid, "defaults": {DISABILITY_PENSION: 0}})
    if "total_pension" in p:
        taxable = p["income"]["taxable_pension"] + p["income"][DISABILITY_PENSION]
        if _amount(p["total_pension"], f"{pid}.total_pension") < taxable:
            raise HouseholdError(f"{pid}.total_pension: {p['total_pension']} is less than its taxable part, {taxable}")
        if "taxable_pension" not in income and p["total_pension"] and not taxable:
            h.missing.append({"fact": f"{pid}.income.taxable_pension", "legal_test": TAXABLE_PART})
    if "self_employment_gross_income" in p:
        _amount(p["self_employment_gross_income"], f"{pid}.self_employment_gross_income")
    else:
        p["self_employment_gross_income"] = p["income"]["self_employment"]
        if p["income"]["self_employment"]:
            h.assumed.append({"person": pid, "defaults": {
                "self_employment_gross_income": p["income"]["self_employment"]}})
    if "social_security_wages" in p:
        _amount(p["social_security_wages"], f"{pid}.social_security_wages")
    else:
        p["social_security_wages"] = p["income"]["wages"]
        if p["income"]["self_employment"] and p["income"]["wages"]:
            h.assumed.append({"person": pid, "defaults": {"social_security_wages": p["income"]["wages"]}})
    if "agi" in p:
        if isinstance(p["agi"], bool) or not isinstance(p["agi"], (int, float)):
            raise HouseholdError(f"{pid}.agi: expected an amount")
    marital = p.get("marital", {})
    _check_keys(marital, MARITAL_KEYS, f"{pid}.marital")
    p["marital"] = {
        "married_at_year_end": bool(marital.get("married_at_year_end", False)),
        "spouse": marital.get("spouse"),
        "legally_separated_under_decree": bool(marital.get("legally_separated_under_decree", False)),
        "lived_apart_from_spouse_last_6_months": bool(marital.get("lived_apart_from_spouse_last_6_months", False)),
        "spouse_died_on": _date(marital.get("spouse_died_on"), f"{pid}.marital.spouse_died_on"),
        "remarried_after_spouse_died": bool(marital.get("remarried_after_spouse_died", False)),
        "could_file_jointly_in_year_spouse_died": bool(marital.get("could_file_jointly_in_year_spouse_died", False)),
        "written_separation_agreement": bool(marital.get("written_separation_agreement", False)),
        "same_household_as_spouse_at_year_end": marital.get("same_household_as_spouse_at_year_end"),
    }
    if "tax_return" in p:
        r = p["tax_return"]
        _check_keys(r, RETURN_KEYS, f"{pid}.tax_return")
        used = {k: v for k, v in RETURN_DEFAULTS.items() if k not in r}
        if used:
            h.assumed.append({"person": pid, "tax_return_defaults": used})
        claims = r.get("claims_as_qualifying_child")
        if claims is not None and (not isinstance(claims, list) or not all(isinstance(c, str) for c in claims)):
            raise HouseholdError(f"{pid}.tax_return.claims_as_qualifying_child: expected a list of ids")
        p["tax_return"] = {**RETURN_DEFAULTS, **r, "joint_with": r.get("joint_with"),
                           "claims_as_qualifying_child": claims,
                           "form_8862_attached": r.get("form_8862_attached")}
    items = []
    for item in p.get("support_received", []):
        _check_keys(item, set(ITEM_DEFAULTS) | {"provider", "amount"}, f"{pid}.support_received")
        it = {**ITEM_DEFAULTS, **item}
        if it["kind"] not in SUPPORT_KINDS:
            raise HouseholdError(f"{pid}.support_received: unknown kind {it['kind']!r}")
        _amount(it.get("amount"), f"{pid}.support_received.amount")
        _amount(it["household_total"], f"{pid}.support_received.household_total")
        items.append(it)
    p["support_received"] = items
    p["has_support_facts"] = "support_received" in raw
    agency = p.get("agency_determinations", {})
    _check_keys(agency, AGENCY_KEYS, f"{pid}.agency_determinations")
    for key, kinds in (("eitc_disallowance", ("fraud", "reckless_or_intentional_disregard")),
                       ("form_8862_required", ("with_qualifying_child", "any_claim"))):
        if key in agency:
            d = agency[key]
            field = "reason" if key == "eitc_disallowance" else "scope"
            _check_keys(d, {"years", field}, f"{pid}.agency_determinations.{key}")
            if d.get(field) not in kinds or not isinstance(d.get("years"), list) \
                    or not all(isinstance(y, int) and not isinstance(y, bool) for y in d["years"]):
                raise HouseholdError(f"{pid}.agency_determinations.{key}: expected {field} in {kinds} "
                                     f"and a list of years")
    p["agency_determinations"] = agency
    return p


def _check_links(h, pid):
    p = h.people[pid]
    spouse = p["marital"]["spouse"]
    if spouse is not None:
        _need_people(h, [spouse], f"{pid}.marital.spouse")
    r = p.get("tax_return")
    if r:
        if r["joint_with"] is not None:
            _need_people(h, [r["joint_with"]], f"{pid}.tax_return.joint_with")
            if h.people[r["joint_with"]].get("tax_return"):
                raise HouseholdError(f"{pid}: joint spouse {r['joint_with']!r} must not hold its own tax_return")
        _need_people(h, r["claims_as_qualifying_child"] or [], f"{pid}.tax_return.claims_as_qualifying_child")
    for item in p["support_received"]:
        _need_providers(h, [item["provider"]], f"{pid}.support_received.provider")
        if item["authorized_by"] is not None:
            _need_people(h, [item["authorized_by"]], f"{pid}.support_received.authorized_by")


def _read_custody(h, c):
    _check_keys(c, CUSTODY_KEYS, "custody")
    parents = c.get("parents")
    if not isinstance(parents, list) or len(parents) != 2 or parents[0] == parents[1]:
        raise HouseholdError("custody.parents: expected two different ids")
    _need_people(h, [c.get("child"), *parents], "custody")
    nights = []
    for n in c.get("nights", []):
        _check_keys(n, NIGHT_KEYS, "custody.nights")
        for k in ("at_home_of", "with_parent", "would_have_been_with"):
            if n.get(k) is not None and n[k] not in parents:
                raise HouseholdError(f"custody.nights.{k}: {n[k]!r} is not one of the parents")
        if isinstance(n.get("nights"), bool) or not isinstance(n.get("nights"), int) or n["nights"] < 0:
            raise HouseholdError("custody.nights.nights: expected a non-negative integer")
        nights.append({"nights": n["nights"], "at_home_of": n.get("at_home_of"),
                       "with_parent": n.get("with_parent"),
                       "would_have_been_with": n.get("would_have_been_with"),
                       "after_emancipation": bool(n.get("after_emancipation", False))})
    return {
        "child": c["child"], "parents": list(parents),
        "parents_divorced_or_legally_separated": bool(c.get("parents_divorced_or_legally_separated", False)),
        "written_separation_agreement": bool(c.get("written_separation_agreement", False)),
        "parents_lived_apart_last_6_months": bool(c.get("parents_lived_apart_last_6_months", False)),
        "months_in_custody_of_parents": _months(c.get("months_in_custody_of_parents", 12),
                                                "custody.months_in_custody_of_parents"),
        "custodial_parent_released_claim": bool(c.get("custodial_parent_released_claim", False)),
        "pre_1985_agreement_allows_noncustodial": bool(c.get("pre_1985_agreement_allows_noncustodial", False)),
        "nights": nights,
    }
