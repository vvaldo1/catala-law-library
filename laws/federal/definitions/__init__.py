"""Federal tax definitions (26 U.S.C. §§ 2, 152) for one household and tax year.

evaluate_definitions(household, tax_year) maps a household description
(laws/household.py) into the Catala scopes generated from definitions.catala_en
and returns their results. Every legal test is decided in Catala; this module
only looks up facts, calls scopes in dependency order and collects outputs.
Never imports PolicyEngine.
"""

from __future__ import annotations

from functools import cache

from laws import COVERAGE, RULES_VERSION
from laws import household as household_schema
from laws.catala_runtime_path import ensure_catala_runtime

ensure_catala_runtime()

from catala_runtime import Array, Bool, Date, Integer, Money, Unit  # noqa: E402

from laws.federal.payroll import self_employment_tax  # noqa: E402

from .generated import definitions as C  # noqa: E402

HouseholdError = household_schema.HouseholdError

_STATUS = {
    "Single": "single", "MarriedFilingJointly": "married_filing_jointly",
    "MarriedFilingSeparately": "married_filing_separately", "HeadOfHousehold": "head_of_household",
    "QualifyingSurvivingSpouse": "qualifying_surviving_spouse",
}


def _enum(cls, code, payload=None):
    return cls(getattr(cls.Code, code), Unit() if payload is None else payload)


def _date(d):
    return Date((d.year, d.month, d.day))


def _opt_date(d):
    return _enum(C.OptionalDate, "NoDate") if d is None else _enum(C.OptionalDate, "OnDate", _date(d))


def _money(amount):
    return Money(str(amount))


def _dollars(m):
    cents = int(m)
    return cents // 100 if cents % 100 == 0 else cents / 100


def _rel(code):
    return _enum(C.Relationship, code)


def _flags(scope_result, names):
    return {n: bool(getattr(scope_result, n)) for n in names}


def evaluate_definitions(household: dict, tax_year: int) -> dict:
    """Definitions results for every taxpayer and person in the household.

    Raises HouseholdError for a malformed description. Unsupported situations
    come back as refusals with their reason and no other results; so does a
    pension given only in total, as a missing fact.
    """
    h = household_schema.read(household)
    period = C.TaxPeriod(tax_year=Integer(tax_year), year_start=Date((tax_year, 1, 1)),
                         year_end=Date((tax_year, 12, 31)))
    out = {"tax_year": tax_year, "rules_version": RULES_VERSION,
           "coverage": {m: list(COVERAGE[m]) for m in ("definitions", "payroll")}, "refusals": list(h.refusals),
           "missing_facts": [], "assumed": h.assumed}
    if not bool(C.rules_coverage(C.RulesCoverageIn(period_in=period)).year_supported):
        out["refusals"].append({"reason": f"tax year {tax_year} is outside the years the definitions cover "
                                          f"({', '.join(map(str, COVERAGE['definitions']))}) "
                                          f"in rules version {RULES_VERSION}"})
    out["missing_facts"] += h.missing
    if out["refusals"] or h.missing:
        return out
    try:
        out.update(_Evaluation(h, period, out["missing_facts"]).results())
    except _Refusal as r:
        out["refusals"].append({"reason": str(r)})
    return out


class _Refusal(Exception):
    pass


class _Evaluation:
    def __init__(self, h, period, missing):
        self.h = h
        self.period = period
        self.tax_year = int(period.tax_year)
        self.missing = missing
        self.units = {pid: p["tax_return"]["joint_with"]
                      for pid, p in h.people.items() if p.get("tax_return")}
        self.released_to = set()
        self.released_by = set()
        self.claims = {}
        self.claims_eitc = {}
        self.support = cache(self._support)
        self.qc = cache(self._qc)
        self.qr = cache(self._qr)
        self.dep = cache(self._dep)
        self.facts = cache(self._facts)
        self.claimable = cache(self._claimable)
        self.counts = cache(self._counts)

    # --- lookups ---

    def members(self, unit):
        spouse = self.units[unit]
        return (unit,) if spouse is None else (unit, spouse)

    def unit_of(self, pid):
        return next((u for u in self.units if pid in self.members(u)), None)

    def pairs(self):
        return [(u, p) for u in self.units for p in self.h.order if p not in self.members(u)]

    def rel(self, person, of):
        return self.h.relationship(person, of) if of is not None else ("NoRelationship", False)

    def months(self, a, b):
        return self.h.together(a, b)["months"] if b is not None else 0

    def us_months(self, a, b):
        return self.h.together(a, b)["months_in_united_states"] if b is not None else 0

    def qualifying_child_of_another_for_eitc(self, pid):
        others = [self.other_taxpayer(u, bool(self.qc(u, pid).is_qualifying_child_for_eitc))
                  for u in self.units if pid not in self.members(u)]
        return bool(C.claimable_by_other_taxpayer(C.ClaimableByOtherTaxpayerIn(
            period_in=self.period, person_joint_return_in=self.joint_input(pid),
            others_in=Array(others))).claimable)

    def nights(self, a, b):
        return self.h.together(a, b)["nights"] if b is not None else 0

    def note_missing(self, fact, test):
        entry = {"fact": fact, "legal_test": test}
        if entry not in self.missing:
            self.missing.append(entry)

    def agi(self, unit):
        """AGI of the return held by unit: stated, or computed from Release 1 income."""
        if "agi" in self.h.people[unit]:
            return self.h.people[unit]["agi"]
        members = self.members(unit) if unit in self.units else (unit,)
        return sum(int(self.facts(m).agi_from_income) for m in members) / 100

    def self_employment(self, pid):
        return self_employment_tax(self.h.people[pid], self.tax_year)

    def joint_input(self, pid):
        unit = self.unit_of(pid)
        r = self.h.people[unit]["tax_return"] if unit else None
        joint = bool(r and r["files"] and self.units[unit] is not None)
        return C.JointReturnInput(
            files_joint_return=Bool(joint),
            required_to_file=Bool(joint and r["required_to_file"]),
            only_to_claim_refund=Bool(joint and r["only_to_claim_refund"]))

    def other_taxpayer(self, unit, basis):
        r = self.h.people[unit]["tax_return"]
        return C.OtherTaxpayer(basis=Bool(basis), required_to_file=Bool(r["required_to_file"]),
                               files_return=Bool(r["files"]),
                               only_to_claim_refund=Bool(r["only_to_claim_refund"]))

    # --- Catala scopes ---

    def _facts(self, pid):
        p = self.h.people[pid]
        age = (_enum(C.AgeFact, "Born", C.Birth(birth_date=_date(p["birth_date"]), birth_year=Integer(p["birth_date"].year)))
               if p.get("birth_date")
               else _enum(C.AgeFact, "StatedAge", Integer(p["age_at_end_of_year"])))
        inc = dict(p["income"], self_employment_gross_income=p["self_employment_gross_income"])
        return C.person_facts(C.PersonFactsIn(
            period_in=self.period, age_fact_in=age, died_on_in=_opt_date(p["died_on"]),
            income_in=C.Income(**{k: _money(v) for k, v in inc.items()}),
            self_employment_tax_deduction_in=self.self_employment(pid).deduction))

    def _support(self, payer_ids, pid):
        items = []
        for it in self.h.people[pid]["support_received"]:
            prov = it["provider"]
            prov_rel = self.h.relationship(pid, prov)[0] if prov in self.h.people else "NoRelationship"
            items.append(C.SupportItem(
                amount=_money(it["amount"]),
                kind=_enum(C.SupportKind, household_schema.SUPPORT_KINDS[it["kind"]]),
                from_taxpayer=Bool(prov in payer_ids), from_person_self=Bool(prov == "self"),
                provider_relationship=_rel(prov_rel),
                authorized_by_taxpayer=Bool(it["authorized_by"] in payer_ids),
                household_total=_money(it["household_total"]),
                household_size=Integer(it["household_size"]),
                spent_on_support=Bool(it["spent_on_support"]),
                benefits_whole_household=Bool(it["benefits_whole_household"]),
                kept_by_provider=Bool(it["kept_by_provider"]),
                foster_care_trade_or_business=Bool(it["foster_care_trade_or_business"]),
                foster_care_mainly_for_charity=Bool(it["foster_care_mainly_for_charity"])))
        return C.support_test(C.SupportTestIn(period_in=self.period, items_in=Array(items)))

    def _qc(self, unit, pid):
        spouse = self.units[unit]
        p = self.h.people[pid]
        rel_t, placed_t = self.rel(pid, unit)
        rel_s, placed_s = self.rel(pid, spouse)
        f = self.facts(pid)
        if not p["has_support_facts"]:
            self.note_missing(f"{pid}.support_received", "26 U.S.C. § 152(c)(1)(D), § 152(d)(1)(C)")
        return C.qualifying_child_test(C.QualifyingChildTestIn(period_in=self.period, info_in=C.QualifyingChildInput(
            relationship_to_taxpayer=_rel(rel_t), relationship_to_spouse=_rel(rel_s),
            placed_by_authorized_agency=Bool(placed_t or placed_s),
            child_age=f.age_at_end_of_year, taxpayer_age=self.facts(unit).age_at_end_of_year,
            spouse_age=self.facts(spouse).age_at_end_of_year if spouse else Integer(0),
            filing_joint_return=Bool(spouse is not None),
            is_full_time_student=Bool(p["full_time_student"]),
            is_permanently_and_totally_disabled=Bool(p["permanently_and_totally_disabled"]),
            months_with_taxpayer=Integer(self.months(pid, unit)),
            months_with_spouse=Integer(self.months(pid, spouse)),
            months_with_taxpayer_in_united_states=Integer(self.us_months(pid, unit)),
            months_with_spouse_in_united_states=Integer(self.us_months(pid, spouse)),
            born_or_died_during_year=Bool(bool(f.born_during_year) or bool(f.died_during_year)),
            lived_with_taxpayer_all_of_time_alive=Bool(self.all_alive(pid, unit)),
            provided_over_half_own_support=self.support(self.members(unit), pid).person_provided_over_half_own,
            joint_return=self.joint_input(pid))))

    def all_alive(self, pid, unit):
        return any(self.h.together(pid, m)["all_of_time_alive"] for m in self.members(unit))

    def _counts(self, unit):
        no_joint = C.JointReturnInput(files_joint_return=Bool(False), required_to_file=Bool(False),
                                      only_to_claim_refund=Bool(False))
        return bool(C.claimable_by_other_taxpayer(C.ClaimableByOtherTaxpayerIn(
            period_in=self.period, person_joint_return_in=no_joint,
            others_in=Array([self.other_taxpayer(unit, True)]))).claimable)

    def _qr(self, unit, pid):
        spouse = self.units[unit]
        p = self.h.people[pid]
        rel_t, placed_t = self.rel(pid, unit)
        rel_s, placed_s = self.rel(pid, spouse)
        others = [self.other_taxpayer(u, bool(self.qc(u, pid).is_qualifying_child))
                  for u in self.units if u != unit and pid not in self.members(u)]
        f = self.facts(pid)
        return C.qualifying_relative_test(C.QualifyingRelativeTestIn(period_in=self.period, info_in=C.QualifyingRelativeInput(
            relationship_to_taxpayer=_rel(rel_t), relationship_to_spouse=_rel(rel_s),
            placed_by_authorized_agency=Bool(placed_t or placed_s),
            filing_joint_return=Bool(spouse is not None),
            months_with_taxpayer=Integer(self.months(pid, unit)),
            months_with_spouse=Integer(self.months(pid, spouse)),
            born_or_died_during_year=Bool(bool(f.born_during_year) or bool(f.died_during_year)),
            lived_with_taxpayer_all_of_time_alive=Bool(self.all_alive(pid, unit)),
            relationship_violates_local_law=Bool(any(
                self.h.together(pid, m)["relationship_violates_local_law"] for m in self.members(unit))),
            is_qc_of_taxpayer=self.qc(unit, pid).is_qualifying_child,
            is_qc_of_another_taxpayer=C.claimable_by_other_taxpayer(C.ClaimableByOtherTaxpayerIn(
                period_in=self.period, person_joint_return_in=self.joint_input(pid),
                others_in=Array(others))).claimable,
            gross_income=f.gross_income,
            sheltered_workshop_income=_money(p["sheltered_workshop_income"]),
            is_permanently_and_totally_disabled=Bool(p["permanently_and_totally_disabled"]),
            taxpayer_provided_over_half_support=self.support(self.members(unit), pid).taxpayer_provided_over_half)))

    def _claimable(self, pid):
        others = [self.other_taxpayer(u, bool(self.qc(u, pid).is_qualifying_child)
                                      or bool(self.qr(u, pid).is_qualifying_relative))
                  for u in self.units if pid not in self.members(u)]
        return C.claimable_by_other_taxpayer(C.ClaimableByOtherTaxpayerIn(
            period_in=self.period, person_joint_return_in=self.joint_input(pid), others_in=Array(others)))

    def unit_claimable(self, unit):
        return Bool(any(bool(self.claimable(m).claimable) for m in self.members(unit)))

    def _dep(self, unit, pid):
        p = self.h.people[pid]
        qr = self.qr(unit, pid)
        return C.dependent_test(C.DependentTestIn(period_in=self.period, info_in=C.DependentInput(
            taxpayer_can_be_claimed_as_dependent=self.unit_claimable(unit),
            citizen_resident=C.CitizenResidentInput(
                is_us_citizen_or_national=Bool(p["us_citizen_or_national"]),
                is_us_resident=Bool(p["us_resident"]),
                is_canada_or_mexico_resident=Bool(p["resident_of_canada_or_mexico"]),
                relationship=_rel(self.rel(pid, unit)[0]),
                months_with_taxpayer=Integer(self.months(pid, unit)),
                taxpayer_is_us_citizen_or_national=Bool(self.h.people[unit]["us_citizen_or_national"])),
            joint_return=self.joint_input(pid),
            is_qualifying_child=Bool(self.claims.get(pid, {}).get("winner") == unit),
            is_qualifying_relative=qr.is_qualifying_relative,
            meets_qr_tests_except_support=qr.meets_all_but_support_test,
            released_to_taxpayer_under_152e=Bool((unit, pid) in self.released_to),
            released_by_taxpayer_under_152e=Bool((unit, pid) in self.released_by))))

    # --- tie-breakers (26 U.S.C. § 152(c)(4)) ---

    def claimant(self, unit, pid, claims, competing=True):
        spouse = self.units[unit]
        return C.ClaimantInfo(
            relationship_of_child=_rel(self.rel(pid, unit)[0]),
            relationship_of_child_to_spouse=_rel(self.rel(pid, spouse)[0]),
            claims_child=Bool(claims), can_be_claimed_as_dependent=self.unit_claimable(unit),
            agi=_money(self.agi(unit) if competing else 0),
            nights_with_child=Integer(self.nights(pid, unit) or 0),
            nights_with_child_spouse=Integer(self.nights(pid, spouse) or 0))

    def absent_claimant(self):
        return C.ClaimantInfo(
            relationship_of_child=_rel("NoRelationship"), relationship_of_child_to_spouse=_rel("NoRelationship"),
            claims_child=Bool(False), can_be_claimed_as_dependent=Bool(False), agi=_money(0),
            nights_with_child=Integer(0), nights_with_child_spouse=Integer(0))

    def tie_break(self, pid, test_name):
        cands = [u for u in self.units if pid not in self.members(u)
                 and bool(getattr(self.qc(u, pid), test_name)) and self.counts(u)]
        if not cands:
            return None
        if len(cands) > 2:
            raise _Refusal(f"{pid} is a qualifying child of {len(cands)} taxpayers; tie-breakers among "
                           f"more than two claimants are not supported")
        if len(cands) == 1:
            r = C.tie_breaker(C.TieBreakerIn(period_in=self.period, a_in=self.claimant(cands[0], pid, True, competing=False),
                                             b_in=self.absent_claimant()))
            return {"candidates": cands, "winner": cands[0] if r.winner.code.name == "ClaimantA" else None,
                    "may_claim_if_others_do_not": {cands[0]: bool(r.a_may_claim_if_b_does_not)}}
        a, b = cands
        claims = [self.h.people[u]["tax_return"]["claims_as_qualifying_child"] for u in cands]
        for u, c in zip(cands, claims):
            if c is None:
                self.note_missing(f"{u}.tax_return.claims_as_qualifying_child", "26 U.S.C. § 152(c)(4)")
        r = C.tie_breaker(C.TieBreakerIn(period_in=self.period,
                                         a_in=self.claimant(a, pid, pid in (claims[0] or [])),
                                         b_in=self.claimant(b, pid, pid in (claims[1] or []))))
        winner = {"ClaimantA": a, "ClaimantB": b}.get(r.winner.code.name)
        if None in claims:
            winner = None
        if bool(r.compares_nights):
            for who in [w for u in cands for w in (u, self.units[u]) if w is not None]:
                if self.nights(pid, who) is None:
                    self.note_missing(f"{who}.living_together.{pid}.nights", "26 U.S.C. § 152(c)(4)(B)(i)")
                    winner = None
        return {"candidates": cands, "winner": winner,
                "may_claim_if_others_do_not": {a: bool(r.a_may_claim_if_b_does_not),
                                               b: bool(r.b_may_claim_if_a_does_not)}}

    # --- custody (26 U.S.C. § 152(e)) ---

    def custody(self, c):
        a, b = c["parents"]
        child = c["child"]
        side = {a: "FirstParent", b: "SecondParent"}

        def s(x):
            return _enum(C.ParentSide, side.get(x, "NeitherParent"))
        blocks = [C.NightBlock(nights=Integer(n["nights"]), at_home_of=s(n["at_home_of"]),
                               with_parent=s(n["with_parent"]),
                               would_have_been_with=s(n["would_have_been_with"]),
                               after_emancipation=Bool(n["after_emancipation"])) for n in c["nights"]]
        sup_a = self.support((a,), child)
        r = C.custodial_parent_determination(C.CustodialParentDeterminationIn(period_in=self.period, info_in=C.CustodyInput(
            parents_divorced_or_legally_separated=Bool(c["parents_divorced_or_legally_separated"]),
            written_separation_agreement=Bool(c["written_separation_agreement"]),
            parents_lived_apart_last_6_months=Bool(c["parents_lived_apart_last_6_months"]),
            months_in_custody_of_parents=Integer(c["months_in_custody_of_parents"]),
            emancipated_on=_opt_date(self.h.people[child]["emancipated_on"]),
            nights=Array(blocks),
            first_parent_agi=_money(self.agi(self.unit_of(a) or a)),
            second_parent_agi=_money(self.agi(self.unit_of(b) or b)),
            first_parent_support=sup_a.by_taxpayer,
            second_parent_support=self.support((b,), child).by_taxpayer,
            parents_provided_over_half_support=sup_a.parents_provided_over_half,
            custodial_parent_released_claim=Bool(c["custodial_parent_released_claim"]),
            pre_1985_agreement_allows_noncustodial=Bool(c["pre_1985_agreement_allows_noncustodial"]))))
        custodial = {"FirstParent": a, "SecondParent": b}.get(r.custodial_parent.code.name)
        if bool(r.noncustodial_may_claim_as_dependent):
            noncustodial = b if custodial == a else a
            self.released_to.add((self.unit_of(noncustodial), child))
            self.released_by.add((self.unit_of(custodial), child))
        return child, {
            "special_rule_applies": bool(r.special_rule_applies),
            "in_custody_over_half_year": bool(r.in_custody_over_half_year),
            "custodial_parent": custodial,
            "credited_nights": {a: int(r.credited_nights_first), b: int(r.credited_nights_second)},
            "noncustodial_may_claim_as_dependent": bool(r.noncustodial_may_claim_as_dependent),
        }

    # --- head of household and filing status (26 U.S.C. § 2) ---

    def upkeep(self, home, payer_ids):
        if home is None:
            return _money(0), _money(0)
        paid = home["upkeep_paid_by"]
        return (_money(sum(v for k, v in paid.items() if k in payer_ids)), _money(sum(paid.values())))

    def hoh_person(self, unit, pid):
        dep = self.dep(unit, pid)
        f = self.facts(pid)
        by_tp, total = self.upkeep(self.h.home_of(pid), self.members(unit))
        return C.hoh_qualifying_person(C.HohQualifyingPersonIn(period_in=self.period, info_in=C.HohPersonInput(
            relationship=_rel(self.rel(pid, unit)[0]),
            treated_as_qualifying_child=Bool(self.claims.get(pid, {}).get("winner") == unit),
            person_married_at_year_end=Bool(self.h.people[pid]["marital"]["married_at_year_end"]),
            passes_joint_return_test=dep.passes_joint_return_test,
            passes_citizen_resident_test=dep.passes_citizen_resident_test,
            is_qualifying_relative=self.qr(unit, pid).is_qualifying_relative,
            can_claim_as_dependent=dep.can_claim_as_dependent,
            months_with_taxpayer=Integer(self.months(pid, unit)),
            born_or_died_during_year=Bool(bool(f.born_during_year) or bool(f.died_during_year)),
            lived_with_taxpayer_all_of_time_alive=Bool(self.all_alive(pid, unit)),
            persons_home_upkeep_by_taxpayer=by_tp, persons_home_upkeep_total=total)))

    def filing_status(self, unit, hoh_results):
        p = self.h.people[unit]
        m = p["marital"]
        spouse = m["spouse"]
        by_tp, total = self.upkeep(self.h.home_of(unit), self.members(unit))
        return C.filing_status_determination(C.FilingStatusDeterminationIn(period_in=self.period, info_in=C.FilingStatusInput(
            is_married_at_yearend=Bool(m["married_at_year_end"]),
            legally_separated_under_decree=Bool(m["legally_separated_under_decree"]),
            spouse_is_nonresident_alien=Bool(spouse in self.h.people and self.h.people[spouse]["nonresident_alien"]),
            spouse_died_on=_opt_date(m["spouse_died_on"]),
            remarried_after_spouse_died=Bool(m["remarried_after_spouse_died"]),
            could_file_jointly_in_year_spouse_died=Bool(m["could_file_jointly_in_year_spouse_died"]),
            taxpayer_is_nonresident_alien=Bool(p["nonresident_alien"]),
            lived_apart_from_spouse_last_6_months=Bool(m["lived_apart_from_spouse_last_6_months"]),
            files_jointly=Bool(self.units[unit] is not None),
            own_home_upkeep_by_taxpayer=by_tp, own_home_upkeep_total=total,
            persons=Array(hoh_results))))

    # --- multiple support agreements (26 U.S.C. § 152(d)(3)) ---

    def multiple_support(self, pid):
        contributors = []
        for it in self.h.people[pid]["support_received"]:
            prov = it["provider"]
            if prov not in self.h.people:
                continue
            who = self.unit_of(prov) or prov
            if who not in contributors and who != self.unit_of(pid):
                contributors.append(who)
        if len(contributors) < 2:
            return None
        rows = []
        for who in contributors:
            if who in self.units:
                rows.append((self.support(self.members(who), pid).by_taxpayer,
                             self.dep(who, pid).eligible_but_for_support))
            else:
                rows.append((self.support((who,), pid).by_taxpayer, Bool(False)))
        r = C.multiple_support_agreement(C.MultipleSupportAgreementIn(
            period_in=self.period,
            contributors_in=Array([C.SupportContributor(amount=a, eligible_but_for_support=e) for a, e in rows]),
            total_support_in=self.support((), pid).total))
        return {
            "agreement_available": bool(r.agreement_available),
            "eligible_claimants": [w for w, f in zip(contributors, r.eligible_flags) if bool(f)],
            "declaration_required_from": [w for w, f in zip(contributors, r.declaration_required_flags) if bool(f)],
        }

    # --- assembly ---

    def results(self):
        custody = dict(self.custody(c) for c in self.h.custody)
        claims = {}
        for pid in self.h.order:
            dep_claims = self.tie_break(pid, "is_qualifying_child")
            eitc_claims = self.tie_break(pid, "is_qualifying_child_for_eitc")
            if dep_claims or eitc_claims:
                entry = dict(dep_claims or {"candidates": [], "winner": None, "may_claim_if_others_do_not": {}})
                entry["candidates_for_eitc"] = eitc_claims["candidates"] if eitc_claims else []
                entry["winner_for_eitc"] = eitc_claims["winner"] if eitc_claims else None
                entry["may_claim_if_others_do_not_for_eitc"] = \
                    eitc_claims["may_claim_if_others_do_not"] if eitc_claims else {}
                claims[pid] = entry
        self.claims = claims

        taxpayers = {u: {"persons": {}} for u in self.units}
        hoh = {u: [] for u in self.units}
        for unit, pid in self.pairs():
            qc, qr, dep = self.qc(unit, pid), self.qr(unit, pid), self.dep(unit, pid)
            sup = self.support(self.members(unit), pid)
            hp = self.hoh_person(unit, pid)
            hoh[unit].append(hp.result)
            taxpayers[unit]["persons"][pid] = {
                "support": {"total": _dollars(sup.total), "by_taxpayer": _dollars(sup.by_taxpayer),
                            "by_self": _dollars(sup.by_person_self), "lodging_total": _dollars(sup.lodging_total),
                            "lodging_by_taxpayer": _dollars(sup.lodging_by_taxpayer),
                            "shared_household_expense": _dollars(sup.shared_household_expense)},
                "qualifying_child": _flags(qc, ["meets_relationship_test", "meets_age_test", "meets_residency_test",
                                                "meets_support_test", "meets_joint_return_test",
                                                "meets_residency_test_for_eitc",
                                                "is_qualifying_child", "is_qualifying_child_for_eitc"]),
                "qualifying_relative": _flags(qr, ["passes_not_qc_test", "meets_relationship_or_household_test",
                                                   "meets_gross_income_test", "meets_support_test",
                                                   "is_qualifying_relative"]),
                "dependent": _flags(dep, ["passes_dependent_taxpayer_test", "passes_citizen_resident_test",
                                          "passes_joint_return_test", "can_claim_as_dependent"]),
                "treated_as_qualifying_child": claims.get(pid, {}).get("winner") == unit,
                "treated_as_qualifying_child_for_eitc": claims.get(pid, {}).get("winner_for_eitc") == unit,
                "hoh_qualifying_person": bool(hp.is_hoh_qualifying_person),
            }
        for unit in self.units:
            fs = self.filing_status(unit, hoh[unit])
            taxpayers[unit].update({
                "filing_status": _STATUS[fs.filing_status.code.name],
                "qualifies_head_of_household": bool(fs.qualifies_hoh),
                "qualifies_qualifying_surviving_spouse": bool(fs.qualifies_qss),
                "considered_unmarried": bool(fs.considered_unmarried),
                "paid_over_half_home_cost": bool(fs.paid_over_half_home_cost),
                "can_be_claimed_as_dependent_by_another": bool(self.unit_claimable(unit)),
            })

        people = {}
        for pid in self.h.order:
            f = self.facts(pid)
            joint = C.joint_return_test(C.JointReturnTestIn(period_in=self.period, info_in=self.joint_input(pid)))
            people[pid] = {
                "age_at_end_of_year": int(f.age_at_end_of_year),
                "gross_income": _dollars(f.gross_income),
                "can_be_claimed_as_dependent_by_another": bool(self.claimable(pid).claimable),
                "qualifying_child_of_another_for_eitc": self.qualifying_child_of_another_for_eitc(pid),
                "joint_return": {"files_joint_return": bool(self.joint_input(pid).files_joint_return),
                                 "exception_applies": bool(joint.exception_applies)},
            }
            if self.h.people[pid].get("agency_determinations"):
                people[pid]["agency_determinations"] = self.h.people[pid]["agency_determinations"]

        multiple = {}
        for pid in self.h.order:
            m = self.multiple_support(pid)
            if m:
                multiple[pid] = m
        return {"people": people, "taxpayers": taxpayers, "qualifying_child_claims": claims,
                "custody": custody, "multiple_support": multiple}
