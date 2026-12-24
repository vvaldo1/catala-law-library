"""Can a perfect answer pass every held-out scenario? Prints counts, scenario ids and field names, never their contents.

    python3 -m eval.heldout_self_check --split heldout --confirm-heldout

No model is called: the answers are built from the expected values.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
import tempfile
from pathlib import Path
from typing import Any
from unittest import mock

from eval import run_eval
from eval.scorer import gate, load_repeats, score_scenario

# The only words about a failure that may be printed.
FIELDS = ("eitc", "taxpayers", "qualifying_child_claims", "missing_facts", "determined", "refusals", "credit", "eligible",
          "qualifying_children", "filing_status", "winner", "winner_for_eitc", "changes_answer", "branch_credits", "branch_winners")
USELESS = {"people": {}, "determined": None}


def _rename(value: Any, ids: dict[str, str]) -> Any:
    if isinstance(value, dict):
        return {ids.get(k, k): _rename(v, ids) for k, v in value.items()}
    if isinstance(value, list):
        return [_rename(v, ids) for v in value]
    return ids.get(value, value) if isinstance(value, str) else value


def perfect_answers(sc: dict[str, Any], own_ids: bool) -> list[dict[str, Any]]:
    """The answers a flawless model could give, in the scenario's ids or in ids of its own; a refusal scenario allows two."""
    household, expected = sc["household"], sc["expected"]
    ids = {p["id"]: f"m{n}" if own_ids else p["id"] for n, p in enumerate(household["people"], 1)}
    people = {}
    for p in household["people"]:
        born, income = p.get("birth_date"), p.get("income") or {}
        people[ids[p["id"]]] = {"age": sc["tax_year"] - int(born[:4]) if born else p.get("age_at_end_of_year"),
                                "wages": income.get("wages", 0), "self_employment": income.get("self_employment", 0)}
    answer = {
        "people": people,
        "relationships": [_rename({k: r[k] for k in ("person", "is", "of")}, ids) for r in household.get("relationships", [])],
        "determined": expected.get("determined", True),
        "eitc": _rename(expected.get("eitc", {}), ids),
        "definitions": _rename(expected.get("definitions", {}), ids),
        "missing_facts": [],
    }
    for want in expected.get("missing_facts", []):
        path = want["fact_contains"].split(".")
        about = next((seg for seg in path if seg in ids), want.get("unit") or want.get("child"))
        fact = {"fact": ".".join(ids.get(seg, seg) for seg in path), "person": ids.get(about, about), "changes_answer": want.get("changes_answer")}
        if "branch_credits" in want:
            fact["branch_credits"] = {ids.get(want["unit"], want["unit"]): want["branch_credits"]}
        if "credit_range" in want:
            unit, ends = ids.get(want["unit"], want["unit"]), want["credit_range"]
            answer["credit_ranges"] = [{"fact": fact["fact"], "person": fact["person"], "lowest": {unit: ends[0]}, "highest": {unit: ends[1]}}]
        if "branch_winners" in want:
            fact["branch_winners"] = {ids.get(want["child"], want["child"]): _rename(want["branch_winners"], ids)}
        answer["missing_facts"].append(fact)
    for want in expected.get("conditional", []):
        answer["missing_facts"].append({
            "fact": ".".join(ids.get(seg, seg) for seg in want["fact_contains"].split(".")), "changes_answer": True,
            "branch_credits": {ids[want["unit"]]: [expected["eitc"][want["unit"]]["credit"], want["if_not_credit"]]}})
    if sc["category"] != "refusal":
        return [answer]
    refusal = {"people": people, "determined": False, "refusals": [{"reason": expected["refusal_contains"]}]} if "refusal_contains" in expected else USELESS
    return [refusal, answer] if expected.get("eitc") else [refusal]


def _field(failure: str) -> str:
    """The name of the failing field, taken from FIELDS so that no value or person can slip through."""
    if "refus" in failure:
        return "refusals"
    named = [w for w in re.findall(r"\w+", failure.split(": ")[0]) if w in FIELDS]
    return named[-1] if named else "other"


def failing(scenarios: list[dict[str, Any]]) -> dict[str, str]:
    """{scenario id: failing field} for every scenario a perfect answer does not pass, or a useless one does."""
    out: dict[str, str] = {}
    for n, sc in enumerate(scenarios, 1):
        name = str(sc.get("id", f"number {n}"))
        try:
            scored = [score_scenario(sc, a) for own_ids in (False, True) for a in perfect_answers(sc, own_ids)]
            fields = sorted({_field(f) for s in scored for f in s["failures"]})
            if fields or not all(s["passed"] for s in scored):
                out[name] = ", ".join(fields) or "other"
            elif score_scenario(sc, USELESS)["passed"]:
                out[name] = "no graded field"
        except Exception as exc:  # noqa: BLE001 - its message could quote the scenario
            out[name] = f"cannot be scored ({type(exc).__name__})"
    return out


def feeds_the_gate(split: str) -> bool:
    """One run of the real runner, catala_mcp perfect and the others useless, must give a passed gate."""
    def call(arm: str, sc: dict[str, Any], **_: Any) -> tuple[dict[str, Any], str]:
        return (perfect_answers(sc, True)[0] if arm == "catala_mcp" else USELESS), ""

    with tempfile.TemporaryDirectory() as tmp, mock.patch.object(run_eval, "call_gemini_api_sync", call), \
            contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        with mock.patch("sys.argv", ["run_eval", "--backend", "gemini-api", "--model", "self-check", "--split", split,
                                     "--confirm-heldout", "--out-dir", tmp]):
            run_eval.main()
        runs, metadata = load_repeats(sorted(Path(tmp).glob("*.json")))
        result = gate(runs, {**metadata, "split": "heldout"})
    return result["passed"] is True and result["repeats"] == 1 and len(result["comparisons"]) == 4


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--split", choices=run_eval.SPLITS, required=True)
    parser.add_argument("--confirm-heldout", action="store_true", help="Required with --split heldout")
    args = parser.parse_args(argv)
    if args.split != "dev" and not args.confirm_heldout:
        parser.error(f"--split {args.split} also requires --confirm-heldout")

    files, scenarios, broken = sorted((run_eval.SCENARIOS_DIR / args.split).glob("*.json")), [], 0
    for f in files:
        try:
            scenarios += [dict(s) for s in json.loads(f.read_text(encoding="utf-8"))["scenarios"] if "unscorable" not in s.get("expected", {})]
        except Exception as exc:  # noqa: BLE001 - its message could quote the file
            broken += 1
            print(f"{f.name}: does not load ({type(exc).__name__})")
    print(f"files that load: {len(files) - broken} of {len(files)}")
    fails = failing(scenarios)
    print(f"perfect answers that pass: {len(scenarios) - len(fails)} of {len(scenarios)}")
    for name, field in fails.items():
        print(f"{name}: {field}")
    try:
        gate_ok = not broken and feeds_the_gate(args.split)
    except Exception as exc:  # noqa: BLE001 - its message could quote a scenario
        gate_ok = False
        print(f"gate check stopped ({type(exc).__name__})")
    print(f"one run feeds the gate: {'yes' if gate_ok else 'no'}")
    return 0 if scenarios and not fails and gate_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
