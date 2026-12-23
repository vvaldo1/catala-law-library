"""Resolve the fact paths used in fixtures' "constructed" lists.

A path such as people[kid].support_received[0].amount or
living_together[you+kid].nights names one fact of a household; people are
selected by id, living_together entries by their two ids, other lists by index.
"""

import re

_STEP = re.compile(r"\.?([a-z_]+)(?:\[([^\]]+)\])?")


def household_fact(household, path):
    node = household
    for name, selector in _STEP.findall(path):
        if not isinstance(node, dict) or name not in node:
            raise KeyError(f"{path}: no {name!r}")
        node = node[name]
        if selector is None or selector == "":
            continue
        if selector.isdigit():
            node = node[int(selector)]
        elif name == "living_together":
            pair = set(selector.split("+"))
            node = next(t for t in node if set(t["people"]) == pair)
        else:
            node = next(p for p in node if p.get("id") == selector)
    return node
