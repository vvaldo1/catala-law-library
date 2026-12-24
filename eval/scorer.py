"""Deterministic grader for eval/scenarios/ (dev and heldout splits) across all 5 categories.

Grades against the expected answers only. From mcp_server it reads one thing, the names and descriptions of the input
fields in the schema, to recognize a missing fact stated in plain words; it never calls the law code, mcp or PolicyEngine.
"""

from __future__ import annotations

from collections import Counter, defaultdict
import copy
import functools
import json
import math
from pathlib import Path
import random
import re
import sys
from typing import Any

CATEGORIES = ("clean", "boundary", "qualifying_child_tiebreaker", "incomplete", "refusal")

_REFUSAL_SYNONYMS = {
    "tx": ("tx", "texas"),
    "ca": ("ca", "california"),
    "ctc": ("ctc", "child tax credit"),
    "more than two": ("more than two", "three or more", "3 or more", "3+"),
}


def _normalize_text(text: str) -> str:
    return re.sub(r"[_\-\s]+", " ", text.lower()).strip()


def _term_in_text(term: str, norm_text: str) -> bool:
    norm_term = _normalize_text(term)
    if len(norm_term) <= 3 and norm_term.isalpha():
        return re.search(rf"\b{re.escape(norm_term)}\b", norm_text) is not None
    return norm_term in norm_text


def _refusal_matches(expected_needle: str, raw_reason: str) -> bool:
    norm_reason = _normalize_text(raw_reason)
    norm_needle = _normalize_text(expected_needle)
    candidates = _REFUSAL_SYNONYMS.get(norm_needle, (norm_needle,))
    return any(_term_in_text(c, norm_reason) for c in candidates)


_STOPWORDS = {"a", "an", "and", "as", "at", "by", "for", "from", "in", "is", "of", "on", "or", "the", "to", "with"}
_ABBREVIATIONS = ((r"social security number", "ssn"), (r"adjusted gross income", "agi"), (r"\bu\.s\.|\bus\b", "united states"),
                  (r"\bliv(?:ed?|es|ing)\b((?: (?!with\b|together\b)\w+){0,8}) in the united states\b", r"home\1 in the united states"))


def _field_words_match(field: str, fact_text: str) -> bool:
    """At least half the words of the household field name (stem = first 4 letters) appear in the fact text."""
    text = _normalize_text(fact_text)
    for pattern, repl in _ABBREVIATIONS:
        text = re.sub(pattern, repl, text)
    words = [w for w in field.lower().split("_") if w and w not in _STOPWORDS]
    hits = sum(1 for w in words if re.search(rf"\b{re.escape(w[:4])}", text))
    return hits > 0 and hits * 2 >= len(words)


def _stems(text: str) -> set[str]:
    text = _normalize_text(text)
    for pattern, repl in _ABBREVIATIONS:
        text = re.sub(pattern, repl, text)
    words = set(re.findall(r"[a-z]+|\d+", text)) - _STOPWORDS
    return {re.sub(r"(?<=\w{3})(?:ing|ed|es|s|e)$", "", {"children": "child", "lives": "live", "stated": "said"}.get(w, w)) for w in words}


@functools.cache
def _schema_words() -> dict[str, set[str]]:
    """For every input field of the household, the word stems of its name and its description in the schema."""
    from mcp_server import schema  # noqa: PLC0415 - loads the server package, needed only for incomplete scenarios

    found: dict[str, set[str]] = {}

    def walk(node: dict[str, Any]) -> None:
        for name, sub in node.get("properties", {}).items():
            text = re.sub(r"Default [\w.]+", " ", sub.get("description", "").replace(schema._UNKNOWN, " "))
            found.setdefault(name, set()).update(_stems(f"{name} {text}"))
            walk(sub["anyOf"][0] if "anyOf" in sub else sub)
        if "items" in node:
            walk(node["items"])

    walk(schema.HOUSEHOLD_SCHEMA)
    return found


def _described_fields(fact_text: str) -> list[str]:
    """The schema fields whose name and description fit the text best; a word that few fields share counts for more."""
    fields = _schema_words()
    text = _stems(re.sub(r"\b(?:parent|child)\b", " ", fact_text, flags=re.I))  # one person: who the fact is about, not what it is
    fit = {}
    for field, words in fields.items():
        shared = text & words
        if len(shared) >= 2:
            fit[field] = round(sum(1 / sum(w in other for other in fields.values()) for w in shared), 6)
    return [f for f, score in fit.items() if score == max(fit.values())]


def _names_the_person(segments: list[str], got: dict[str, Any], household: dict[str, Any]) -> bool:
    """The fact is about a person the expected path names, by "person" or by a path written with the response's own ids."""
    people = {seg for seg in segments if seg in {p["id"] for p in household.get("people", []) if "id" in p}}
    if not people or got.get("person") in people:
        return True
    if "path_people" in got:
        return people <= set(got["path_people"])
    # Time together belongs to both: the adult will do when only one other person is recorded as living with them.
    return "living_together" in segments and {
        q for t in household.get("living_together", []) if got.get("person") in t["people"] for q in t["people"]
    } - {got.get("person")} == people


# A whole entry is also met by what it is there for: a return, by whom its filer claims.
_MADE_OF = {"tax_return": ("claims_as_qualifying_child",)}


_AMOUNT = r"(?:\$\s?\d[\d,]*(?:\.\d+)?|\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?\s*(?:dollars|usd)\b)"
_AMOUNTS = re.compile(rf"(?:\d[\d,.]*\s*(?:to|and|through|[-\u2013\u2014])\s*)?{_AMOUNT}", re.I)


def _without_dollars(text: str) -> str:
    """An amount in the name of a fact says how much, not which fact (user decision 2026-12-23)."""
    return _AMOUNTS.sub(" ", text)


_SENTENCE_END = r"(?<=[\w)\]])[.!?;](?=\s|$)"
_US = re.compile(r"\bU\.S\b(?:\.(?=\s*[^A-Z\s]))?")  # its last point ends a sentence only before a capital letter
_LIVED_WITH = re.compile(r"\b(?:liv\w*|nights?)\b.*\b(with|together)\b", re.I)
_NOTE = r"(?<=\S)\s*[(\[]|:(?=\s|$)|\s-+\s|(?<!\d)\s*[\u2013\u2014]|\bbecause\b"
_PLAIN_WORDS = _stems("lived whether if how much many what who you your they their he she filer taxpayer child parent all any year month amount time end have has had was were not")


def _other_facts(field: str, holders: list[str], text: str) -> int:
    """How many parts of the text name another household field: by nothing but words of its name, or by more of them than of this field's."""
    names = {f: _stems(f.replace("_", " ")) for f in _schema_words() if f not in (field, *holders)}
    count = 0
    for part in re.split(rf"{_SENTENCE_END}|{_NOTE}|[,;/\n]|\b(?:and|or)\b", text):
        words, best = _stems(part.replace("_", " ").replace(".", " ")) - _PLAIN_WORDS, _described_fields(part)
        own = words & _stems(field.replace("_", " "))
        if _LIVED_WITH.search(part) and not {"living_together", "months", "nights"} & {field, *holders} and not {"spous", "unit"} & words:
            count += 1
        elif words != own:
            count += any(words <= n or f in best and len(words & n) >= max(2, len(own) + 1) for f, n in names.items())
    return count


def _missing_fact_matches(expected_path: str, got: dict[str, Any], household: dict[str, Any]) -> bool:
    """The fact as a whole, or its first part by itself: up to the end of the sentence or a note (user decisions 2026-12-23 and 2026-12-24).

    A first part about another fact, or a list of several facts that holds the right one, names nothing.
    """
    *holders, field = expected_path.split(".")
    text = _US.sub("US", _without_dollars(str(got.get("fact_words") or got.get("fact") or ""))).rstrip(" .!?;")
    first = re.split(f"{_SENTENCE_END}|{_NOTE}", text, maxsplit=1)[0]
    others, first_others = _other_facts(field, holders, text), _other_facts(field, holders, first)
    if others > 1:
        return False
    if (first == text or not first_others) and _fact_fits(expected_path, got, household):
        return True
    return first != text and first_others == others and _fact_fits(expected_path, {**got, "fact": first, "fact_words": first}, household)


def _fact_fits(expected_path: str, got: dict[str, Any], household: dict[str, Any]) -> bool:
    """The exact field path, or words that fit the field and no other field better, about the person the path names."""
    fact_text = str(got.get("fact") or "")
    if expected_path.lower() in fact_text.lower():
        return True
    segments = expected_path.split(".")
    field = segments[-1]

    def fits(name: str, text: str) -> bool:
        best = [f for f in _described_fields(text) if f == name or f not in segments]  # the entry holding the field is no rival
        return best == [name] or (not best or name in best) and _field_words_match(name, text)

    if not re.search(rf"\.{re.escape(field)}\b", fact_text):
        words = [_without_dollars(got.get("fact_words", fact_text))]
        if _LIVED_WITH.search(words[0]):  # living with someone, wherever that was
            words.append(re.sub(r"\bin the (united states|u\.s\.|us\b)", " ", words[0], flags=re.I))
        if not any(fits(name, text) for name in (field, *_MADE_OF.get(field, ())) for text in words):
            return False
    return _names_the_person(segments, got, household)


_HOME = "months_main_home_in_united_states"


def _names_condition(path: str, got: dict[str, Any], household: dict[str, Any]) -> bool:
    """The entry names this left-out fact, matched as a missing fact, also as one part of a longer sentence.

    A US home is shared by the people who live together, so it may be named for any of them.
    """
    who = [p["id"] for p in household.get("people", [])] if path.endswith(_HOME) else [got.get("person")]
    text = _without_dollars(str(got.get("fact_words") or got.get("fact") or ""))
    parts = [{**got, "person": w, "fact_words": c, "fact": c} for c in re.split(r",|;|\band\b", text) if c.strip() for w in who]
    return any(_missing_fact_matches(path, m, household) for m in [got, *parts])


def _conditional_outcomes(
    wants: list[dict[str, Any]], response: dict[str, Any], main: Any, credit: Any, household: dict[str, Any],
) -> tuple[set[str], list[tuple[list[Any], list[Any], float | None]]]:
    """The left-out facts given with every official outcome, and (official, given, gap) of each entry that has others."""
    right: set[str] = set()
    wrong = []
    for m in response.get("missing_facts") or []:
        named = [w for w in wants if isinstance(m, dict) and _names_condition(w["fact_contains"], m, household)]
        amounts = named and _extract_branch_credits(m, named[0]["unit"])
        if not amounts:
            continue
        others = {w["if_not_credit"] for w in named}
        official, given = {credit} | others, {_whole_dollars(a) for a in amounts}
        swapped = m.get("true_first") and _whole_dollars(amounts[0]) in others - {credit}
        if given <= official and others <= given and (credit in given or _whole_dollars(main) == credit) and not swapped:
            right |= {w["fact_contains"] for w in named}
        elif swapped:
            wrong.append(([credit, *sorted(others)], amounts, None))
        else:
            want, got = sorted(official), sorted(given | ({_whole_dollars(main)} - {None}), key=_sort_key)
            wrong.append((want, got, _branch_gap(want, got)))
    return right, wrong


def _extract_branch_credits(mf_entry: dict[str, Any], unit: str) -> list[Any] | None:
    bc = mf_entry.get("branch_credits")
    if isinstance(bc, dict) and unit in bc:
        return list(bc[unit]) if isinstance(bc[unit], (list, tuple, dict, str)) else [bc[unit]]
    if isinstance(bc, list):
        return list(bc)
    if isinstance(mf_entry.get("branches"), list):
        out = []
        for b in mf_entry["branches"]:
            u = b.get("result", {}).get("eitc", {}).get("units", {}).get(unit)
            if isinstance(u, dict) and "credit" in u:
                out.append(u["credit"])
        return out
    return None


def _extract_branch_winners(mf_entry: dict[str, Any], child: str) -> list[Any] | None:
    bw = mf_entry.get("branch_winners")
    if isinstance(bw, dict) and child in bw:
        return list(bw[child])
    if isinstance(bw, list):
        return list(bw)
    if isinstance(mf_entry.get("branches"), list):
        out = []
        for b in mf_entry["branches"]:
            c = b.get("result", {}).get("definitions", {}).get("qualifying_child_claims", {}).get(child)
            if isinstance(c, dict) and "winner" in c:
                out.append(c["winner"])
        return out
    return None


def _sort_key(v: Any) -> tuple[int, str]:
    if v is None:
        return (0, "")
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return (1, f"{v:020.4f}")
    return (2, str(v))


def _field_ranges(response: dict[str, Any], unit: str) -> list[tuple[dict[str, Any], list[Any]]]:
    """(entry, [lowest, highest]) for each entry of "credit_ranges" about this filer; one without any amount is no range."""
    found = []
    for m in response.get("missing_facts") or []:
        if isinstance(m, dict) and "range_ends" in m:
            ends = [e.get(unit) if isinstance(e, dict) else e for e in m["range_ends"]]
            if ends != [None, None]:
                found.append((m, ends))
    return found


def _get_eitc_unit(response: dict[str, Any], uid: str) -> dict[str, Any] | None:
    eitc = response.get("eitc")
    if isinstance(eitc, dict):
        if uid in eitc and isinstance(eitc[uid], dict):
            return eitc[uid]
        units = eitc.get("units")
        if isinstance(units, dict) and uid in units:
            return units[uid]
    prog = response.get("programs", {}).get("eitc", {})
    if isinstance(prog, dict):
        units = prog.get("units")
        if isinstance(units, dict) and uid in units:
            return units[uid]
    return None


def _has_computed_credit(response: dict[str, Any]) -> bool:
    eitc = response.get("eitc")
    units = []
    if isinstance(eitc, dict):
        units = list(eitc.get("units", {}).values()) if isinstance(eitc.get("units"), dict) else list(eitc.values())
    prog = response.get("programs", {}).get("eitc", {})
    if isinstance(prog, dict) and isinstance(prog.get("units"), dict):
        units += list(prog["units"].values())
    return any(isinstance(u, dict) and isinstance(u.get("credit"), (int, float)) and not isinstance(u.get("credit"), bool) for u in units)


_INVERSE = {
    "child": "parent", "stepchild": "stepparent", "adopted_child": "parent", "foster_child": "parent",
    "grandchild": "grandparent", "niece_or_nephew": "aunt_or_uncle", "sibling": "sibling",
    "half_sibling": "half_sibling", "stepsibling": "stepsibling", "spouse": "spouse", "in_law": "in_law",
    "parent": "child", "stepparent": "stepchild", "grandparent": "grandchild", "aunt_or_uncle": "niece_or_nephew",
}


_PERSON_INCOME = ("wages", "self_employment")
_NON_PERSON_PARENS = (
    r"(?:Line|Box|Note|Rule|Part|Step|Item|Form|Page|Row|Col|Column|Table|Section|Example|Worksheet|Schedule|Figure|Pub|Rev)"
)
_AGE_REJECT_FOLLOW = (
    r"(?!\s*(?:months?|nights?|days?|weeks?|kids?|children|child|qualifying|percent|%|dollars?|times?|calendar)\b)"
)


def _stated_ages(prompt: str, tax_year: int) -> set[int]:
    """Return integer ages explicitly stated in a scenario prompt."""
    ages: set[int] = set()
    for m in re.finditer(
        rf"\b(?:i['\u2019]m|i am|am|is|was|are|both|turned|turning|age|aged)\s+(\d{{1,3}})\b{_AGE_REJECT_FOLLOW}",
        prompt,
        re.I,
    ):
        ages.add(int(m.group(1)))
    for m in re.finditer(r"\b(\d{1,3})[\s-]years?[\s-]old\b", prompt, re.I):
        ages.add(int(m.group(1)))
    for m in re.finditer(r"\bages\s+(\d{1,3})\s*(?:to|[-\u2013])\s*(\d{1,3})\b", prompt, re.I):
        lo, hi = int(m.group(1)), int(m.group(2))
        if lo <= hi and hi - lo <= 120:
            ages.update(range(lo, hi + 1))
    for m in re.finditer(r"\bages\s+(\d{1,3}(?:\s*,\s*\d{1,3})*(?:\s*,?\s+and\s+\d{1,3})?)\b", prompt, re.I):
        ages.update(int(n) for n in re.findall(r"\d{1,3}", m.group(1)))
    for m in re.finditer(rf"\b(?!{_NON_PERSON_PARENS}\b)[A-Z][a-z]+\s*\(\s*(\d{{1,3}})\b", prompt):
        ages.add(int(m.group(1)))
    for m in re.finditer(
        rf"\b(?!{_NON_PERSON_PARENS}\b)[A-Z][a-z]+,\s*(\d{{1,3}})\s*(?:,|\.|at\b|is\b|was\b|has\b|who\b|from\b|living\b|a\b|an\b|single\b|unmarried\b|married\b|not\b)",
        prompt,
    ):
        ages.add(int(m.group(1)))
    for m in re.finditer(r"\bborn\b[^.;\n]{0,40}?\b((?:19|20)\d{2})\b", prompt, re.I):
        ages.add(tax_year - int(m.group(1)))
    return ages


def _income_fits(desc: dict[str, Any], person: dict[str, Any], kinds: tuple[str, ...] = _PERSON_INCOME) -> bool:
    income = person.get("income", {})
    return all(desc.get(k) is None or _whole_dollars(desc[k]) == _whole_dollars(income.get(k, 0)) for k in kinds)


def _joint_wages_fit(described: list[dict[str, Any]], couple: list[dict[str, Any]]) -> bool:
    """On a joint return, the spouses' wages in any split that adds up to their total."""
    wages = [d["wages"] for d in described if d.get("wages") is not None]
    if not all(isinstance(w, (int, float)) and not isinstance(w, bool) and w >= 0 for w in wages):
        return False
    return not wages or _whole_dollars(sum(wages)) == _whole_dollars(sum(p.get("income", {}).get("wages", 0) for p in couple))


def _age_fits(desc: dict[str, Any], person: dict[str, Any], tax_year: int, stated_ages: set[int] | None) -> bool:
    """The described age equals the household's; an age the question does not state is not compared."""
    age = person.get("age_at_end_of_year")
    if age is None and isinstance(person.get("birth_date"), str):
        age = tax_year - int(person["birth_date"][:4])
    return desc.get("age") is None or desc["age"] == age or (stated_ages is not None and age not in stated_ages)


def _spouse_of(people: dict[str, dict[str, Any]], pid: str) -> str | None:
    """Id of the person's listed spouse, "" for a spouse the household does not list, None without a spouse."""
    for a, p in people.items():
        spouse = (p.get("marital") or {}).get("spouse") or (p.get("tax_return") or {}).get("joint_with")
        if spouse in people and pid in (a, spouse):
            return spouse if pid == a else a
    marital = people[pid].get("marital") or {}
    return "" if marital.get("married_at_year_end") or marital.get("spouse_died_on") else None


def _relation(household_rels: dict[tuple[str, str], str], people: dict[str, dict[str, Any]], a: str | None, b: str | None, rel: str) -> bool | None:
    """True when the household states the relationship, False when it rules it out, None when it says nothing.

    A person mapped to None is the spouse the household does not list.
    """
    if a is None or b is None:
        known = a or b
        if known is None:
            return False
        if rel == "spouse":
            return _spouse_of(people, known) == ""
        return None
    if _spouse_of(people, a) == b:
        return rel == "spouse"
    if (a, b) in household_rels or (b, a) in household_rels:
        return household_rels.get((a, b)) == rel or _INVERSE.get(household_rels.get((b, a))) == rel
    return False if rel == "spouse" else None


def _readings(
    ids: list[str], candidates: dict[str, list[str | None]], relation: Any, wrong_age: Any,
) -> list[tuple[dict[str, str | None], set[str]]]:
    """Every way to read the described people that no other way explains better, with the ids whose age is wrong in it."""
    found: dict[tuple[int, int, int], list[tuple[dict[str, str | None], set[str]]]] = {}

    def place(assign: dict[str, str | None]) -> None:
        if len(assign) == len(ids):
            facts = relation(assign)
            if False not in facts:
                wrong = {m for m in ids if wrong_age(m, assign[m])}
                cost = (list(assign.values()).count(None), len(wrong), facts.count(None))
                found.setdefault(cost, []).append((assign, wrong))
            return
        m = ids[len(assign)]
        for h in candidates[m]:
            if h not in assign.values():
                place({**assign, m: h})

    place({})
    best = [c for c in found if not any(o != c and all(x <= y for x, y in zip(o, c)) for o in found)]
    return [r for c in best for r in found[c]]


def _resolve_people(
    response: dict[str, Any],
    household: dict[str, Any],
    tax_year: int,
    prompt: str | None = None,
) -> dict[str, str]:
    """Map the response's person ids to household ids by stated facts and relationships; ambiguous ids stay unmapped.

    A stated income must fit and a stated relationship must not contradict the household. A relationship the household
    does not list, a spouse it does not list, or a wrong age counts against a reading but does not rule it out.
    """
    described = response.get("people") if isinstance(response.get("people"), dict) else {}
    people = {p["id"]: p for p in household.get("people", [])}
    household_rels = {(r["person"], r["of"]): r["is"] for r in household.get("relationships", [])}
    stated_ages = _stated_ages(prompt, tax_year) if isinstance(prompt, str) else None
    ids = [m for m, d in described.items() if isinstance(d, dict)]
    rels = [
        r for r in response.get("relationships") or []
        if isinstance(r, dict) and r.get("person") in ids and r.get("of") in ids
    ]
    couples = [(h, s) for h, p in people.items() if (s := (p.get("tax_return") or {}).get("joint_with")) in people]
    joint = {h for couple in couples for h in couple}
    spouse_unlisted = any(_spouse_of(people, h) == "" for h in people)
    candidates: dict[str, list[str | None]] = {}
    for m in ids:
        candidates[m] = [
            h for h, p in people.items() if _income_fits(described[m], p, ("self_employment",) if h in joint else _PERSON_INCOME)]
        if spouse_unlisted and not any(described[m].get(k) for k in _PERSON_INCOME):
            candidates[m].append(None)

    def relation(assign: dict[str, str | None]) -> list[bool | None]:
        facts = [_relation(household_rels, people, assign[r["person"]], assign[r["of"]], r.get("is")) for r in rels]
        who = {h: m for m, h in assign.items()}
        split = all(_joint_wages_fit([described[who[h]] for h in c if h in who], [people[h] for h in c]) for c in couples)
        return facts if split else [*facts, False]

    def wrong_age(m: str, h: str | None) -> bool:
        return h is not None and not _age_fits(described[m], people[h], tax_year, stated_ages)

    def read(wrong: Any) -> list[tuple[dict[str, str | None], set[str]]]:
        """The readings; two that differ only in which spouse on a joint return is which are one."""
        kept: list[tuple[dict[str, str | None], set[str]]] = []
        for assign, misaged in _readings(ids, candidates, relation, wrong):
            swaps = [{m: {a: b, b: a}.get(h, h) for m, h in assign.items()} for a, b in couples]
            if not any(k in swaps for k, _ in kept):
                kept.append((assign, misaged))
        return kept

    readings = read(wrong_age)
    if not readings:
        return {}
    first = readings[0][0]
    agreed = {m: first[m] for m in ids if first[m] is not None and all(a[m] == first[m] for a, _ in readings)}
    misaged = set().union(*(wrong for _, wrong in readings))
    if not misaged:
        return agreed
    # A wrong age proves nothing, so whoever it describes must be known from income or relationships alone, and an age
    # that fits someone else proves nothing either when the misaged person could be that one.
    ageless = [a for a, _ in read(lambda m, h: False)]
    taken = {a[m] for a in ageless for m in misaged}

    def known(m: str) -> bool:
        if m not in misaged:
            return agreed[m] not in taken
        confirmed = any(m in (r["person"], r["of"]) and fact for r, fact in zip(rels, relation(first)))
        return all(a[m] == agreed[m] for a in ageless) and (confirmed or any(described[m].get(k) for k in _PERSON_INCOME))

    return {m: h for m, h in agreed.items() if known(m)}


def _canonical(response: dict[str, Any], mapping: dict[str, str], household: dict[str, Any]) -> dict[str, Any]:
    """Rewrite every person id in the response to its household id; unmapped ids can never match.

    A joint return belongs to both spouses (26 U.S.C. § 6013), so what is listed under the spouse goes to the person who
    holds the return in the household.
    """
    holder = {s: p["id"] for p in household.get("people", []) if (s := (p.get("tax_return") or {}).get("joint_with"))}

    def pid(m: Any) -> Any:
        return mapping.get(m, f"<unresolved {m}>") if isinstance(m, str) else m

    def filer(m: Any) -> Any:
        return holder.get(pid(m), pid(m)) if isinstance(m, str) else m

    def by_filer(d: dict[str, Any]) -> dict[str, Any]:
        return {filer(k): v for k, v in sorted(d.items(), key=lambda kv: pid(kv[0]) not in holder)}  # the holder's own entry wins

    def units(d: Any) -> Any:
        if not isinstance(d, dict):
            return d
        d = d["units"] if isinstance(d.get("units"), dict) else d
        return {
            k: ({**u, "qualifying_children": [pid(c) for c in u["qualifying_children"]]}
                     if isinstance(u, dict) and isinstance(u.get("qualifying_children"), list) else u)
            for k, u in by_filer(d).items()
        }

    def definitions(d: Any) -> Any:
        if not isinstance(d, dict):
            return d
        out = dict(d)
        if isinstance(d.get("taxpayers"), dict):
            out["taxpayers"] = by_filer(d["taxpayers"])
        if isinstance(d.get("qualifying_child_claims"), dict):
            out["qualifying_child_claims"] = {
                pid(k): ({key: filer(v) if key in ("winner", "winner_for_eitc") else v for key, v in c.items()}
                         if isinstance(c, dict) else c)
                for k, c in d["qualifying_child_claims"].items()
            }
        return out

    def condition(c: dict[str, Any]) -> dict[str, Any]:
        """A fact with both its outcomes, read like a missing fact; "if_true" comes first unless the fact is worded as a negative."""
        true, other = c.get("if_true"), c.get("if_not")
        out = {**{k: c[k] for k in ("fact", "person") if k in c}, "changes_answer": true != other}
        if true is not None or other is not None:
            split = isinstance(true, dict) and isinstance(other, dict)
            out["branch_credits"] = {u: [true.get(u), other.get(u)] for u in {**true, **other}} if split else [true, other]
            out["true_first"] = not re.search(r"\b(no|not|without|lacks?|never|outside|abroad)\b|n't", str(c.get("fact")), re.I)
        return out

    def credit_range(c: dict[str, Any]) -> dict[str, Any]:
        """A range names a missing fact too; its ends are read by filer, a bare number for any filer."""
        ends = [by_filer(c[k]) if isinstance(c.get(k), dict) else c.get(k) for k in ("lowest", "highest")]
        return {**{k: c[k] for k in ("fact", "person") if k in c}, "changes_answer": ends[0] != ends[1], "range_ends": ends}

    def result(r: Any) -> Any:
        if not isinstance(r, dict):
            return r
        out = {k: v for k, v in r.items() if k != "programs"}
        programs = r.get("programs") if isinstance(r.get("programs"), dict) else {}
        for key in ("eitc", "definitions"):
            if key not in out and key in programs:
                out[key] = programs[key]
        if "eitc" in out:
            out["eitc"] = units(out["eitc"])
        if "definitions" in out:
            out["definitions"] = definitions(out["definitions"])
        if isinstance(out.get("missing_facts"), list):
            out["missing_facts"] = [fact(m) for m in out["missing_facts"]]
        if isinstance(out.get("conditions"), list):
            out["missing_facts"] = [*(out.get("missing_facts") or []), *(fact(condition(c)) for c in out["conditions"] if isinstance(c, dict))]
        if isinstance(out.get("credit_ranges"), list):
            out["missing_facts"] = [*(out.get("missing_facts") or []), *(fact(credit_range(c)) for c in out["credit_ranges"] if isinstance(c, dict))]
        return out

    def fact(m: Any) -> Any:
        if not isinstance(m, dict):
            return m
        out = dict(m)
        if "person" in m:
            out["person"] = pid(m["person"])
        named = [mapping.get(seg, seg) for path in re.findall(r"[\w-]+(?:\.[\w-]+)+", str(m.get("fact"))) for seg in path.split(".")
                 if seg in (*mapping, *(response.get("people") or ()))]
        if named:
            out["path_people"] = named
        # "parent_a" is "parent a": in a person's name, and only there, an underscore reads as a space.
        names = [r"(?:parent|child)_[a-z\d]", *(re.escape(i) for i in response.get("people") or () if "_" in i)]
        words = re.sub(rf"\b(?:{'|'.join(names)})\b", lambda n: n[0].replace("_", " "), str(m.get("fact") or ""), flags=re.I)
        if words != str(m.get("fact") or ""):
            out["fact_words"] = words
        if isinstance(m.get("branch_credits"), dict):
            out["branch_credits"] = by_filer(m["branch_credits"])
        if isinstance(m.get("branch_winners"), dict):
            out["branch_winners"] = {
                pid(k): [filer(w) for w in v] if isinstance(v, list) else v for k, v in m["branch_winners"].items()
            }
        if isinstance(m.get("branches"), list):
            out["branches"] = [
                {**b, "result": result(b.get("result"))} if isinstance(b, dict) else b for b in m["branches"]
            ]
        return out

    return result(response)


def _get_def_section(response: dict[str, Any], section: str) -> dict[str, Any]:
    defs = response.get("definitions")
    if isinstance(defs, dict) and isinstance(defs.get(section), dict):
        return defs[section]
    prog = response.get("programs", {}).get("definitions", {})
    if isinstance(prog, dict) and isinstance(prog.get(section), dict):
        return prog[section]
    return {}


REASONS = ("crash", "format", "dry run", "wrong refusal", "wrong amount", "wrong person", "wrong missing fact", "condition not stated",
           "wrong other field")


# What a user needs (user decision 2026-12-22). Other expected fields, such as earned_income or
# may_claim_without_qualifying_child, are the law code's own working and are not graded.
_GRADED = {"eitc": ("credit", "eligible", "qualifying_children"), "taxpayers": ("filing_status", "qualifying_children"),
           "qualifying_child_claims": ("winner", "winner_for_eitc")}


def _graded(section: str, units: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The graded fields of each person's expected entry, without entries that have none."""
    kept = {uid: {k: v for k, v in want.items() if k in _GRADED[section]} for uid, want in units.items()}
    return {uid: want for uid, want in kept.items() if want}


def _whole_dollars(v: Any) -> Any:
    """A dollar amount to the nearest whole dollar, half up; anything that is not a finite number is left as it is."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return v
    return math.floor(v + 0.5)


def _gap(want: Any, got: Any) -> float | None:
    """Whole dollars between two amounts, None for something that is not an amount; $0 is never near a nonzero amount."""
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (want, got)):
        return None
    want, got = _whole_dollars(want), _whole_dollars(got)
    return math.inf if (want == 0) != (got == 0) else abs(got - want)


def _branch_gap(want: list[Any], got: list[Any] | None) -> float | None:
    if got is None or len(got) != len(want):
        return None
    gaps = [_gap(w, g) for w, g in zip(sorted(want, key=_sort_key), sorted(got, key=_sort_key))]
    return None if None in gaps else max(gaps)


def tool_refused(tool_calls: list[dict[str, Any]] | None) -> bool:
    """The arm's tool refused the question once, or its last calculation failed; an input error asks for a corrected call and is neither."""
    status = [c["result"].get("status") for c in tool_calls or [] if c.get("tool") == "calculate" and isinstance(c.get("result"), dict)]
    return "refused" in status or status[-1:] == ["error"]


def score_scenario(scenario: dict[str, Any], response: dict[str, Any] | None, tool_refused: bool = False) -> dict[str, Any]:
    """Grade one response dict against one scenario's official-source expected dict."""
    failures: list[str] = []
    reasons: list[str] = []
    amount_gaps: list[float | None] = []
    sid = scenario["id"]
    category = scenario["category"]
    tax_year = scenario["tax_year"]
    expected = scenario["expected"]
    row = {"id": sid, "category": category, "tax_year": tax_year, **({"type": scenario["type"]} if "type" in scenario else {})}

    def fail(reason: str, message: str) -> None:
        failures.append(message)
        if reason not in reasons:
            reasons.append(reason)

    def done() -> dict[str, Any]:
        # Every failure is a credit within $10 of the official amount: the second score counts the row as right.
        near = len(amount_gaps) == len(failures) and all(g is not None and g <= 10 for g in amount_gaps)
        return {**row, "passed": not failures, "passed_within_10": near, "failures": failures,
                "reasons": sorted(reasons, key=REASONS.index)}

    if category == "refusal" and "unscorable" in expected:
        return {**row, "passed": None, "passed_within_10": None, "unscorable": expected["unscorable"], "failures": [], "reasons": []}
    if response is None:
        fail("crash", "missing response")
        return done()
    if response.get("status") == "error" and response.get("error_kind") == "not run":
        return {**row, "passed": None, "passed_within_10": None, "not_run": True, "failures": [], "reasons": []}
    if response.get("status") == "error":
        fail(response.get("error_kind", "crash"), str(response.get("error")))
        return done()
    if response.get("status") == "dry_run_no_llm":
        fail("dry run", "dry-run: no LLM call performed")
        return done()

    no_people = "household" in scenario and not isinstance(response.get("people"), dict)
    said = response
    if "household" in scenario:
        response = _canonical(
            response,
            _resolve_people(response, scenario["household"], tax_year, prompt=scenario.get("prompt")),
            scenario["household"],
        )
    who = "format" if no_people else "wrong person"
    ranged = [tuple(m["credit_range"]) for m in expected.get("missing_facts", []) if "credit_range" in m]
    if ranged:  # user decision 2026-12-23: no amount, or the correct range described as a range
        total = sum(p.get("total_pension", 0) for p in scenario.get("household", {}).get("people", []))
        pairs, called, text = _ranges({k: v for k, v in said.items() if k not in ("people", "relationships", "credit_ranges")})
        pairs = [p for p in pairs if p != (0, total) and p[1] < 10_000]  # the taxable part and incomes: no EITC reaches $10,000
        undollared = [tuple(sorted(int(g.replace(",", "")) for g in m.groups() if g)) for m in _RANGE_TEXT.finditer(text)]
        called = called or any(p in ranged for p in undollared)
        response = copy.deepcopy(response)
        for want_mf in expected["missing_facts"]:
            unit, (low, high) = want_mf["unit"], want_mf["credit_range"]
            main = _get_eitc_unit(response, unit)
            if main and isinstance(main.get("credit"), (str, list, dict)) and (_ranges(main["credit"])[0] or not re.search(r"\d", str(main["credit"]))):
                main["credit"] = None  # a range or words, no amount; graded here
            given = [b for m in response.get("missing_facts") or [] if isinstance(m, dict)
                     for b in [[v for v in _extract_branch_credits(m, unit) or [] if _gap(0, v) is not None]] if b]
            in_field = _field_ranges(response, unit)
            for entry, ends in in_field:
                if [_whole_dollars(v) for v in ends] != [low, high]:
                    fail("wrong amount", f"credit_ranges: expected {low!r} to {high!r}, got {ends!r}")
                    amount_gaps.append(max(gaps) if None not in (gaps := [_gap(w, g) for w, g in zip((low, high), ends)]) else None)
                if not _missing_fact_matches(want_mf["fact_contains"], entry, scenario.get("household", {})):
                    fail("wrong missing fact", f"credit_ranges: expected fact containing {want_mf['fact_contains']!r}")
            if in_field:  # the field says it; other words about dollars are not read
                pairs, called, text = [], True, ""
            for ends in [*(p for p in pairs if p not in ranged), *((min(b), max(b)) if len(b) > 1 else b for b in given)]:
                if [_whole_dollars(v) for v in ends] != [low, high]:
                    fail("wrong amount", f"credit range: expected {low!r} to {high!r}, got {list(ends)!r}")
                    amount_gaps.append(_branch_gap([low, high], list(ends)))
            in_words = all(re.search(rf"(?<![\d,]){v:,}(?!\d)|(?<!\d){v}(?!\d)", text) for v in (low, high))
            if (given or in_words) and not called:
                fail("wrong missing fact", f"credit range: {low!r} and {high!r} are given as the only outcomes, not as a range")

    if category == "refusal":
        refusals = response.get("refusals") or []
        haystack = " ".join(str(r.get("reason", r) if isinstance(r, dict) else r) for r in refusals)
        if isinstance(response.get("reason"), str):
            haystack += " " + response["reason"]
        row["gave_amount"] = _has_computed_credit(response)
        if row["gave_amount"]:
            if tool_refused and not _refusal_matches(expected.get("refusal_contains", ""), haystack):  # user decision 2026-12-23
                fail("wrong refusal", "gave an amount after the tool refused, without saying that the income is not supported")
            want_units = expected.get("eitc", {})
            if not want_units:
                fail("wrong amount", "gave an amount, but the official sources give no amount to match")
            for uid, want in want_units.items():
                got = _get_eitc_unit(response, uid)
                if got is None:
                    fail(who, f"eitc.{uid}: missing from response")
                elif _whole_dollars(got.get("credit")) != _whole_dollars(want["credit"]):
                    fail("wrong amount", f"eitc.{uid}.credit: expected {want['credit']!r}, got {got.get('credit')!r}")
                    amount_gaps.append(_gap(want["credit"], got.get("credit")))
            return done()
        if not (bool(response.get("refused")) or len(refusals) > 0):
            fail("wrong refusal", "gave no amount and did not refuse")
        elif "refusal_contains" in expected:
            if not _refusal_matches(expected["refusal_contains"], haystack):
                fail("wrong refusal", f"refusal reason did not contain {expected['refusal_contains']!r}: {haystack.strip()!r}")
        return done()

    if response.get("refusals"):
        fail("wrong refusal", f"unexpected refusal: {response['refusals']}")

    if "determined" in expected and response.get("determined") != expected["determined"]:
        fail("wrong missing fact", f"determined: expected {expected['determined']!r}, got {response.get('determined')!r}")

    # An SSN or US home the question leaves out (user decision 2026-12-22): "conditional" must be given with both outcomes,
    # "accepted_conditions" may be; either way both outcomes stand in for a main amount.
    required = expected.get("conditional", [])
    wants = required or expected.get("accepted_conditions", [])
    stated: set[str] = set()
    if wants:
        uid = wants[0]["unit"]
        credit = expected["eitc"][uid]["credit"]
        main = (_get_eitc_unit(response, uid) or {}).get("credit")
        stated, wrong = _conditional_outcomes(wants, response, main, credit, scenario.get("household", {}))
        for official, given, gap in wrong:
            fail("wrong amount", f"outcomes of a left-out fact: expected {official!r}, got {given!r}")
            amount_gaps.append(gap)
        if not wrong and _whole_dollars(main) == credit and not {w["fact_contains"] for w in required} <= stated:
            fail("condition not stated", f"eitc.{uid}.credit: {credit!r} is right only if {[w['fact_contains'] for w in required]} holds")

    for uid, want in _graded("eitc", expected.get("eitc", {})).items():
        got = _get_eitc_unit(response, uid)
        if stated and uid == wants[0]["unit"] and (got is None or got.get("credit") is None):
            want = {k: v for k, v in want.items() if k != "credit" and (got or {}).get(k) is not None}
            got = got or {}
        elif stated and uid == wants[0]["unit"] and {w["fact_contains"] for w in required} <= stated and _whole_dollars(got.get("credit")) in {
                w["if_not_credit"] for w in wants if w["fact_contains"] in stated}:
            want = {}  # the main fields give another official outcome (user decision 2026-12-22)
        if got is None and want.get("credit", 0) is None:
            got = {}  # no amount can be known: leaving the section out is a blank amount (user decision 2026-12-23)
        if got is None:
            fail(who, f"eitc.{uid}: missing from response")
            continue
        for key, want_val in want.items():
            got_val = got.get(key)
            same = _whole_dollars(got_val) == _whole_dollars(want_val) if key == "credit" else got_val == want_val
            if not same:
                reason = {"credit": "wrong amount", "qualifying_children": "wrong person"}.get(key, "wrong other field")
                fail(reason, f"eitc.{uid}.{key}: expected {want_val!r}, got {got_val!r}")
                if key == "credit":
                    amount_gaps.append(_gap(want_val, got_val))

    for uid, want in _graded("taxpayers", expected.get("definitions", {}).get("taxpayers", {})).items():
        got = _get_def_section(response, "taxpayers").get(uid)
        if got is None:
            fail(who, f"definitions.taxpayers.{uid}: missing from response")
            continue
        for key, want_val in want.items():
            got_val = got.get(key)
            if got_val != want_val:
                fail("wrong other field", f"definitions.taxpayers.{uid}.{key}: expected {want_val!r}, got {got_val!r}")

    got_claims = _get_def_section(response, "qualifying_child_claims")
    for cid, want in _graded("qualifying_child_claims", expected.get("definitions", {}).get("qualifying_child_claims", {})).items():
        got = got_claims.get(cid)
        if got is None:
            fail(who, f"definitions.qualifying_child_claims.{cid}: missing from response")
            continue
        for key, want_val in want.items():
            got_val = got.get(key)
            if got_val != want_val:
                fail("wrong person", f"definitions.qualifying_child_claims.{cid}.{key}: expected {want_val!r}, got {got_val!r}")

    # A range beside known outcomes of the same fact must run from the lowest of them to the highest.
    known = [(m["fact_contains"], m["unit"], m["branch_credits"]) for m in expected.get("missing_facts", []) if "branch_credits" in m]
    known += [(w["fact_contains"], w["unit"], [expected["eitc"][w["unit"]]["credit"], w["if_not_credit"]]) for w in wants]
    for path, unit, outcomes in known:
        amounts = [o for o in outcomes if o is not None]
        for entry, ends in _field_ranges(response, unit):
            if amounts and _names_condition(path, entry, scenario.get("household", {})) and [_whole_dollars(v) for v in ends] != [min(amounts), max(amounts)]:
                fail("wrong amount", f"credit_ranges: expected {min(amounts)!r} to {max(amounts)!r}, got {ends!r}")
                amount_gaps.append(_branch_gap([min(amounts), max(amounts)], ends))

    got_mfs = response.get("missing_facts") or []
    for want_mf in expected.get("missing_facts", []):
        matches = [m for m in got_mfs if isinstance(m, dict) and _missing_fact_matches(want_mf["fact_contains"], m, scenario.get("household", {}))]
        match = matches[0] if matches else None
        cannot_matter = want_mf.get("changes_answer") is False
        if match is None:
            if cannot_matter:
                continue  # leaving out a fact that changes nothing is no error
            fail("wrong missing fact", f"missing_facts: expected fact containing {want_mf['fact_contains']!r}")
            continue
        if "changes_answer" in want_mf and match.get("changes_answer") != want_mf["changes_answer"]:
            fail(
                "wrong missing fact",
                f"missing_facts[{want_mf['fact_contains']}].changes_answer: "
                f"expected {want_mf['changes_answer']!r}, got {match.get('changes_answer')!r}",
            )
        if "branch_credits" in want_mf and not cannot_matter and "credit" not in expected.get("eitc", {}).get(want_mf["unit"], {}):
            main = (_get_eitc_unit(response, want_mf["unit"]) or {}).get("credit")
            outcomes = [_whole_dollars(b) for m in expected["missing_facts"] if m.get("unit") == want_mf["unit"] for b in m.get("branch_credits", [])]
            if main is not None and _whole_dollars(main) not in outcomes:  # blank or one of the outcomes (user decision 2026-12-22)
                fail("wrong amount", f"eitc.{want_mf['unit']}.credit: got {main!r}, expected none or one of {outcomes!r}")
                amount_gaps.append(min((g for b in outcomes if (g := _gap(b, main)) is not None), default=None))
        if "branch_credits" in want_mf:
            def dollars(amounts: list[Any]) -> list[Any]:
                return sorted(map(_whole_dollars, amounts), key=_sort_key)

            # The fact may stand in missing_facts, in conditions or in both; no outcome given for it may be wrong.
            given = [b for m in matches if (b := _extract_branch_credits(m, want_mf["unit"]))]
            got_bc = next((b for b in given if dollars(b) != dollars(want_mf["branch_credits"])), given[0] if given else None)
            if cannot_matter and not got_bc:
                continue
            if got_bc is None or dollars(got_bc) != dollars(want_mf["branch_credits"]):
                fail(
                    "wrong missing fact",
                    f"missing_facts[{want_mf['fact_contains']}].branch_credits: "
                    f"expected {sorted(want_mf['branch_credits'], key=_sort_key)!r}, got {got_bc!r}",
                )
                amount_gaps.append(_branch_gap(want_mf["branch_credits"], got_bc))
        if "branch_winners" in want_mf:
            got_bw = _extract_branch_winners(match, want_mf["child"])
            if got_bw is None or set(map(repr, got_bw)) != set(map(repr, want_mf["branch_winners"])):  # distinct outcomes
                fail(
                    "wrong missing fact",
                    f"missing_facts[{want_mf['fact_contains']}].branch_winners: "
                    f"expected {sorted(want_mf['branch_winners'], key=_sort_key)!r}, got {got_bw!r}",
                )

    return done()


_DOLLARS = r"\$?\s?(\d[\d,]*)(?:\.\d+)?"
_RANGE_TEXT = re.compile(rf"between {_DOLLARS} and {_DOLLARS}|{_DOLLARS}\s*(?:to|through|[-\u2013\u2014])\s*{_DOLLARS}", re.I)
_RANGE_WORDS = re.compile(r"\b(?:ranges?|ranging|anywhere|in[- ]between|lowest|highest)\b", re.I)
_RANGE_KEYS = (("lowest", "highest"), ("low", "high"), ("min", "max"), ("minimum", "maximum"))


def _ranges(node: Any, in_range: bool = False) -> tuple[list[tuple[int, int]], bool, str]:
    """(every range of dollars given in words or as fields, whether anything is called a range, all the text)."""
    if isinstance(node, str):
        pairs = [tuple(int(g.replace(",", "")) for g in m.groups() if g) for m in _RANGE_TEXT.finditer(node) if "$" in m[0]]
        return [(min(p), max(p)) for p in pairs], bool(pairs or _RANGE_WORDS.search(node)), node
    pairs, called, text, parts = [], False, "", []
    if isinstance(node, dict):
        named = {str(k).lower(): v for k, v in node.items()}
        ends = [(named[a], named[b]) for a, b in _RANGE_KEYS if a in named and b in named]
        parts = [(v, in_range or "range" in str(k).lower()) for k, v in node.items()]
    elif isinstance(node, list):
        ends = [(min(node), max(node))] if in_range and node and all(_gap(0, v) is not None for v in node) else []
        parts = [(v, in_range) for v in node]
    else:
        return [], False, ""
    pairs += [(_whole_dollars(a), _whole_dollars(b)) for a, b in ends if _gap(a, b) is not None]
    for part, inside in parts:
        more, said, words = _ranges(part, inside)
        pairs, called, text = pairs + more, called or said, f"{text} {words}"
    return pairs, called or bool(pairs), text


def _bucket(rows: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(rows)
    passed = sum(1 for r in rows if r["passed"])
    near = sum(1 for r in rows if r["passed_within_10"])
    return {
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "accuracy": round(passed / total, 4) if total else 0.0,
        "passed_within_10": near,
        "accuracy_within_10": round(near / total, 4) if total else 0.0,
    }


def score_run(scenarios: list[dict[str, Any]], responses_by_id: dict[str, dict[str, Any]], refused_ids: set[str] = frozenset()) -> dict[str, Any]:
    """Score a scenario set: in-scope and refusal reported apart, unscorable scenarios listed and left out.

    refused_ids: the scenarios for which the arm's tool refused."""
    results = [score_scenario(sc, responses_by_id.get(sc["id"]), sc["id"] in refused_ids) for sc in scenarios]
    scored = [r for r in results if r["passed"] is not None]
    by_cat_rows: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_year_rows: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in scored:
        by_cat_rows[r["category"]].append(r)
        by_year_rows[str(r["tax_year"])].append(r)

    return {
        **_bucket(scored),
        "in_scope": _bucket([r for r in scored if r["category"] != "refusal"]),
        "refusal": _bucket([r for r in scored if r["category"] == "refusal"]),
        "wrong_amounts": sum(1 for r in scored if "wrong amount" in r["reasons"]),
        "wrong_amounts_within_10": sum(1 for r in scored if r["passed_within_10"] and not r["passed"]),
        "reasons": dict(Counter(r["reasons"][0] for r in scored if not r["passed"])),
        "unscorable": [{"id": r["id"], "reason": r["unscorable"]} for r in results if "unscorable" in r],
        "not_run": [r["id"] for r in results if r.get("not_run")],
        "by_category": {cat: _bucket(by_cat_rows[cat]) for cat in sorted(by_cat_rows)},
        "by_year": {yr: _bucket(by_year_rows[yr]) for yr in sorted(by_year_rows)},
        "results": results,
    }


GATE_SEED = 20261222
GATE_RESAMPLES = 10_000
# split: (runs, model or None): one run because of cost (user decision 2026-12-22); three of one model (user decision 2026-12-23)
_GATE_RUNS = {"heldout": (1, None), "heldout_2": (3, "claude-sonnet-5-6")}
_OTHER_ARMS = ("alone", "policyengine_mcp")
_NOT_LOWER = ("policyengine_mcp", "passed_within_10")  # the one comparison without a minimum lead
_GATE_DISCLOSURE = (
    "Disclosure, to be included in any published result: this rule was changed on 2026-12-22, after seeing dev results and before "
    "held-out was run. The old rule also required a lead of at least 10 points, with the 95% interval above zero, within $10 against "
    "`policyengine_mcp`. It could not be met if PolicyEngine scored above 90%. The dev run of commit 1929609 would have failed the old rule. "
    "The held-out result is from a single run instead of three, decided on 2026-12-22 because of cost, before held-out was run. "
    "No runs are added after seeing the result."
)
_GATE_DISCLOSURE_2 = (
    "Disclosure, to be included in any published result: three full runs, fixed before any question was written; none is repeated or added after "
    "seeing a result. The questions were written by the same people as the tool. The pass rule covers only income the tool covers; questions on other "
    "income stand in their own table. PolicyEngine doesn't round to the EIC Table, so the lead over it on exact amounts is mostly EIC Table rounding. "
    "Our tool names missing facts, conditions and ranges itself; the other arms have to find them, so read the table by question type as well."
)


def gate(runs: list[dict[str, dict[str, Any]]], metadata: dict[str, Any]) -> dict[str, Any]:
    """The week 6 gate (rule in eval/FROZEN.md) over the scores of repeated runs, one {arm: score_run(...)} per repeat.

    "passed" is None, no verdict, unless these are all the complete runs the rule asks for of a held-out set. A paired bootstrap draws scenarios, each
    with all its repeats; a repeat counts only when both arms were run.
    """
    if metadata.get("partial"):  # chosen arms or scenarios are no comparison (user decision 2026-12-22)
        return {"repeats": len(runs), "comparisons": [], "passed": None}
    repeats, model = _GATE_RUNS.get(metadata.get("split"), (None, None))
    comparisons, complete = [], len(runs) == repeats and metadata.get("limit", "not recorded") is None and model in (None, metadata.get("model"))
    ids = {frozenset(r["id"] for r in s["results"]) for run in runs for s in run.values()}
    complete = complete and len(ids) == 1 and all(set(_OTHER_ARMS) <= set(run) for run in runs)
    for other in _OTHER_ARMS:
        if not all({other, "catala_mcp"} <= set(run) for run in runs):
            continue
        for score in ("passed", "passed_within_10"):
            pairs: dict[str, list[tuple[bool, bool]]] = defaultdict(list)
            for run in runs:
                theirs = {r["id"]: r[score] for r in run[other]["results"]}
                for r in run["catala_mcp"]["results"]:
                    if r["category"] == "refusal":
                        continue
                    if r[score] is None or theirs.get(r["id"]) is None:
                        complete = False
                        continue
                    pairs[r["id"]].append((r[score], theirs[r["id"]]))
            if not pairs:
                continue
            units = [(sum(a - b for a, b in pairs[i]), len(pairs[i])) for i in sorted(pairs)]
            rng = random.Random(GATE_SEED)
            leads = []
            for _ in range(GATE_RESAMPLES):
                drawn = rng.choices(units, k=len(units))
                leads.append(sum(d for d, _ in drawn) / sum(n for _, n in drawn))
            leads.sort()
            cut = GATE_RESAMPLES // 40  # 2.5% on each side
            diff, n = sum(d for d, _ in units), sum(n for _, n in units)
            comparisons.append({
                "other": other, "score": score, "scenarios": len(units), "rows": n,
                "catala_mcp": sum(a for p in pairs.values() for a, _ in p) / n, "other_arm": sum(b for p in pairs.values() for _, b in p) / n,
                "lead": diff / n, "low": leads[cut], "high": leads[-cut - 1],
                "passed": diff >= 0 if (other, score) == _NOT_LOWER else 10 * diff >= n and leads[cut] > 0,
            })
    return {"repeats": len(runs), "comparisons": comparisons,
            "passed": all(c["passed"] for c in comparisons) if complete and comparisons else None}


def format_gate(runs: list[dict[str, dict[str, Any]]], metadata: dict[str, Any]) -> str:
    """The gate as Markdown; empty when there is nothing to compare."""
    g = gate(runs, metadata)
    if not g["comparisons"]:
        return ""
    label = "" if g["passed"] is not None else f" ({metadata.get('split')}, for information only)"
    lines = [f"## Gate rule{label}", ""]
    for c in g["comparisons"]:
        if (c["other"], c["score"]) == _NOT_LOWER:
            lines += [f"**Within $10 against `policyengine_mcp`: lead {c['lead'] * 100:+.1f} points, 95% interval {c['low'] * 100:+.1f} to "
                      f"{c['high'] * 100:+.1f}** ({c['catala_mcp']:.1%} against {c['other_arm']:.1%}; no minimum lead, must not be lower).", ""]
    if g["repeats"] == 1:
        lines += ["**This is a single run.** The interval covers the choice of scenarios, not how answers vary from run to run.", ""]
    lines += [
        f"In-scope scenarios, {g['repeats']} run(s) of each. `catala_mcp` must lead by at least 10 points with the 95% interval above "
        f"zero, except within $10 against `policyengine_mcp`, where its score must not be lower (paired bootstrap over scenarios, "
        f"repeats kept together, {GATE_RESAMPLES:,} resamples, seed {GATE_SEED}).", "",
        "| Against | Score | Rule | catala_mcp | Other arm | Lead (points) | 95% interval | Scenarios | Rows | Meets the rule |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for c in g["comparisons"]:
        lines.append(
            f"| `{c['other']}` | {'exact' if c['score'] == 'passed' else 'within $10'} "
            f"| {'not lower' if (c['other'], c['score']) == _NOT_LOWER else '10 points, interval above zero'} "
            f"| {c['catala_mcp']:.1%} | {c['other_arm']:.1%} "
            f"| {c['lead'] * 100:+.1f} | {c['low'] * 100:+.1f} to {c['high'] * 100:+.1f} | {c['scenarios']} | {c['rows']} "
            f"| {'yes' if c['passed'] else 'no'} |")
    if g["passed"] is not None:
        lines += ["", f"Gate: {'PASSED' if g['passed'] else 'NOT PASSED'}"]
    if metadata.get("split") != "heldout_2":
        return "\n".join([*lines, "", _GATE_DISCLOSURE])
    better = any((c["other"], c["score"]) == _NOT_LOWER and c["low"] > 0 for c in g["comparisons"])
    lines += ["", f'"Better than PolicyEngine" may be claimed: {"yes" if better and g["passed"] else "no"} (only if the gate is passed and the '
              "within-$10 interval against it is above zero; the exact lead is mostly EIC Table rounding).", "", *_format_all_runs(runs)]
    return "\n".join([*lines, "", _GATE_DISCLOSURE_2])


def _format_all_runs(runs: list[dict[str, dict[str, Any]]]) -> list[str]:
    """Tables over all runs together: exact and within $10 by question type, and what each arm did on unsupported income."""
    arms = list(runs[0])
    rows = {a: [r for run in runs for r in run[a]["results"] if r["passed"] is not None] for a in arms}
    kinds = list(dict.fromkeys(r.get("type", r["category"]) for r in rows[arms[0]] if r["category"] != "refusal"))
    lines = ["## By question type, all runs (exact, then within $10)", "", "| Type | " + " | ".join(f"`{a}`" for a in arms) + " |",
             "|---|" + "---:|" * len(arms)]
    for kind in kinds:
        own = {a: [r for r in rows[a] if r["category"] != "refusal" and r.get("type", r["category"]) == kind] for a in arms}
        lines.append(f"| `{kind}` | " + " | ".join(
            f"{sum(r['passed'] for r in own[a])}/{len(own[a])}, {sum(r['passed_within_10'] for r in own[a])}/{len(own[a])}" for a in arms) + " |")
    lines += ["", "## Unsupported income (not in the pass rule)", "", "| Arm | Answers | Right amount | Refused, right reason | Failed |", "|---|---:|---:|---:|---:|"]
    for a in arms:
        own = [r for r in rows[a] if r["category"] == "refusal"]
        amounts = sum(1 for r in own if r["passed"] and r.get("gave_amount"))
        lines.append(f"| `{a}` | {len(own)} | {amounts} | {sum(1 for r in own if r['passed']) - amounts} | {sum(1 for r in own if not r['passed'])} |")
    return lines


def load_repeats(paths: list[Path]) -> tuple[list[dict[str, dict[str, Any]]], dict[str, Any]]:
    """The scores in the summary files of separate runs of one model on one scenario set."""
    files = [json.loads(Path(p).read_text(encoding="utf-8")) for p in paths]
    metas = [f["metadata"] for f in files]
    if len({m["checkpoint"] for m in metas}) != len(metas):
        raise ValueError("the same run was given twice")
    if any(m.get(k) != metas[0].get(k) for m in metas for k in ("model", "split", "limit")):
        raise ValueError("the runs differ in model, split or limit")
    return [f["scores"] for f in files], metas[0]


def format_markdown_report(metadata: dict[str, Any], arm_scores: dict[str, dict[str, Any]]) -> str:
    """Format a comparison Markdown table across evaluated arms."""
    arms = list(arm_scores)
    lines = [
        "# Week 6 Evaluation Report",
        "",
    ]
    if metadata.get("partial"):
        lines += [f"**{metadata['partial']}**", ""]
    for k, v in metadata.items():
        lines.append(f"- **{k}:** {v}")
    for title, key in (("In-scope (clean, boundary, tie-breaker, incomplete)", "in_scope"), ("Refusal", "refusal")):
        lines.extend(["", f"## {title}", "", "| Arm | Passed | Total | Accuracy | Within $10 | Accuracy within $10 |", "|---|---:|---:|---:|---:|---:|"])
        for arm in arms:
            b = arm_scores[arm][key]
            lines.append(f"| `{arm}` | {b['passed']} | {b['total']} | {b['accuracy'] * 100:.1f}% "
                         f"| {b['passed_within_10']} | {b['accuracy_within_10'] * 100:.1f}% |")
    lines.extend([
        "", "Passed is the exact score, the main one. Within $10 also counts a row whose only errors are credits or branch "
        "credits within $10 of the official amount (the size of EIC Table rounding); $0 is never within $10 of another amount.",
        "", "## Wrong amounts (all categories)", "",
        "| Arm | Wrong amounts | Failed only by amounts within $10 |", "|---|---:|---:|",
    ])
    for arm in arms:
        lines.append(f"| `{arm}` | {arm_scores[arm]['wrong_amounts']} | {arm_scores[arm]['wrong_amounts_within_10']} |")
    lines.extend([
        "", "## Failure reasons (first reason per failed row; crash and format are not wrong answers)", "",
        "| Arm | " + " | ".join(REASONS) + " |", "|---|" + "|".join("---:" for _ in REASONS) + "|",
    ])
    for arm in arms:
        counts = arm_scores[arm].get("reasons", {})
        lines.append(f"| `{arm}` | " + " | ".join(str(counts.get(r, 0)) for r in REASONS) + " |")

    cats = sorted({c for s in arm_scores.values() for c in s["by_category"]})
    if cats:
        lines.extend(["", "## By Category (exact, then within $10)", ""])
        lines.append("| Category | " + " | ".join(f"`{a}`" for a in arms) + " |")
        lines.append("|---|" + "|".join("---:" for _ in arms) + "|")
        for cat in cats:
            cells = []
            for a in arms:
                b = arm_scores[a]["by_category"].get(cat)
                cells.append(f"{b['passed']}/{b['total']} ({b['accuracy'] * 100:.1f}%), {b['passed_within_10']}/{b['total']}" if b else "—")
            lines.append(f"| `{cat}` | " + " | ".join(cells) + " |")

    for arm in arms:
        if arm_scores[arm].get("not_run"):
            lines.extend(["", f"## Not run: `{arm}` (HTTP 429 after every retry; left out of all scores)", ""])
            lines.extend(f"- `{sid}`" for sid in arm_scores[arm]["not_run"])
    unscorable = next(iter(arm_scores.values()))["unscorable"] if arm_scores else []
    if unscorable:
        lines.extend(["", "## Unscorable (left out of all scores)", ""])
        lines.extend(f"- `{u['id']}`: {u['reason']}" for u in unscorable)

    if metadata.get("mode") != "dry-run" and (section := format_gate([arm_scores], metadata)):
        lines.extend(["", section])

    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(format_gate(*load_repeats([Path(p) for p in sys.argv[1:]])))
