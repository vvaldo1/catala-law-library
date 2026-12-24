"""How would stored answers score under today's scorer? Information only: the official result stays as frozen in eval/FROZEN.md.

    python3 -m eval.heldout_sensitivity eval/results/heldout_run/<run>.jsonl --split heldout --confirm-heldout

Prints totals per arm, leads and intervals, never a question, an answer or a scenario id. Writes nothing; calls no model.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from eval import run_eval
from eval.scorer import gate, score_run


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run", type=Path, help="The .jsonl file of one run of all arms")
    parser.add_argument("--split", choices=run_eval.SPLITS, required=True)
    parser.add_argument("--confirm-heldout", action="store_true", help="Required with --split heldout")
    args = parser.parse_args(argv)
    if args.split != "dev" and not args.confirm_heldout:
        parser.error(f"--split {args.split} also requires --confirm-heldout")

    scenarios = run_eval._select_scenarios(None, args.split, skip_unscorable=True)
    rows = run_eval.load_checkpoint(args.run)
    found = [(arm, sc["id"]) for arm in run_eval.ARMS for sc in scenarios if (arm, sc["id"]) in rows]
    if len(found) != len(run_eval.ARMS) * len(scenarios):
        parser.error(f"the run holds {len(found)} of {len(run_eval.ARMS) * len(scenarios)} answers")
    scores = {arm: score_run(scenarios, {sc["id"]: rows[arm, sc["id"]]["response"] for sc in scenarios}) for arm in run_eval.ARMS}

    print("Sensitivity check, information only: stored answers under today's scorer. The official result is unchanged.")
    for title, key in (("In scope", "in_scope"), ("Refusals", "refusal")):
        print(f"\n| {title} | Exact | Within $10 | Total |\n|---|---:|---:|---:|")
        for arm, s in scores.items():
            print(f"| `{arm}` | {s[key]['passed']} | {s[key]['passed_within_10']} | {s[key]['total']} |")
    print("\n| Against | Score | catala_mcp | Other arm | Lead (points) | 95% interval |\n|---|---|---:|---:|---:|---:|")
    for c in gate([scores], {"split": args.split, "limit": None})["comparisons"]:
        print(f"| `{c['other']}` | {'exact' if c['score'] == 'passed' else 'within $10'} | {c['catala_mcp']:.1%} | {c['other_arm']:.1%} "
              f"| {c['lead'] * 100:+.1f} | {c['low'] * 100:+.1f} to {c['high'] * 100:+.1f} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
