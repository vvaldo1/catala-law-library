"""Find every error in a household description at once, each with its path and a corrected example.

Checks the shape against mcp_server.schema plus the cross-references laws.household.read() makes. An example
is the caller's own entry: valid values are kept, and what is missing or wrong becomes a "<placeholder>",
never a guessed fact.
"""

from __future__ import annotations

import datetime
import json

from laws.household import DISABILITY_PENSION, PARTIES

from . import schema as s

NO_RESULT = "Nothing was calculated. No credit was calculated, and none should be stated from memory."
FIX_INPUT = " Correct every input listed above and call calculate again."

ARGUMENTS = ("programs", "period", "year", "tax_year", "state", "unknown_facts", "variables")

_PLACEHOLDERS = {"string": "<text>", "integer": "<whole number>", "number": "<amount>", "boolean": "<true or false>"}
_EXPECTED = {"integer": "a whole number", "number": "an amount", "boolean": "true or false", "string": "text"}
_SECTIONS = {  # field name -> where it belongs, for fields put in the wrong place
    **{k: ("income", "in the person's income object") for k in s.INCOME["properties"]},
    **{k: ("marital", "in the person's marital object") for k in s.MARITAL["properties"]},
    **{k: ("tax_return", "in the person's tax_return object") for k in s.TAX_RETURN["properties"]},
    **{k: (None, "on the person object") for k in s.PERSON["properties"]},
}


def _inner(node):
    return node["anyOf"][0] if "anyOf" in node else node


def _is_type(kind, value):
    if isinstance(value, bool):
        return kind == "boolean"
    return isinstance(value, {"integer": int, "number": (int, float), "string": str, "boolean": bool}[kind])


def _is_date(value):
    try:
        return bool(datetime.date.fromisoformat(value))
    except ValueError:
        return False


def _misnamed_income(key):
    """(reason, corrected part of the person) for a supported type of income under another name, or None."""
    low = key.lower()
    if key == "total_pension":
        return "it belongs on the person object, beside income", {"total_pension": "<amount>"}
    if ("gambl" in low or "lotter" in low) and "loss" in low:
        return ("gambling losses never reduce AGI (26 U.S.C. § 62(a), § 165(d)): leave them out and give the winnings in full as "
                "gambling_winnings"), {"income": {"gambling_winnings": "<amount>"}}
    if "gambl" in low or "lotter" in low:
        return "gambling and lottery winnings are entered as gambling_winnings", {"income": {"gambling_winnings": "<amount>"}}
    if any(k in low for k in ("pension", "annuit", "disability_retire")) and not any(k in low for k in ("social", "railroad", "ira")):
        return ("the taxable part of a pension or annuity is entered as taxable_pension, or as " + DISABILITY_PENSION + " if it is "
                "disability retirement pay before that age; if only the total is known, give total_pension on the person instead"
                ), {"income": {"taxable_pension": "<amount>"}}
    return None


def missing_argument(name, beside, example):
    """The error for a required top-level argument that was left out or null."""
    return {"path": name, "reason": f"{name}: required argument is missing; give it at the top level of the call, beside {beside}",
            "example": {name: example}}


class _Checker:
    def __init__(self, household):
        self.errors = []
        people = household.get("people") if isinstance(household, dict) else None
        self.ids = []
        for p in people if isinstance(people, list) else []:
            pid = p.get("id") if isinstance(p, dict) else None
            if self.usable(pid) and pid not in self.ids:
                self.ids.append(pid)

    @staticmethod
    def usable(pid):
        return isinstance(pid, str) and bool(pid) and pid not in PARTIES and "." not in pid

    def add(self, path, reason, example):
        self.errors.append({"path": path, "reason": f"{path}: {reason}", "example": example})

    # --- checking -----------------------------------------------------------------------------------

    def walk(self, node, value, path):
        """Yield (path, reason) for every way value breaks the schema node."""
        if value is None and "anyOf" in node:
            return
        node = _inner(node)
        kind = node["type"]
        if kind == "object":
            yield from self._walk_object(node, value, path)
        elif kind == "array":
            yield from self._walk_array(node, value, path)
        elif not _is_type(kind, value):
            hint = "; leave the field out, null is not accepted here" if value is None else ""
            yield path, f"expected {_EXPECTED[kind]}, got {json.dumps(value)}{hint}"
        elif isinstance(node, s.PersonId) and value not in self.ids:
            yield path, f"unknown person {value!r}; the ids in people are: {', '.join(self.ids)}"
        elif isinstance(node, s.Party) and value not in (*self.ids, *PARTIES):
            yield path, f"unknown person or party {value!r}; use one of: {', '.join((*self.ids, *PARTIES))}"
        elif isinstance(node, s.Date) and not _is_date(value):
            yield path, f"expected a date YYYY-MM-DD, got {value!r}"
        elif "enum" in node and value not in node["enum"]:
            yield path, f"{value!r} is not allowed; use one of: {', '.join(node['enum'])}"
        elif kind in ("integer", "number") and not node.get("minimum", value) <= value <= node.get("maximum", value):
            low, high = node.get("minimum"), node.get("maximum")
            yield path, f"expected {low} to {high}, got {value}" if high is not None else f"expected {low} or more, got {value}"

    def _walk_object(self, node, value, path):
        if not isinstance(value, dict):
            yield path, f"expected an object, got {json.dumps(value)}"
            return
        properties, extra = node.get("properties", {}), node["additionalProperties"]
        required = [k for k in node.get("required", []) if "anyOf" not in properties[k]]
        missing = [k for k in required if value.get(k) is None]
        if missing:
            shape = f"; expected {node['description']}" if "description" in node else ""
            yield path, f"{json.dumps(value)} is missing {', '.join(missing)}{shape}"
        for key, item in value.items():
            if key in missing:
                continue
            if key in properties:
                yield from self.walk(properties[key], item, f"{path}.{key}")
            elif isinstance(extra, dict):
                yield from self.walk(extra, item, f"{path}.{key}")
            elif not extra:
                yield f"{path}.{key}", self._unknown_field(key)

    def _walk_array(self, node, value, path):
        low, high = node.get("minItems", 0), node.get("maxItems")
        if not isinstance(value, list):
            hint = "; leave the field out if there are none" if value is None and not low else ""
            yield path, f"expected a list, got {json.dumps(value)}{hint}"
        elif high is not None:
            if len(value) != high or len({json.dumps(v) for v in value}) != high:
                hint = "use one entry per pair" if len(self.ids) > 1 else "leave living_together out when nobody else is listed"
                yield path, f"expected exactly {high} different ids, got {json.dumps(value)}; {hint}"
            else:
                yield from self._walk_items(node, value, path)
        elif len(value) < low:
            yield path, "expected a non-empty list"
        else:
            yield from self._walk_items(node, value, path)

    def _walk_items(self, node, value, path):
        for i, item in enumerate(value):
            yield from self.walk(node["items"], item, f"{path}[{i}]")

    @staticmethod
    def _unknown_field(key):
        if key == "filing_status":
            return "unknown field 'filing_status'; filing status is a result: request program 'definitions' to get it"
        where = f"; it belongs {_SECTIONS[key][1]}" if key in _SECTIONS else "; leave it out"
        return f"unknown field {key!r}{where}"

    # --- examples -----------------------------------------------------------------------------------

    def _id_placeholder(self, used):
        others = [i for i in self.ids if i not in used]
        return others[0] if len(others) == 1 else f"<one of: {', '.join(others)}>" if others else "<person id>"

    def placeholder(self, node, used=()):
        node = _inner(node)
        if isinstance(node, s.PersonId):
            return self._id_placeholder(used)
        if isinstance(node, s.Date):
            return "<YYYY-MM-DD>"
        if "enum" in node:
            return f"<one of: {', '.join(node['enum'])}>"
        if node["type"] == "array":
            if node.get("minItems"):
                return self._pad([], node, used)
            return "<list of ids; [] if none>" if isinstance(node["items"], s.PersonId) else []
        if node["type"] == "object":
            keys = node.get("required") or list(node.get("properties", {}))[:1]
            return {k: self.placeholder(node["properties"][k], used) for k in keys} or {"<person id>": "<amount>"}
        return _PLACEHOLDERS[node["type"]]

    def _pad(self, items, node, used):
        out = list(items)
        while len(out) < node.get("minItems", 0):
            out.append(self.placeholder(node["items"], (*used, *(v for v in out if isinstance(v, str)))))
        return out

    def fix(self, node, value, used=()):
        """value with every valid part kept and every wrong or missing part replaced by a placeholder."""
        if not list(self.walk(node, value, "")):
            return value
        node = _inner(node)
        if node["type"] == "object" and isinstance(value, dict):
            properties, extra = node.get("properties", {}), node["additionalProperties"]
            out = {k: self.fix(properties[k], v, used) for k, v in value.items() if k in properties}
            if extra:
                out.update({k: v for k, v in value.items() if k not in properties})
            for k in node.get("required", []):
                if out.get(k) is None and "anyOf" not in properties[k]:
                    out[k] = self.placeholder(properties[k], used)
            return out
        if node["type"] == "array" and isinstance(value, list):
            if isinstance(node["items"], s.PersonId):
                kept = list(dict.fromkeys(v for v in value if isinstance(v, str) and v in self.ids))
                if "maxItems" in node:
                    return self._pad(kept[:node["maxItems"]], node, used)
                return self._pad([v if v in kept else self._id_placeholder((*used, *kept)) for v in value], node, used)
            return [self.fix(node["items"], v, used) for v in value]
        return self.placeholder(node, used)

    def _used(self, node, entry):
        """The caller's ids already in the id fields of an entry."""
        used = []
        for key, value in entry.items() if isinstance(entry, dict) else ():
            field = _inner(node["properties"].get(key, {"type": None}))
            if isinstance(field, s.PersonId) or isinstance(field.get("items"), s.PersonId):
                used += value if isinstance(value, list) else [value]
        return tuple(i for i in self.ids if i in used)

    def _placed(self, pid, key, value):
        """A field put in the wrong place, shown where it belongs."""
        section = _SECTIONS[key][0]
        if section is None:
            return {"id": pid, key: self.fix(s.PERSON["properties"][key], value)}
        node = _inner(s.PERSON["properties"][section])["properties"][key]
        return {"id": pid, section: {key: self.fix(node, value)}}

    # --- household ----------------------------------------------------------------------------------

    def household(self, data):
        properties = s.HOUSEHOLD_SCHEMA["properties"]
        template = {
            "people": [{"id": i, "age_at_end_of_year": "<whole number>"} for i in self.ids or ["<id>"]],
            "relationships": [self.placeholder(s.RELATIONSHIP)],
            "living_together": [{"people": self.placeholder(s.LIVING_TOGETHER["properties"]["people"]), "months": "<whole number>"}],
        }
        if data is None:
            self.errors.append(missing_argument("household", "programs and period", template))
            return
        if not isinstance(data, dict):
            self.add("household", f"expected an object, got {json.dumps(data)}", template)
            return
        if data.get("people") is None:
            self.add("household.people", "expected a non-empty list", template)
        for key, value in data.items():
            path = f"household.{key}"
            if key in ARGUMENTS:
                self.add(path, f"{key!r} is a separate argument, beside household, not a field in it", {key: value})
            elif key not in properties:
                misplaced = key in _SECTIONS and key != "id"
                self.add(path, self._unknown_field(key),
                         self._placed(self._id_placeholder(()), key, value) if misplaced
                         else {k: "<unchanged>" for k in data if k in properties})
            elif key == "people" and value is None:
                continue
            elif not isinstance(value, list) or (key == "people" and not value):
                (_, reason), = self.walk(properties[key], value, path)
                self.add(path, reason, {key: template.get(key) or [self.placeholder(properties[key]["items"])]})
            else:
                for i, entry in enumerate(value):
                    if key == "people":
                        self._person(s.PERSON, entry, f"{path}[{i}]", value, i)
                    else:
                        self._entry(properties[key]["items"], entry, f"{path}[{i}]")

    def _entry(self, node, entry, path):
        example = None
        for where, reason in [*self.walk(node, entry, path), *self._cross(node, entry, path)]:
            example = example or self._entry_example(node, entry)
            self.add(where, reason, example)

    def _entry_example(self, node, entry):
        if node is s.LIVING_TOGETHER and len(self.ids) < 2:
            return {"living_together": []}
        out = self.fix(node, entry, self._used(node, entry))
        if node is s.LIVING_TOGETHER and list(self._cross(node, out, "")):
            out = {k: v for k, v in out.items() if k != "months_in_united_states"}
        if node is s.HOME and isinstance(out.get("upkeep_paid_by"), dict):
            known = (*self.ids, *PARTIES)
            out = {**out, "upkeep_paid_by": {k if k in known else f"<one of: {', '.join(known)}>": v
                                             for k, v in out["upkeep_paid_by"].items()}}
        return out

    def _cross(self, node, entry, path):
        if not isinstance(entry, dict):
            return
        if node is s.LIVING_TOGETHER:
            months, in_us = entry.get("months"), entry.get("months_in_united_states")
            if _is_type("integer", months) and _is_type("integer", in_us) and in_us > months:
                yield f"{path}.months_in_united_states", f"{in_us} is more than months ({months})"
        if node is s.HOME and isinstance(entry.get("upkeep_paid_by"), dict):
            for payer in entry["upkeep_paid_by"]:
                if payer not in (*self.ids, *PARTIES):
                    yield (f"{path}.upkeep_paid_by",
                           f"unknown person or party {payer!r}; use one of: {', '.join((*self.ids, *PARTIES))}")

    def _person(self, node, person, path, people, index):
        if not isinstance(person, dict):
            self.add(path, f"expected an object, got {json.dumps(person)}",
                     {"id": "<id>", "age_at_end_of_year": "<whole number>"})
            return
        raw_id = person.get("id")
        repeated = raw_id in [p.get("id") for p in people[:index] if isinstance(p, dict)]
        pid = raw_id if self.usable(raw_id) and not repeated else "<unique id>"
        if pid == "<unique id>":
            self.add(f"{path}.id", f"person id {raw_id!r} is missing, repeated, reserved or contains '.'", {"id": pid})
        if ("birth_date" in person) == ("age_at_end_of_year" in person):
            self.add(path, f"{pid}: give exactly one of birth_date or age_at_end_of_year",
                     {"id": pid, "age_at_end_of_year": self.fix(
                         node["properties"]["age_at_end_of_year"], person.get("age_at_end_of_year"))})
        holders = [q for q in people if isinstance(q, dict) and isinstance(q.get("tax_return"), dict)]
        if person in holders and pid in [q["tax_return"].get("joint_with") for q in holders if q is not person]:
            self.add(f"{path}.tax_return", "this person is the joint spouse on another tax_return; leave tax_return out",
                     {"id": pid})
        for key, value in person.items():
            if key == "id":
                continue
            if key not in node["properties"]:
                self.add(f"{path}.{key}", self._unknown_field(key),
                         self._placed(pid, key, value) if key in _SECTIONS else {"id": pid})
                continue
            for where, reason in self.walk(node["properties"][key], value, f"{path}.{key}"):
                field = where.rsplit(".", 1)[-1]
                if "unknown field" in reason and field in _SECTIONS and where == f"{path}.{key}.{field}":
                    example = self._placed(pid, field, value[field])
                else:
                    example = {"id": pid, key: self.fix(node["properties"][key], value, (pid,))}
                self.add(where, reason, example)
        income = person["income"] if isinstance(person.get("income"), dict) else {}
        for key in income:
            if key not in s.INCOME["properties"] and (found := _misnamed_income(key)):
                self.add(f"{path}.income.{key}", f"unknown type of income; {found[0]}", {"id": pid, **found[1]})
        taxable = sum(v for v in (income.get("taxable_pension"), income.get(DISABILITY_PENSION)) if _is_type("number", v))
        total = person.get("total_pension")
        if _is_type("number", total) and total < taxable:
            self.add(f"{path}.total_pension", f"{total} is less than the taxable part given in income ({taxable})",
                     {"id": pid, "total_pension": "<amount>"})


def household_errors(household):
    """(errors, usable person ids) of a household description; errors is empty when its shape is right."""
    checker = _Checker(household)
    checker.household(household)
    return checker.errors, checker.ids


def unknown_fact_example(fact, ids):
    """The entry with the person named: one candidate per id, for the caller to keep the right one."""
    field = fact.strip().split(".")[-1] if isinstance(fact, str) else ""
    ids = ids or ["<person_id>"]
    if field in ("months", "nights"):
        pair = ids if len(ids) == 2 else ["<person_id>", "<person_id>"]
        return [f"{pair[0]}.living_together.{pair[1]}.{field}"]
    section = _SECTIONS[field][0] if field in _SECTIONS else None
    name = ".".join(x for x in (section, field) if x) if field in _SECTIONS else "<field>"
    return [f"{i}.{name}" for i in ids]
