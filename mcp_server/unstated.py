"""What the caller did not state: gaps that need an answer, readings to report, and the facts that were counted."""

from __future__ import annotations

import copy
import itertools
import json
from typing import NamedTuple

MAX_COMBINATIONS = 200
MAX_BRANCHES = 10
_TIE_NIGHTS = 183  # any number works: only more, equal or fewer than the other claimant matters
_PROBE_WAGES = (5000, 1_000_000)  # an amount that earns a credit, and one that wins an AGI comparison


class Gap(NamedTuple):
    fact: str
    legal_test: str
    values: list  # [(assumption, mutate(household))]
    example: dict


def _person(hh, pid):
    return next(p for p in hh["people"] if p["id"] == pid)


def _units(hh):
    return {p["id"]: tuple(m for m in (p["id"], p["tax_return"].get("joint_with")) if m)
            for p in hh["people"] if p.get("tax_return") is not None}


def _living(hh, members, other):
    return next((t for t in hh.get("living_together", []) if other in t["people"] and set(t["people"]) & set(members)), None)


def _related(hh, members, other):
    return any(r["person"] == other and r["of"] in members for r in hh.get("relationships", []))


def _claims(hh, unit):
    return _person(hh, unit)["tax_return"].get("claims_as_qualifying_child")


def _listed_spouse(hh, pid):
    """The person another entry names as this person's spouse, whether or not a marriage at year end is stated."""
    named = [(p.get("marital") or {}).get("spouse") for p in hh["people"] if p["id"] == pid]
    named += [p["id"] for p in hh["people"] if (p.get("marital") or {}).get("spouse") == pid]
    named += [r["of"] if r["person"] == pid else r["person"] for r in hh.get("relationships", [])
              if r["is"] == "spouse" and pid in (r["person"], r["of"])]
    return next((s for s in named if s), None)


def _set(pid, section, facts):
    def mutate(h):
        target = _person(h, pid)
        (target.setdefault(section, {}) if section else target).update(facts)
    return mutate


def _append(section, entry):
    return lambda h: h.setdefault(section, []).append(copy.deepcopy(entry))


def _living_gap(hh, units, unit, other):
    rivals = [m for u, m in units.items() if u != unit and other not in m and (_related(hh, m, other) or _living(hh, m, other))]
    listed = [t for m in rivals for t in (_living(hh, m, other),) if t]
    nights = sorted({n for t in listed or ([{}] if rivals else []) for x in (t.get("nights", _TIE_NIGHTS),)
                     for n in (x - 1, x, x + 1) if 0 <= n <= 366}, reverse=True)
    values = []
    # § 152(d)(2)(H): all year; § 152(c)(1)(B): more than half; not more than half
    for facts in [{"months": m, "nights": n} for m in (12, 7) for n in nights] or [{"months": 12}, {"months": 7}]:
        values.append(facts)
    values.append({"months": 6, "nights": 0} if nights else {"months": 6})
    fact = f"{unit}.living_together.{other}"

    def add(facts):
        def mutate(h):
            h.setdefault("living_together", []).append({"people": [unit, other], **facts})
            for t in listed:
                _living(h, t["people"][:1] if t["people"][0] != other else t["people"][1:], other).setdefault("nights", _TIE_NIGHTS)
        return mutate
    return Gap(f"{fact}.months", "26 U.S.C. § 152(c)(1)(B)" + (", § 152(c)(4)(B)(i)" if nights else ""),
               [({f"{fact}.{k}": v for k, v in f.items()}, add(f)) for f in values],
               {"living_together": [{"people": [unit, other], "months": "<whole number>",
                                     **({"nights": "<whole number>"} if nights else {})}]})


def _marriage_gap(pid, marital, spouse):
    apart = "lived_apart_from_spouse_last_6_months"
    fact = f"{pid}.marital.married_at_year_end"
    married = {"married_at_year_end": True, "spouse": spouse}
    values = [({fact: True}, married)] if apart in marital else [
        ({fact: True, f"{pid}.marital.{apart}": v}, {**married, apart: v}) for v in (True, False)]
    return Gap(fact, "26 U.S.C. § 7703(a), § 32(d)",
               [(a, _set(pid, "marital", f)) for a, f in [*values, ({fact: False}, {"married_at_year_end": False, "spouse": None})]],
               {"people": [{"id": pid, "marital": {"married_at_year_end": "<true or false>", "spouse": spouse}}]})


def _other_adult_gap(hh, p, claimed):
    """Whether an adult listed without a return files one, when a child someone claims could be theirs too."""
    pid = p["id"]
    shared = [c for c in claimed if _related(hh, [pid], c) and (t := _living(hh, [pid], c))
              and (t["months"] > 6 or t.get("all_of_time_alive"))]
    if not shared:
        return None
    fact = f"{pid}.tax_return"

    def files(claims, income=None):
        return _set(pid, None, {"tax_return": {"claims_as_qualifying_child": claims}, **({"income": income} if income else {})})
    says = f"files and claims {', '.join(shared)}"
    claiming = [({fact: says}, files(shared))] if "income" in p else [
        ({fact: says, f"{pid}.income": "none"}, files(shared)),
        ({fact: says, f"{pid}.income": "more than the others have"}, files(shared, {"wages": _PROBE_WAGES[1]}))]
    return Gap(fact, "26 U.S.C. § 152(c)(4)",
               [({fact: "files no return"}, lambda h: None), *claiming, ({fact: "files and claims nobody"}, files([]))],
               {"people": [{"id": pid, "tax_return": {"files": "<true or false>",
                                                     "claims_as_qualifying_child": "<list of ids; [] if none>"}}]})


def gaps(hh, period, age_of):
    """Facts the caller's own entries call for but leave out."""
    out = []
    units = _units(hh)
    claimed = sorted({c for u in units for c in _claims(hh, u) or []} | {
        r["person"] for u, m in units.items() if _claims(hh, u) is None for r in hh.get("relationships", [])
        if r["of"] in m and _living(hh, m, r["person"])})
    for p in hh["people"]:
        pid, age = p["id"], age_of[p["id"]]
        possible_child = False
        for unit, members in units.items():
            if pid in members:
                continue
            claims = pid in (_claims(hh, unit) or [])
            related, living = _related(hh, members, pid), _living(hh, members, pid)
            own_return = any(pid in m for m in units.values())
            possible_child = possible_child or claims or bool(related and living and not own_return)
            strangers = not any({r["person"], r["of"]} <= {pid, *members} for r in hh.get("relationships", []))
            if not related and (claims or living and strangers):
                fact = f"{pid}.relationship.{unit}"
                values = [({fact: is_}, _append("relationships", {"person": pid, "is": is_, "of": unit})) for is_ in ("child", "sibling")]
                out.append(Gap(fact, "26 U.S.C. § 152(c)(2)", [*values, ({fact: "not related"}, lambda h: None)],
                               {"relationships": [{"person": pid, "is": "<relationship>", "of": unit}]}))
            if (claims or related) and not living:
                out.append(_living_gap(hh, units, unit, pid))
            born_or_died = age == 0 or any(str(p.get(k)).startswith(str(period)) for k in ("birth_date", "died_on"))
            everyone_listed = all(_living(hh, [m], pid) for m in members)  # else the spouse's own gap covers this
            if living and everyone_listed and born_or_died and living["months"] <= 6 and "all_of_time_alive" not in living:
                who = next(m for m in members if m in living["people"])
                fact = f"{who}.living_together.{pid}.all_of_time_alive"

                def alive(value, who=who, pid=pid):
                    return lambda h: _living(h, [who], pid).update(all_of_time_alive=value)
                out.append(Gap(fact, "26 U.S.C. § 152(c)(1)(B); Pub. 501, birth or death of child",
                               [({fact: v}, alive(v)) for v in (True, False)],
                               {"living_together": [{**living, "all_of_time_alive": "<true or false>"}]}))
        for field, wanted, cite in (("full_time_student", 19 <= age <= 23, "26 U.S.C. § 152(c)(3)(A)(ii)"),
                                    ("permanently_and_totally_disabled", age >= 19, "26 U.S.C. § 152(c)(3)(B)")):
            if possible_child and wanted and field not in p:
                out.append(Gap(f"{pid}.{field}", cite, [({f"{pid}.{field}": v}, _set(pid, None, {field: v})) for v in (True, False)],
                               {"people": [{"id": pid, field: "<true or false>"}]}))
        if age >= 18 and pid not in claimed and not any(pid in m for m in units.values()):
            out += filter(None, [_other_adult_gap(hh, p, claimed)])
        marital = p.get("marital") or {}
        alone = pid in units and len(units[pid]) == 1
        if alone and "married_at_year_end" not in marital and not marital.get("spouse_died_on") and _listed_spouse(hh, pid):
            out.append(_marriage_gap(pid, marital, _listed_spouse(hh, pid)))
        separate = alone and marital.get("married_at_year_end")

        def marital_gap(field, cite, yes):
            fact = f"{pid}.marital.{field}"
            out.append(Gap(fact, cite, [({fact: True}, _set(pid, "marital", {**yes, field: True})),
                                        ({fact: False}, _set(pid, "marital", {field: False}))],
                           {"people": [{"id": pid, "marital": {field: "<true or false>"}}]}))
        if separate and "lived_apart_from_spouse_last_6_months" not in marital:
            marital_gap("lived_apart_from_spouse_last_6_months", "26 U.S.C. § 32(d)(2)(B)(iii)(I), § 7703(b)", {})
        if separate and "written_separation_agreement" not in marital and not marital.get("lived_apart_from_spouse_last_6_months"):
            marital_gap("written_separation_agreement", "26 U.S.C. § 32(d)(2)(B)(iii)(II)",
                        {} if "same_household_as_spouse_at_year_end" in marital else {"same_household_as_spouse_at_year_end": False})
        if pid in units and marital.get("spouse_died_on") and "could_file_jointly_in_year_spouse_died" not in marital:
            marital_gap("could_file_jointly_in_year_spouse_died", "26 U.S.C. § 2(a)(2)(B)", {})
    return out


def read_marriage(hh):
    """Fill in marriage where a joint return implies it or the spouse's own entry states it; returns the readings to report."""
    notes = []
    for unit, members in _units(hh).items():
        for q in hh["people"] if len(members) == 1 else ():
            marital, theirs = _person(hh, unit).setdefault("marital", {}), q.get("marital") or {}
            if "married_at_year_end" not in marital and theirs.get("married_at_year_end") and theirs.get("spouse") == unit:
                marital.update({**theirs, "spouse": q["id"], **marital})
                notes.append({"fact": f"{unit}.marital", "read_as": f"married to {q['id']}, as stated for {q['id']}",
                              "legal_test": "26 U.S.C. § 7703(a)", "can_change": ["credit", "filing_status"]})
    for unit, members in _units(hh).items():
        for pid, spouse in ((members[0], members[-1]), (members[-1], members[0])) if len(members) == 2 else ():
            marital = _person(hh, pid).setdefault("marital", {})
            if "married_at_year_end" not in marital and not marital.get("spouse_died_on"):
                marital.update(married_at_year_end=True, spouse=spouse)
                notes.append({"fact": f"{pid}.marital", "read_as": f"married to {spouse}, because they file jointly",
                              "legal_test": "26 U.S.C. § 6013(a)", "can_change": ["filing_status"]})
    return notes


def _apply(hh, mutates):
    h = copy.deepcopy(hh)
    for m in mutates:
        m(h)
    return h


def _as_json(result):
    return json.dumps(result, sort_keys=True)


def resolve(hh, open_gaps, unknown, outcome, key=_as_json):
    """(entries for missing_facts, gaps that change nothing, all branches or None) over every combination of values.

    outcome(household) -> (result, facts still missing). unknown: facts the caller marked unknown, as Gaps.
    key(result): two results with the same key are the same outcome.
    """
    if not open_gaps:
        return [], [], []
    dims = [*open_gaps, *unknown]
    total = 1
    for g in dims:
        total *= len(g.values)
    if total > MAX_COMBINATIONS:
        return _listed_only(dims), [], None
    results = {}
    for combo in itertools.product(*(range(len(g.values)) for g in dims)):
        chosen = [g.values[i] for g, i in zip(dims, combo)]
        result, still = outcome(_apply(hh, [m for _, m in chosen]))
        results[combo] = (chosen, result, still, key(result))
    changing = [any(results[c][3] != results[(*c[:n], 0, *c[n + 1:])][3] for c in results) for n in range(len(dims))]
    settled = [g for g, c in zip(open_gaps, changing) if not c]
    if not any(changing[:len(open_gaps)]):
        return [], settled, []
    relevant = [g for g, c in zip(dims, changing) if c]
    branches = {}
    for chosen, result, still, same in results.values():
        assumption = {k: v for (a, _), c in zip(chosen, changing) if c for k, v in a.items()}
        branches.setdefault(same, {"assumption": assumption, "result": result, **({"still_missing": still} if still else {})})
    branches = list(branches.values())
    if len(branches) > MAX_BRANCHES:
        return _listed_only(relevant), settled, branches
    return [{
        "fact": " and ".join(g.fact for g in relevant),
        "legal_test": "; ".join(dict.fromkeys(g.legal_test for g in relevant)),
        "changes_answer": True,
        "branches": branches,
        "how_to_supply": {"note": "If the user stated these, add them and call calculate again; otherwise give every branch.",
                          "example": [g.example for g in relevant]},
    }], settled, branches


def _listed_only(open_gaps):
    return [{"fact": g.fact, "legal_test": g.legal_test, "changes_answer": True, "branches": [],
             "note": "Too many possible outcomes to list. Add this fact if the user stated it; otherwise ask for it.",
             "how_to_supply": {"example": [g.example]}} for g in open_gaps]


def _view(raw):
    """The four answers a reading can change."""
    defs = raw.get("definitions", raw)
    claims = defs.get("qualifying_child_claims", {})
    units = raw.get("eitc", {})
    return {
        "credit": {u: v["credit"] for u, v in units.items()},
        "qualifying_child": {u: sorted(c for c, x in t["persons"].items() if x["treated_as_qualifying_child"]
                                       or x["treated_as_qualifying_child_for_eitc"]) for u, t in defs.get("taxpayers", {}).items()},
        "tie_breaker_winner": {c: [v["winner"], v["winner_for_eitc"]] for c, v in claims.items()},
        "filing_status": {u: t["filing_status"] for u, t in defs.get("taxpayers", {}).items()},
    }


def readings(hh, raw, evaluate):
    """Omissions the input format defines as "no" or "none": how each was read and which answers it can change."""
    base = _view(raw)
    units = _units(hh)
    joint = {m[1]: u for u, m in units.items() if len(m) == 2}
    out = []

    def note(fact, read_as, cite, mutates, show=False, always=False):
        views = [_view(r) for r in (evaluate(_apply(hh, [m])) for m in mutates) if not r["refusals"]]
        change = [k for k in base if any({i: v[k].get(i) for i in base[k]} != base[k] for v in views)]
        if not (change or always):
            return
        entry = {"fact": fact, "read_as": read_as, "legal_test": cite, "can_change": change}
        if show and views:
            entry["if_otherwise"] = {k: {i: x for i, x in views[0][k].items() if base[k].get(i) != x} for k in change}
        out.append(entry)

    claimed = {c for u in units for c in _claims(hh, u) or []}
    for p in hh["people"]:
        pid = p["id"]
        member, marital = pid in units or pid in joint, p.get("marital") or {}
        if pid in units:
            if not marital and len(units[pid]) == 1 and not _listed_spouse(hh, pid):
                note(f"{pid}.marital", "not married, not widowed", "26 U.S.C. § 7703(a), § 2(a), § 32(d)",
                     [_set(pid, "marital", {"married_at_year_end": True})], always=True)
            if marital.get("married_at_year_end") and len(units[pid]) == 1 and "legally_separated_under_decree" not in marital:
                note(f"{pid}.marital.legally_separated_under_decree", "no", "26 U.S.C. § 7703(a)(2)",
                     [_set(pid, "marital", {"legally_separated_under_decree": True})])
            if not any(set(units[pid]) & set(h["members"]) for h in hh.get("homes", [])):
                shared = [i for t in hh.get("living_together", []) if set(t["people"]) & set(units[pid]) and t["months"] for i in t["people"]]
                home = {"members": list(dict.fromkeys([*units[pid], *shared])), "upkeep_paid_by": {pid: 1}}
                note(f"{pid}.homes", "did not pay more than half the cost of the home", "26 U.S.C. § 2(b)(1)",
                     [_append("homes", home)], show=True)
            if _claims(hh, pid) is None:
                note(f"{pid}.tax_return.claims_as_qualifying_child", "claims each child nobody else can claim", "26 U.S.C. § 152(c)(4)",
                     [_set(pid, "tax_return", {"claims_as_qualifying_child": []})])
            if not {"required_to_file", "only_to_claim_refund"} & set(p["tax_return"]):
                note(f"{pid}.tax_return.only_to_claim_refund", "no: files because required to, or to claim a credit",
                     "26 U.S.C. § 152(b)(2), (c)(1)(E)",
                     [_set(pid, "tax_return", {"required_to_file": False, "only_to_claim_refund": True})])
        elif not member and pid not in claimed:
            note(f"{pid}.tax_return", "files no return", "26 U.S.C. § 152(c)(4)",
                 [_set(pid, None, {"tax_return": {"claims_as_qualifying_child": c}}) for c in ([], sorted(claimed - {pid}))])
        for field, cite in (("full_time_student", "26 U.S.C. § 152(c)(3)(A)(ii)"),
                            ("permanently_and_totally_disabled", "26 U.S.C. § 152(c)(3)(B)"),
                            ("claims_foreign_earned_income_exclusion", "26 U.S.C. § 32(c)(1)(C)")):
            if field not in p:
                note(f"{pid}.{field}", "no", cite, [_set(pid, None, {field: True})])
    return out


def facts_used(hh, unknown, age_of):
    """What was counted, short enough to compare with the question."""
    units = _units(hh)
    joint = {m[1]: u for u, m in units.items() if len(m) == 2}
    people = []
    for p in hh["people"]:
        pid = p["id"]
        row = {"id": pid, "age_at_end_of_year": age_of[pid],
               "income": {k: v for k, v in p.get("income", {}).items() if v} or "none given",
               "files_return": pid in units or pid in joint}
        if pid in joint or len(units.get(pid, ())) == 2:
            row["files_jointly_with"] = joint.get(pid) or units[pid][1]
        if pid in units:
            claims = _claims(hh, pid)
            row["claims_as_qualifying_child"] = "not given" if claims is None else claims
        people.append(row)
    living = []
    for t in hh.get("living_together", []):
        a, b = t["people"]
        unsure = {f"{a}.living_together.{b}.months", f"{b}.living_together.{a}.months"} & unknown
        nights = f", {t['nights']} nights" if t.get("nights") is not None else ""
        living.append(f"{a} and {b}: " + ("months unknown" if unsure else f"{t['months']} months") + nights)
    return {
        "people": people,
        "relationships": [f"{r['person']} is {r['is']} of {r['of']}" for r in hh.get("relationships", [])] or "none given",
        "living_together": living or "none given",
        "not_given": "Anything the call left out counted as no or none; the readings that matter are in assumed and missing_facts.",
        "check": "Compare this with the question: every person, every kind of income, who is related to whom and who lived "
                 "with whom. If anything is missing or different, correct it and call calculate again before answering.",
    }
