"""What the caller did not state: gaps that need an answer, readings to report, and the facts that were counted."""

from __future__ import annotations

import copy
import itertools
import math
import json
from typing import NamedTuple

from laws.household import DISABILITY_PENSION, TAXABLE_PART

MAX_COMBINATIONS = 200
MAX_BRANCHES = 10
_COUNT = {2: "two", 3: "three", 4: "four"}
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


_PENSION_KIND = "26 U.S.C. § 32(c)(2)(A)(i), (B)(ii); Pub. 596, Disability Benefits"


def _pension_kind_gap(p):
    """Whether a taxable pension is disability pay before minimum retirement age, which is earned income."""
    pid, amount = p["id"], p["income"]["taxable_pension"]
    fact = f"{pid}.income.{DISABILITY_PENSION}"
    return Gap(fact, _PENSION_KIND,
               [({fact: 0}, _set(pid, "income", {DISABILITY_PENSION: 0})),
                ({fact: amount, f"{pid}.income.taxable_pension": 0}, _set(pid, "income", {DISABILITY_PENSION: amount, "taxable_pension": 0}))],
               {"people": [{"id": pid, "income": {"taxable_pension": "<amount>", DISABILITY_PENSION: "<amount; 0 if none>"}}]})


def _spread(parts, cents):
    """The taxable amount laid over the pensions of one return: parts is [(person, income type, total in cents)] in order."""
    def mutate(h):
        left = cents
        for pid, kind, total in parts:
            taken, left = min(left, total), max(0, left - total)
            _set(pid, "income", {kind: taken // 100 if taken % 100 == 0 else taken / 100})(h)
    return mutate


def _standing(raw):
    """Who may claim whom, who qualifies and how each return files: all a taxable amount can change besides the credit."""
    defs = raw.get("definitions", raw)
    return {
        **{("claim", c): v["winner_for_eitc"] for c, v in defs.get("qualifying_child_claims", {}).items()},
        **{("claim but not for the EITC", c): v["winner"] for c, v in defs.get("qualifying_child_claims", {}).items()},
        **{("dependent", u, p): x["dependent"]["can_claim_as_dependent"]
           for u, t in defs.get("taxpayers", {}).items() for p, x in t["persons"].items()},
        **{("status", u): t["filing_status"] for u, t in defs.get("taxpayers", {}).items()},
        **{("qualifies", u): v["eligible"] for u, v in raw.get("eitc", {}).items()},
    }


_ROW = 5000  # cents: 26 U.S.C. § 32(f)(2)(B), the rows of the EIC Table are at most $50 wide


def _whole_range(hh, parts, bases, top, probe):
    """probe() at every amount from 0 to the total where its result can change.

    A credit changes only where an income in bases (cents, without the pension) enters a row of the table, up to top. Anything
    else is narrowed down to the cent, so that also two equal AGIs, a single amount, are found.
    """
    total, seen = sum(p[2] for p in parts), {}

    def at(cents):
        if cents not in seen:
            seen[cents] = probe(_apply(hh, [_spread(parts, cents)]))
        return seen[cents]
    points = {0, total, *(total * n // MAX_COMBINATIONS for n in range(MAX_COMBINATIONS))}
    points |= {row - base for base in bases for row in range(0, top + _ROW, _ROW) if 0 < row - base < total}
    points = sorted(points)
    for low, high in zip(points, points[1:]):
        while at(low)[1] != at(high)[1]:
            same, other = low, high
            while other - same > 1:
                middle = (same + other) // 2
                same, other = (middle, other) if at(middle)[1] == at(low)[1] else (same, middle)
            low = other
    return [seen[cents] for cents in sorted(seen)]


def _also_changes(standings, ranges):
    """What the taxable part decides besides the amount, in words."""
    values = {k: list(dict.fromkeys(s.get(k) for s in standings)) for s in standings for k in s}
    open_ = {k: v for k, v in values.items() if len(v) > 1}
    out = []
    for (what, who, *of), found in open_.items():
        names = _list([str(v or "nobody") for v in found], "or")
        if what == "claim":
            out.append(f"who can claim {who} for the EITC: {names}")
        elif what == "claim but not for the EITC" and ("claim", who) not in open_:
            out.append(f"who can claim {who}, though not for the EITC: {names}")
        elif what == "dependent":
            out.append(f"whether {of[0]} is a dependent of {who}")
        elif what == "status":
            out.append(f"the filing status of {who}: {names}")
        elif what == "qualifies":
            out.append(f"whether {who} qualifies for the EITC")
    return out + [f"whether there is a credit: {u} may get no credit at all" for u, (low, _) in ranges.items() if low == 0]


def taxable_parts(hh, open_ids, others_open, probe, extras, incomes, top):
    """(entries for missing_facts, results to mask by or None for all) for pensions of which only the total was given.

    probe(household) -> (result, _standing). extras(household): what else the answer says. incomes: {return: its AGI and earned
    income without the pension}; top: the income from which there is no credit. No entry: no taxable part, of either kind,
    changes the answer. For the pensions of one return the entry gives the lowest and highest credit over the whole range.
    """
    units = _units(hh)
    returns = {next((u for u, m in units.items() if pid in m), pid) for pid in open_ids}
    cents = {pid: round(_person(hh, pid)["total_pension"] * 100) for pid in open_ids}
    any_kind = [pid for pid in open_ids if DISABILITY_PENSION not in _person(hh, pid)["income"]]
    ordinary = [(pid, "taxable_pension", cents[pid]) for pid in open_ids]
    # Disability pay counts as earned income too. The credit rises with earned income, stays level, then falls, and AGI is
    # never below it, so its lowest is without disability pay and its highest with as much as possible: mixtures lie between.
    ways = [ordinary] + ([[(pid, DISABILITY_PENSION, cents[pid]) for pid in any_kind]
                          + [p for p in ordinary if p[0] not in any_kind]] if any_kind else [])
    results, ranges, also, no_range = None, {}, [], ""
    if others_open:
        no_range = " There is no range for the credit while other facts are missing too."
    elif len(returns) > 1:
        no_range = " There is no range for the credit while the pensions of more than one return or person are open."
    else:
        bases = [round(v * 100) for v in incomes.get(*returns, ())]
        found = [f for n, parts in enumerate(ways) for f in _whole_range(hh, parts, bases[:1 + n], round(top * 100), probe)]
        results = list({_as_json(r): r for r, _ in found}.values())
        if len(results) == 1:
            # shortcut: at most 200 amounts per kind here, so past $10,000 a change inside a condition could be missed
            said = {_as_json(extras(_apply(hh, [_spread(parts, sum(p[2] for p in parts) * n // MAX_COMBINATIONS)])))
                    for parts in ways for n in range(MAX_COMBINATIONS + 1)} if extras(hh) != [[], []] else {""}
            if len(said) == 1:
                return [], []
            also = ["not the credit itself, only what it would be if a fact named in conditions or claims_to_confirm is otherwise"]
        for unit in units:
            credits = [r["eitc"]["units"][unit]["credit"] for r in results if "eitc" in r]
            if len(set(credits)) > 1:
                ranges[unit] = (min(credits), max(credits))
        also += _also_changes([s for _, s in found], ranges)
    entries = []
    for pid in open_ids:
        kind = pid in any_kind
        facts = [f"{pid}.income.taxable_pension", *([f"{pid}.income.{DISABILITY_PENSION}"] if kind else [])]
        entries.append({
            "fact": " and ".join(facts), "legal_test": TAXABLE_PART + (f"; {_PENSION_KIND}" if kind else ""),
            "changes_answer": True, "branches": [],
            "note": f"The taxable part of {pid}'s pension was not given. What the retiree paid in comes back untaxed, so never assume "
                    "that all or none of it is taxable. Ask for the taxable amount on Form 1099-R"
                    + (", and whether it is disability pay before the employer's minimum retirement age." if kind else ".") + no_range,
            "how_to_supply": {"example": [{"people": [{"id": pid, "income": {
                "taxable_pension": "<amount>", **({DISABILITY_PENSION: "<amount; 0 if none>"} if kind else {})}}]}]},
        })
    if ranges:
        whose, total = _list([f"{pid}'s pension" for pid in open_ids]), sum(cents.values())
        ends = " ".join(f"The credit of {u} is between ${low:,} and ${high:,}." for u, (low, high) in ranges.items())
        entries[0]["credit_range"] = {u: {"lowest": low, "highest": high} for u, (low, high) in ranges.items()}
        entries[0]["range"] = (
            f"{ends} The real amount depends on the taxable part of {whose}, which can be anything from $0 to "
            f"${total // 100 if total % 100 == 0 else total / 100:,}" + (", and on what kind of pension it is" if any_kind else "")
            + ". It can be anywhere between them: the lowest and the highest are not the only possible amounts.")
    if also:
        entries[0]["also_changes"] = also
    return entries, results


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
        income = p.get("income", {})
        if income.get("taxable_pension") and DISABILITY_PENSION not in income:
            out.append(_pension_kind_gap(p))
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


class Condition(NamedTuple):
    """A fact the caller left out that is read in the filer's favor: a person's SSN, or the US home of the people in who."""
    fact: str
    who: tuple
    legal_test: str
    unless: object  # mutate(household) to the other reading


def _households(hh):
    """Groups of people who shared a main home for more than half the year, or file jointly."""
    groups = [{p["id"]} for p in hh["people"]]
    pairs = [t["people"] for t in hh.get("living_together", []) if t["months"] > 6 or t.get("all_of_time_alive")]
    for pair in [*pairs, *(m for m in _units(hh).values() if len(m) == 2)]:
        joined = [g for g in groups if g & set(pair)]
        groups = [g for g in groups if g not in joined] + [set().union(*joined)]
    return groups


def _unstated_favorable(hh):
    """Every SSN, and every filer's US home, that the caller left out (user decision 2026-12-22)."""
    out = [Condition(f"{p['id']}.valid_ssn", (p["id"],), "26 U.S.C. § 32(c)(1)(E), § 32(c)(3)(D), § 32(m)", _set(p["id"], None, {"valid_ssn": False}))
           for p in hh["people"] if "valid_ssn" not in p]
    field, filers = "months_main_home_in_united_states", {i for m in _units(hh).values() for i in m}
    for group in _households(hh):
        shared = [t for t in hh.get("living_together", []) if set(t["people"]) <= group]
        who = [p["id"] for p in hh["people"] if p["id"] in group]
        if not filers & group or any(_person(hh, i).get(field, 0) > 6 for i in who) or any(
                t.get("months_in_united_states", 0) > 6 for t in shared):
            continue
        first = next(i for i in who if i in filers)
        if field in _person(hh, first):
            continue

        def abroad(h, group=group):
            for p in h["people"]:
                if p["id"] in group:
                    p.setdefault(field, 6)
            for t in h.get("living_together", []):
                if set(t["people"]) <= group:
                    t.setdefault("months_in_united_states", min(6, t["months"]))
        out.append(Condition(f"{first}.{field}", tuple(who), "26 U.S.C. § 32(c)(1)(A)(ii)(I), § 32(c)(3)(C)", abroad))
    return out


def _list(names, word="and"):
    return f" {word} ".join(filter(None, [", ".join(names[:-1]), names[-1]]))


def _holds(facts):
    """Everything the answer rests on, as one clause."""
    ssn, homes = [c.who[0] for c in facts if c.fact.endswith("valid_ssn")], [c for c in facts if not c.fact.endswith("valid_ssn")]
    whose = lambda c: f" of {_list(c.who)}" if len(homes) > 1 else ""  # noqa: E731
    return ", and ".join(([f"there {'are valid SSNs' if len(ssn) > 1 else 'is a valid SSN'} for {_list(ssn)}"] if ssn else [])
                         + [f"the main home{whose(c)} was in the United States for more than half the year" for c in homes])


def _fails(cases):
    """The cases that give one other outcome, each a set of facts that are otherwise, as one clause."""
    out, lone, homes = [], [], [c for case in cases if len(case) == 1 for c in case if not c.fact.endswith("valid_ssn")]
    for n in sorted({len(case) for case in cases}):
        some = [case for case in cases if len(case) == n]
        who = list(dict.fromkeys(c.who[0] for case in some for c in case if c.fact.endswith("valid_ssn")))
        if n == 1:
            lone = who
        elif all(c.fact.endswith("valid_ssn") for case in some for c in case) and len(some) == math.comb(len(who), n):
            out.append(f"neither {who[0]} nor {who[1]} has a valid SSN" if len(who) == n == 2 else f"none of {_list(who)} has a valid SSN"
                       if len(who) == n else f"{_COUNT.get(n, n)} of {_list(who)} have no valid SSN")
        else:
            out += [" and ".join(f"there is no valid SSN for {c.who[0]}" if c.fact.endswith("valid_ssn") else "the home was abroad"
                                 for c in case) for case in some]
    home = [f"the home of {_list(c.who)} was not in the United States that long" for c in homes] if len(homes) > 1 else (
        ["no such home" if lone else "there is no such home"] * len(homes))
    return ", or ".join(([f"there is no valid SSN for {_list(lone, 'or')}"] if lone else []) + home + out)


def conditions(hh, raw, evaluate):
    """One sentence for each filer whose credit rests on a left-out SSN or US home: the amount, the condition, the other outcomes.

    A fact that changes nothing is left out. Without any such credit, the same for a contested child whose winner changes.
    """
    contested = [c for c, v in raw.get("definitions", raw).get("qualifying_child_claims", {}).items() if len(v["candidates"]) > 1]

    def answers(result):
        view = _view(result)
        return {"filer": view["credit"], "child": {c: view["tie_breaker_winner"].get(c, [None, None])[1] for c in contested}}
    base, facts = answers(raw), _unstated_favorable(hh)
    others = {}  # (filer or child, id) -> {other answer: the smallest sets of facts that give it}
    combos = itertools.chain.from_iterable(itertools.combinations(facts, n) for n in range(1, len(facts) + 1))
    for combo in itertools.islice(combos, MAX_COMBINATIONS):
        result = evaluate(_apply(hh, [c.unless for c in combo]))
        if result["refusals"]:
            continue
        for kind, given in answers(result).items():
            for i, value in given.items():
                cases = others.setdefault((kind, i), {}).setdefault(value, [])
                if value != base[kind].get(i) and not any(set(case) < set(combo) for case in cases):
                    cases.append(combo)
    out = []
    for kind in ("filer", "child"):
        for (k, i), found in others.items():
            found = {v: cases for v, cases in found.items() if cases}
            if k != kind or not found or (kind == "child" and out):
                continue
            used = [c for c in facts if any(c in case for cases in found.values() for case in cases)]
            name, answer = ("credit", lambda v: f"${v:,}") if kind == "filer" else ("winner", lambda v: f"of {v or 'nobody'}")
            start = f"{i}: " if kind == "filer" else f"For the EITC, {i} is the qualifying child "
            pool = {c.who[0] for cases in found.values() for case in cases if len(case) > 1 for c in case}
            told = {v: _fails(cases) if len(cases) == 1 or not all(len(case) == 1 and case[0].who[0] in pool for case in cases)
                    else f"one of {_list([case[0].who[0] for case in cases])} has no valid SSN" for v, cases in found.items()}
            text = (f"{start}{answer(base[kind][i])} if {_holds(used)}, {answer(next(iter(found)))} if not." if len(used) == 1 else
                    f"{start}{answer(base[kind][i])} if {_holds(used)}; " + "; ".join(f"{answer(v)} if {t}" for v, t in told.items()) + ".")
            out.append({kind: i, "text": text, "facts": [c.fact for c in used],
                        "other_outcomes": [{"if": t, name: v} for v, t in told.items()],
                        "legal_test": "; ".join(dict.fromkeys(c.legal_test for c in used))})
    return out


def open_conditions(hh, credit_possible):
    """The same for an answer that still misses another fact: what every outcome assumes, without amounts."""
    units = _units(hh)
    who = {i for m in units.values() for i in m} | {c for u in units for c in _claims(hh, u) or []} | {
        r["person"] for r in hh.get("relationships", []) if any(r["of"] in m for m in units.values())}
    facts = [c for c in _unstated_favorable(hh) if c.fact.split(".")[0] in who and (credit_possible or not c.fact.endswith("valid_ssn"))]
    return [{"text": f"Every outcome assumes that {_holds(facts)}.", "facts": [c.fact for c in facts],
             "legal_test": "; ".join(dict.fromkeys(c.legal_test for c in facts))}] if facts else []


def claims_to_confirm(hh, raw, evaluate, final):
    """People entered as claiming nobody who could claim the same child as someone else, and who wins if they do.

    final=False: another fact is still missing, so no outcome is given.
    """
    claims, out = raw.get("definitions", raw).get("qualifying_child_claims", {}), []
    for pid in _units(hh):
        kids = [c for c, v in claims.items() if len(v["candidates_for_eitc"]) > 1 and pid in v["candidates_for_eitc"]]
        if _claims(hh, pid) != [] or not kids:
            continue
        entry = {"person": pid, "text": f"{pid} is entered as claiming nobody, but could claim {' and '.join(kids)}.",
                 "legal_test": "26 U.S.C. § 152(c)(4)"}
        result = evaluate(_apply(hh, [_set(pid, "tax_return", {"files": True, "claims_as_qualifying_child": kids})])) if final else None
        if result and not result["refusals"]:
            view = _view(result)
            winners = {c: view["tie_breaker_winner"][c][1] for c in kids}
            nights = any(m["fact"].endswith(".nights") for m in result["missing_facts"])
            entry["winner_if_claimed"] = winners
            entry["text"] += f" If {pid} claims {' and '.join(kids)}, " + " and ".join(
                f"{w} wins {c}" if w else f"who wins {c} depends on each one's nights with {c}" if nights else f"nobody wins {c}"
                for c, w in winners.items())
            if view["credit"] and not nights:
                entry["credit_if_claimed"] = view["credit"]
                entry["text"] += ", and the credits are " + ", ".join(f"{u}: ${v:,}" for u, v in view["credit"].items())
            entry["text"] += "."
        out.append(entry)
    return out


def _entered(hh, unknown):
    """(text, mutate(household) to the opposite) for each SSN, US home, relationship and time together given in the call."""
    out = [(f"{p['id']}: {'' if p['valid_ssn'] else 'no '}valid SSN", _set(p["id"], None, {"valid_ssn": not p["valid_ssn"]}))
           for p in hh["people"] if "valid_ssn" in p and f"{p['id']}.valid_ssn" not in unknown]
    field = "months_main_home_in_united_states"
    for group in _households(hh):
        who = [p["id"] for p in hh["people"] if p["id"] in group]
        shared = [t for t in hh.get("living_together", []) if set(t["people"]) <= group]
        given = [_person(hh, i)[field] for i in who if field in _person(hh, i) and f"{i}.{field}" not in unknown]
        given += [t["months_in_united_states"] for t in shared if "months_in_united_states" in t]
        if not given:
            continue

        def moved(h, group=group, months=6 if max(given) > 6 else 12):
            for p in h["people"]:
                if p["id"] in group:
                    p[field] = months
            for t in h.get("living_together", []):
                if set(t["people"]) <= group:
                    t["months_in_united_states"] = min(months, t["months"])
        out.append((f"{_list(who)}: main home {'' if max(given) > 6 else 'not '}in the United States", moved))
    couple = {i: m for m in _units(hh).values() for i in m}  # what spouses who file jointly each have with a child is one fact
    kin, living = {}, {}
    for n, r in enumerate(hh.get("relationships", [])):
        kin.setdefault((r["person"], couple.get(r["of"], r["of"])), []).append(n)
    for (child, _), ns in kin.items():
        kinds = {}
        for n in ns:
            kinds.setdefault(hh["relationships"][n]["is"], []).append(hh["relationships"][n]["of"])

        def unrelated(h, ns=ns):
            h["relationships"] = [r for n, r in enumerate(h["relationships"]) if n not in ns]
        out.append((f"{child} is " + ", ".join(f"{k} of {_list(of)}" for k, of in kinds.items()), unrelated))
    for n, t in enumerate(hh.get("living_together", [])):
        a, b = t["people"]
        if not {f"{a}.living_together.{b}.months", f"{b}.living_together.{a}.months"} & unknown:
            living.setdefault(frozenset(couple.get(i, i) for i in (a, b)), []).append(n)
    for ns in living.values():
        entries = [hh["living_together"][n] for n in ns]
        apart = any(t["months"] > 6 or t.get("all_of_time_alive") for t in entries)

        def other(h, ns=ns, months=0 if apart else 12):
            for n in ns:
                h["living_together"][n] = {"people": h["living_together"][n]["people"], "months": months}
        shared = set.intersection(*(set(t["people"]) for t in entries))
        if len(ns) > 1 and len({t["months"] for t in entries}) == 1 and len(shared) == 1:
            pairs = [([i for t in entries for i in t["people"] if i not in shared] + list(shared), entries[0]["months"])]
        else:
            pairs = [(t["people"], t["months"]) for t in entries]
        text = [f"{_list(who)}: {'' if n else 'lived together '}{months} months" for n, (who, months) in enumerate(pairs)]
        out.append((", ".join(text), other))
    return out


def entered_as_given(hh, unknown, values, evaluate):
    """The facts of _entered that change a credit, an EITC winner or a filing status, whatever the unknown facts turn out to be.

    values: mutate(household) for each value of each fact still open.
    """
    def answer(h):
        result = evaluate(h)
        if result["refusals"]:
            return None
        view = _view(result)
        kept = ("credit", "filing_status") if view["credit"] else ("filing_status", "qualifying_child")
        return [view[k] for k in kept], {c: w[1] for c, w in view["tie_breaker_winner"].items()
                                         if len(result.get("definitions", result)["qualifying_child_claims"][c]["candidates"]) > 1}
    worlds = [(h, answer(h)) for h in (hh, *(_apply(hh, [m]) for m in values[:MAX_BRANCHES]))]
    return [text for text, opposite in _entered(hh, unknown)
            if any(base is not None and (new := answer(_apply(h, [opposite]))) is not None and new != base for h, base in worlds)]


def facts_used(hh, unknown, age_of, entered):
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
    income = [f"{row['id']}: {kind} {amount}" for row in people if row["income"] != "none given"
              for kind, amount in row["income"].items()]
    return {
        **({"entered_as_given": entered,
            "entered_check": "Each of these was entered as a fact and can change this answer. Check each against the question. If the "
                             "question does not state one, leave it out or mark it unknown and call calculate again."} if entered else {}),
        "income_counted": income or "none",
        "income_check": "This result counts only the income in income_counted. If the question mentions any income that is not in "
                        "income_counted, call calculate again with it under its own name, not as another type, even if it will "
                        "be refused, and tell the user that it is not in this result.",
        "people": people,
        "relationships": [f"{r['person']} is {r['is']} of {r['of']}" for r in hh.get("relationships", [])] or "none given",
        "living_together": living or "none given",
        "not_given": "Anything the call left out counted as no or none, except an SSN counted as valid and a home counted as in the "
                     "United States; the readings that matter are in conditions, assumed and missing_facts.",
        "check": "Compare this with the question: every person, every kind of income, who is related to whom and who lived "
                 "with whom. If anything is missing or different, correct it and call calculate again before answering.",
    }
