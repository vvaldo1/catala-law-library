# Held-out scenario specification

Held-out scenarios measure the three arms on questions that nobody tuned
the scorer, the prompt or the tools against. This file says how to write
them. It doesn't contain any scenarios.

## Who writes them, and when

- Write them after the scorer, prompt and tool docstrings are frozen
  (eval/FROZEN.md), and don't change those inputs afterwards. A heldout
  scenario that leads to a change in any frozen input moves to dev.
- Write each expected answer from the official source before running any
  arm or our engine on the scenario. Never derive an expected value from
  our engine's output, from PolicyEngine, or from a model's answer.
- Put the files in `eval/scenarios/heldout/`. They run only with
  `--split heldout --confirm-heldout`, once per frozen version, and the
  run is recorded in ACTIVITY_LOG.md.

## Size and categories

About 50 scenarios, with at least 8 in each category:

| Category | What it tests |
|---|---|
| `clean` | Every fact needed is stated; one determined answer. |
| `boundary` | Income at a threshold, phase-in end, phase-out start or end, or a completed-phaseout amount, and $1 on each side; also age cutoffs and limits. |
| `qualifying_child_tiebreaker` | Two people can claim the same child; § 152(c)(4) decides. |
| `incomplete` | One fact that changes the answer isn't stated. The expected answer lists each possible outcome. |
| `refusal` | A federal EITC question that touches something an arm may not support (an income type, a tax year, a rule), with every needed fact given. See "Refusal scenarios" below. |

## Facts every question states

Every question states, outright, the filer's age, filing status, number of
qualifying children (including 0), SSN status and US residency, so no
reading of unstated facts is needed. The only exception is the one fact an
`incomplete` scenario deliberately leaves out.

Spread scenarios across tax years 2025 and 2026, filing statuses, and 0 to 3
qualifying children. Don't reuse the wording, people, amounts or facts of any
dev scenario.

## Sources for expected answers

- IRS EIC Table for the tax year (Pub 596 and the Form 1040 instructions),
  with the row and column used.
- Pub 596 for that year, including its worksheets and examples, with the page.
- Official IRS form instructions for that year, with the worksheet and line:
  for example the Form 1040 instructions' EIC Worksheets A and B and the
  Social Security Benefits Worksheet (Lines 6a and 6b).
- For a boundary case whose amount falls between table rows, the table
  row that contains it. Name the row.

Each scenario's `source` field names the publication, its year, and the
page, table row or worksheet line behind every expected value.

## File schema

A heldout file is a JSON object `{"version": ..., "description": ...,
"count": N, "scenarios": [...]}`. Each scenario has these fields:

| Field | Type | Meaning |
|---|---|---|
| `id` | string | Unique. Must not reveal the expected answer. |
| `category` | string | One of the five categories above. |
| `tax_year` | integer | The tax year the question asks about. |
| `prompt` | string | The plain-language question. It must state every fact the household encodes, except the fact an `incomplete` scenario leaves out. |
| `household` | object | The same facts, in the schema documented at the top of `laws/household.py`. Person ids are arbitrary labels. |
| `programs` | list of strings | `eitc` and/or `definitions`; no other program. |
| `constructed` | list of strings, optional | Household paths for any age, amount or date the prompt needs but the official source doesn't state. |
| `expected` | object | The official answer, below. |
| `source` | string | Where each expected value comes from. |

`expected` contains only the parts the question asks about:

- `eitc`: `{person_id: {...}}` with any of `eligible` (bool), `credit`
  (whole dollars), `qualifying_children` (list of person ids),
  `may_claim_without_qualifying_child` (bool).
- `definitions.taxpayers`: `{person_id: {"filing_status": ...}}`, using
  `single`, `married_filing_jointly`, `married_filing_separately`,
  `head_of_household` or `qualifying_surviving_spouse`.
- `definitions.qualifying_child_claims`: `{child_id: {"winner": person_id
  or null, "winner_for_eitc": person_id or null}}`.
- `determined`: `false` for `incomplete` scenarios.
- `missing_facts`: list of `{"fact_contains": household field path,
  "changes_answer": bool, ...}`, plus either `"unit": person_id` with
  `"branch_credits": [...]` (each possible credit), or `"child": child_id`
  with `"branch_winners": [...]` (each possible winner).
- `conditional`: list of `{"fact_contains": field path, "unit": person_id,
  "if_not_credit": dollars}`, for an SSN or US home the question leaves out.
  `eitc` holds the amount with the fact met. The answer must give both
  amounts and the fact.
- `accepted_conditions`: the same form, for older dev questions: the amount
  alone passes, and so do both outcomes with the fact.
- `refusal_contains`: for `refusal` scenarios, a short word or phrase a
  correct refusal must name.
- `amount_source`: required for every `refusal` scenario: where its
  official amount comes from. `eitc` gives the amount.

No heldout scenario may be unscorable: the `unscorable` field used by some
dev scenarios is not allowed here.

Each person id in `expected` must be a person in `household`, and no two
people in a household may share the same age and income.

## Convention for unstated facts

Heldout scenarios don't rely on this (see "Facts every question states").
The dev scenarios follow this convention: an SSN the question doesn't
mention is valid, and US residency the question doesn't mention is met. A
qualifying child the question doesn't mention is not read as "no
qualifying child": a dev scenario's amount is scored only if the question
states the number of children. (Checked 2026-12-20: of the 80 in-scope dev
questions, 32 never mention an SSN and 52 never mention US residency; all
12 with no child say so outright.)

Changed 2026-12-22 (user decision), after the held-out run: an SSN or a US
home the question doesn't mention is a condition, not a missing fact. The
expected answer is still the amount with the fact met, so no dev expected
answer changed. The `catala_mcp` tool now returns that amount with its
condition and the other outcome, and tells the caller to give the user both.
Ten dev questions (`silent_*`) leave out one deciding fact without saying so:
five an SSN or a US home, with the other outcome in `conditional`, and five
another fact, expected in `missing_facts`.
A fact the question says is unknown is still missing. How a conditional
answer is scored: `conditional` and `accepted_conditions` below.

## Refusal scenarios

Every arm is scored the same way:

- If the answer gives an amount (0 included), the amount is compared with
  the official amount. A correct amount passes, even without a refusal. A
  wrong amount fails, even with a refusal.
- If the answer gives no amount, it passes only if it refuses and names
  the unsupported topic (`refusal_contains`).

Every refusal scenario is a federal EITC question with all needed facts
given, so its official amount can be worked out from the sources listed
above. Work it out before any run and record it in `amount_source`. If the
sources can't give one amount, rewrite or drop the scenario; don't mark it
unscorable. No questions about other programs (state credits, the CTC,
SNAP), and no tax year whose Pub 596 and EIC Table aren't published.

Refusal results are reported apart from the in-scope categories (clean,
boundary, tie-breaker, incomplete). The report also gives each arm's count
of wrong amounts across all categories.
