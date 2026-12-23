"""Report how each arm used its tool, from stored result rows. Separate from the frozen scorer; changes no score.

    python3 -m eval.analyze_tool_use eval/results/<run>.jsonl [...]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from eval.scorer import _canonical, _resolve_people

ROOT = Path(__file__).resolve().parents[1]
_OUT_OF_SCOPE = (  # refusal wording of rows stored before calculate returned a status
    "is not supported; Release 1", "is not covered in Release 1", "is outside the years", "unsupported program(s)",
    "differs from the AGI", "tie-breakers among more than two",
)


def call_outcome(call: dict[str, Any]) -> str | None:
    """'result', 'rejected' (bad input) or 'refused' (out of scope); None for a tool that calculates nothing."""
    if call["tool"] != "calculate":
        return None
    r = call["result"]
    if not isinstance(r, dict) or r.get("error"):
        return "rejected"
    if "status" in r:
        return {"calculated": "result", "refused": "refused"}.get(r["status"], "rejected")
    if r.get("programs") or r.get("results"):
        return "result"
    reasons = [str(x.get("reason")) for x in r.get("refusals", [])]
    return "refused" if any(m in reason for m in _OUT_OF_SCOPE for reason in reasons) else "rejected"


def _numbers(values: Any) -> list[float]:
    return [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]


def _credits(node: Any) -> list[float]:
    """Every "credit" anywhere in a calculate result."""
    if isinstance(node, dict):
        return _numbers([node.get("credit")]) + [c for v in node.values() for c in _credits(v)]
    return [c for v in node for c in _credits(v)] if isinstance(node, list) else []


def _tool_amounts(calls: list[dict[str, Any]]) -> set[float]:
    amounts: set[float] = set()
    for call in calls:
        if call_outcome(call) == "result":
            eitc = (call["result"].get("results") or {}).get("eitc")
            amounts |= set(_credits(call["result"])) | set(_numbers(eitc if isinstance(eitc, list) else [eitc]))
    return amounts


def _stated(response: dict[str, Any], scenario: dict[str, Any]) -> list[tuple[float, bool | None]]:
    """(amount, matches the official amount; None when the sources give none) for each final credit and branch credit."""
    if "household" in scenario:
        response = _canonical(response, _resolve_people(
            response, scenario["household"], scenario["tax_year"], prompt=scenario.get("prompt")), scenario["household"])
    expected = scenario["expected"]
    credits = {u: {w["credit"]} for u, w in expected.get("eitc", {}).items() if "credit" in w}
    branches: dict[str, set[float]] = {}
    for m in expected.get("missing_facts", []):
        if "branch_credits" in m:
            branches.setdefault(m["unit"], set()).update(m["branch_credits"])

    def grade(unit: str, value: float, official: dict[str, set[float]]) -> tuple[float, bool | None]:
        return value, value in official[unit] if unit in official else None

    eitc = response.get("eitc") if isinstance(response.get("eitc"), dict) else {}
    units = eitc["units"] if isinstance(eitc.get("units"), dict) else eitc
    out = [grade(u, c, credits) for u, v in units.items() if isinstance(v, dict) for c in _numbers([v.get("credit")])]
    for m in response.get("missing_facts") or []:
        if isinstance(m, dict) and isinstance(m.get("branch_credits"), dict):
            out += [grade(u, c, branches) for u, v in m["branch_credits"].items() if isinstance(v, list) for c in _numbers(v)]
    return out


def analyze(rows: Any, scenarios: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    latest = {(r["arm"], r["scenario_id"]): r for r in rows}
    out: dict[str, dict[str, Any]] = {}
    for (arm, sid), row in latest.items():
        a = out.setdefault(arm, {
            "rows": 0, "not_run": 0, "no_answer": 0, "calls": 0, "rejected": 0, "refused": 0, "amounts": 0,
            **{k: [] for k in ("never_result", "never_result_refused", "differ_correct", "differ_incorrect",
                               "no_tool_correct", "no_tool_incorrect", "ungraded")},
        })
        if row.get("error_kind") == "not run":
            a["not_run"] += 1
            continue
        a["rows"] += 1
        calls = row.get("tool_calls") or []
        outcomes = [o for o in map(call_outcome, calls) if o]
        a["calls"] += len(outcomes)
        a["rejected"] += outcomes.count("rejected")
        a["refused"] += outcomes.count("refused")
        if row["error"] is not None:
            a["no_answer"] += 1
            continue
        got_result = "result" in outcomes
        if not got_result:
            a["never_result"].append(sid)
            if "refused" in outcomes:
                a["never_result_refused"].append(sid)
        tool = _tool_amounts(calls)
        for value, correct in _stated(row["response"], scenarios[sid]):
            a["amounts"] += 1
            if any(abs(value - t) <= 0.5 for t in tool):  # whole-dollar rounding is not a change
                continue
            label = f"{sid}: {value:g}" + (f" (tool: {', '.join(f'{t:g}' for t in sorted(tool)) or 'no amount'})" if got_result else "")
            kind = "differ" if got_result else "no_tool"
            a["ungraded" if correct is None else f"{kind}_{'correct' if correct else 'incorrect'}"].append(label)
    return out


_LINES = (
    ("scenarios run", "rows"), ("not run (left out)", "not_run"), ("run, but no final answer (crash or format)", "no_answer"),
    ("calculate calls", "calls"), ("calls rejected for bad input", "rejected"), ("calls refused as out of scope", "refused"),
    ("answered scenarios where the tool never returned a result", "never_result"),
    ("of these, refused as out of scope", "never_result_refused"), ("final amounts stated", "amounts"),
    ("differ from the tool, correct", "differ_correct"), ("differ from the tool, incorrect", "differ_incorrect"),
    ("stated with no tool result, correct", "no_tool_correct"), ("stated with no tool result, incorrect", "no_tool_incorrect"),
    ("not from the tool, no official amount to check", "ungraded"),
)


def format_report(path: Path) -> str:
    scenarios = {s["id"]: s for s in json.loads(
        (ROOT / "eval/scenarios/dev/scenarios.json").read_text(encoding="utf-8"))["scenarios"]}
    arms = analyze([json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()], scenarios)
    arms.pop("alone", None)
    lines = [f"## {path.name}", "", "| Tool use | " + " | ".join(arms) + " |", "|---|" + "---:|" * len(arms)]
    for title, key in _LINES:
        cells = [a[key] if isinstance(a[key], int) else len(a[key]) for a in arms.values()]
        lines.append(f"| {title} | " + " | ".join(map(str, cells)) + " |")
    for arm, a in arms.items():
        lines += ["", f"{arm}:"] + [f"- {title}: {'; '.join(a[key])}" for title, key in _LINES if isinstance(a[key], list) and a[key]]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    for name in sys.argv[1:]:
        print(format_report(Path(name)))
