# Frozen eval inputs

SHA-256 of everything that decides how an eval answer is produced and graded:
the scorer file, the full system prompt each arm receives, the docstring of
every tool both MCP servers expose, the input schema of both
calculate tools, and every held-out scenario file. `tests/tools/test_eval_frozen.py` fails when
any of them changes and this table was not updated.

Changing a frozen input means: record the reason in ACTIVITY_LOG.md, update this
table, and treat every scenario the change was made for as dev, never heldout.

## Changes to the scorer after the finished dev run 085732 (2026-12-22)

Every change is the user's decision, applies to all three arms alike, and was made from dev rows, before any held-out run.

- People are matched by facts that do not contradict the scenario: an extra true relationship or a wrong age no longer
  breaks a match that other facts settle. Before, right answers were graded as "missing from response".
- Every dollar field is compared in whole dollars, not only credits.
- Tie-breaker branch winners are compared as distinct outcomes.
- A second score, within $10, is reported beside the exact one.
- Dev scenarios qc_tb_2025_10 and qc_tb_2026_10 were corrected (the expected child contradicted the question).

085732 re-scored, in scope (80 per arm), before -> after: `alone` 12 -> 18 exact, 15 -> 21 within $10; `catala_mcp` 57 -> 65
and 57 -> 65; `policyengine_mcp` 16 -> 24 and 34 -> 45. Refusal (6 per arm): 0, 4, 3 -> 0, 4, 4, the same on both scores.
"Before" within $10 is the old matching with the new $10 rule.

## Second change to the scorer (2026-12-22, user decision)

Why: right answers still failed on wording, on the law code's own working, or on how a couple's wages were split. The same
rules for all three arms, made from dev rows, before any held-out run.

- A missing fact in plain words counts when it fits the expected schema field (its name and description) better than every
  other field and is about the right person. The scorer therefore reads the field descriptions in `mcp_server/schema.py`.
- Leaving out a missing fact that cannot change the answer is no failure when everything else is right.
- Graded: credit, eligibility, filing status, qualifying children, tie-breaker winner, missing facts and refusals. Not
  graded: internal fields such as `may_claim_without_qualifying_child`, `meets_no_child_age_test` or `earned_income`.
- On a joint return any split of wages that adds up to the couple's total matches, and the return belongs to the couple,
  whichever spouse it is listed under.
- The schema of `calculate` changed: descriptions of facts that can be unknown (from the statutes), and where a couple's
  combined income goes. The model sees these texts too, so runs before and after are not the same test.
- Ten dev questions were made to agree with their facts (incomplete_06, incomplete_09, clean_05, qc_tb_04, qc_tb_05, both
  years). No expected answer changed.

085732 re-scored, in scope (80 per arm), before -> after: `alone` 18 -> 18 exact, 21 -> 23 within $10; `catala_mcp` 65 -> 66
and 65 -> 66; `policyengine_mcp` 24 -> 29 and 45 -> 53. Refusal (6 per arm): 0, 4, 4, unchanged. No row lost a pass. None of
the 11 changed rows is one whose question changed; the model answered those ten in their old wording.

Correction after the check run 115521 (2026-12-22): the plain-language rule rejected "number of months child lived with
parent" and accepted the same words with "taxpayer", because "parent" is also in the description of another field. "parent"
and "child" say who a fact is about, which is checked by its person, so they no longer help choose the field; nor does the
entry that holds the field. The same for every arm, but made after seeing a result: one of 438 stored rows changes, 115521
`catala_mcp` incomplete_2025_01, fail -> pass. The re-score of 085732 above is unaffected.

## Third change to the scorer (2026-12-22, user decision)

Why: "whether parent_a claims the child" was rejected and the same words with "parent a" accepted, in every arm. In a
person's name, an id the answer uses or "parent"/"child" plus one letter or digit, an underscore now reads as a space.
Nothing else about matching changed. Made after seeing the full dev run, before any held-out run.

124010 (commit 1929609) re-scored: one of 258 rows changes, `alone` incomplete_2026_09, fail -> pass on both scores. In scope
(80 per arm), before -> after: `alone` 39 -> 40 exact, 61 -> 62 within $10; `catala_mcp` 80 and 80, `policyengine_mcp` 41 and
73, unchanged. Refusal (6 per arm) unchanged. Over all 699 stored dev answers no other verdict changes.

The same edit of the scorer file holds the final gate rule below.

Held-out self-check (`eval/heldout_self_check.py`, 2026-12-22): a perfect answer passes 52 of 52 held-out scenarios, and one
run feeds the gate. It prints counts, ids and field names only.

The scorer, system prompts, tools, engine and turn limit stay as they are until the held-out run is finished. The commit to
compare with is in PROGRESS.md, "Next step".

## Gate rule (final, user decision 2026-12-22, before any held-out run)

Two scores are reported for every arm:

- Exact, the main score: every graded field is right, dollar amounts compared in whole dollars.
- Within $10: a credit or branch credit within $10 of the official amount also counts as right; everything else
  must still be correct. An official $0 against a nonzero answer, or the reverse, never counts as within $10.

New rule, in force. The week 6 gate is passed only if all of this holds on in-scope held-out scenarios:

- Exact score: `catala_mcp` leads each other arm (`alone` and `policyengine_mcp`) by at least 10 percentage points, with the
  95% interval for the lead above zero.
- Within $10 against `alone`: the same.
- Within $10 against `policyengine_mcp`: the score of `catala_mcp` is not lower. No minimum lead. The lead and its interval
  stand at the top of the gate report.

Old rule, recorded 2026-12-22 and replaced the same day: at least 10 points and an interval above zero on BOTH scores
against EACH other arm, so also within $10 against `policyengine_mcp`.

Why it changed: the old rule could not be met if PolicyEngine scored above 90%. It was changed after seeing dev results and
before held-out was run. The dev run of commit 1929609 would have failed the old rule (`policyengine_mcp` 91.2% within $10,
lead +8.8 points, interval +3.8 to +15.0). Any published result must include this disclosure; the gate report prints it.

One run (user decision 2026-12-22, before any held-out run): held-out is run once, 52 scenarios x 3 arms on
gemini-3.6-flash, instead of three times. Reason: cost, to stay within budget. The score rules are the same. No extra runs are
added after seeing the result. Any published result must say it is a single run; the gate report prints it. The interval
covers the choice of scenarios, not how answers vary from run to run.

The interval comes from a paired bootstrap over scenarios.

Calculation (`gate` in `eval/scorer.py`): 10,000 resamples of the scenarios, random seed 20261222, the interval is the
2.5th to 97.5th percentile. There is a verdict only for one complete held-out run with all three arms, no `--limit` and
no row missing as "not run"; anything else, also several runs, is printed for information only. A crash or a malformed answer
counts as a failed row. Command: `python3 -m eval.scorer <run>.json`.

Tool-turn limit (user decision 2026-12-22): 16 model replies per question, the same for every arm, on `gemini-api` and
`claude-cli` (`MAX_TOOL_TURNS` in `eval/run_eval.py`). It was 8 for the Gemini arms, which cut off three `policyengine_mcp`
rows in the dev run of commit 1929609, and unset for `claude-cli`. Dev runs before this change had the old limit. The
`gemini-cli` backend gives the model no tools, so no limit applies.

Not covered: the user prompt template, the parameter schemas of coverage and
required_facts, tool outputs and error messages.

| Input | SHA-256 |
|---|---|
| eval/scorer.py | `db7f3e11491a575094d0cb696c7e6bab5911a188dcfd038064a923a9513f1997` |
| system prompt (alone) | `1ae197c45b1c4e5a42a975ed8b75a2b687721b670de1374de0ccfb9e5f161757` |
| system prompt (catala_mcp) | `56ce1116ead9c8cb1274a5d3ed84f7f0ba5b38fde48f6dbf781f68acfdb18a0f` |
| system prompt (policyengine_mcp) | `e54449ecb8f3819c885a09c1d777daa4e036e174a1e1a62b5ba9c6989e44d24c` |
| mcp_server/server.py tool calculate docstring | `1d897e0c7f97330dd513eb3bdb834ceb50de2715a1b3fe1c7b4af476366686e2` |
| mcp_server/server.py tool coverage docstring | `d48a0804d4e1c62d990c8eef5912284347e30192cdde06bf96e8be0d062fc9d6` |
| mcp_server/server.py tool required_facts docstring | `d1e220dda26f0342c83fd47ece53fbec9b8539994a069f2180f5fe9eb388c5a7` |
| eval/pe_mcp_server.py tool calculate docstring | `133701add21b3347f96a1a53deb2c3425f3209be204fb4b86fe5add891cec286` |
| mcp_server/schema.py calculate input schema | `5bf1ff2e7adcba6194f259478bc3a26da32ea4cfaec370bdc9da052455a52e3e` |
| eval/pe_mcp_server.py calculate input schema | `47a65c28c3658b86b42ba24c17775a07f5166870d550aa9432182d20a3ac9328` |
| eval/scenarios/heldout/scenarios.json | `1e44fa1c2f89622c344035051fbc7667f4271577fbb30632337afdc5812dd595` |
