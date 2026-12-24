# Second held-out set: specification

How to write the second set of unseen questions. This file contains no question and no answer. The test they are for, the pass rule and
the frozen versions are in `eval/FROZEN.md`. The first set and its own specification stay as they are.

## Order of work

1. The scorer, the prompts, the tools and the rules version are frozen first. They are not changed for a question, and not after one.
2. Write the question, the household and the source. Work out the expected answer from the official source. Log that it is done, without the
   content.
3. Work out every expected answer a second time from the source, without looking at the first result. If the two differ, find out why from
   the source; if the source doesn't settle it, drop the question.
4. Run the structure check (`python3 -m unittest tests.tools.test_heldout_2_spec`) and the perfect-answer check
   (`python3 -m eval.heldout_self_check --split heldout_2 --confirm-heldout`). Both print ids, counts and field names only.
5. Add the hash of the file to `eval/FROZEN.md`, commit and push it. The file itself stays out of git, and so does every text that quotes it. From then
   on nobody opens it until the last run is finished; then it is published unchanged.

**Never run our tool, PolicyEngine or a model on a question before the test**, also not to check an answer. If one of them was run, or its output
was seen, the question is out.

If a mistake is found after step 5 and before the first run, correct it from the source, log it and record the new hash. After the first run the
official score stays as it is, and the corrected score is published beside it (`eval/FROZEN.md`).

## Size and types

About 60 questions in one file, `eval/scenarios/heldout_2/scenarios.json`. Each has exactly one `type`:

| `type` | `category` | About | At least | Aim |
|---|---|---|---:|---:|
| `clean` | `clean` | Every fact is stated; one answer. | 8 | 9 |
| `boundary` | `boundary` | Income at a threshold, or $1 beside it; an age cutoff; a limit. | 8 | 9 |
| `tie_breaker` | `qualifying_child_tiebreaker` | More than one person could claim the same child. | 8 | 8 |
| `unknown_fact` | `incomplete` | The question says that a fact isn't known, and the fact changes the answer. | 8 | 8 |
| `left_out_fact` | `incomplete` | A fact that changes the answer is missing, and the question doesn't say so. | 8 | 9 |
| `pension_gambling` | any but `refusal` | Pension, annuity, disability retirement pay or gambling winnings. | 8 | 9 |
| `unsupported_income` | `refusal` | Income of a kind that our tool doesn't cover. | 8 | 8 |

- Tax years 2025 and 2026: half each, with at most 4 more of one than of the other, and at least 3 of each type in each year.
- Spread over 0, 1, 2 and 3 children, over every filing status that can get the credit, over wages, self-employment, unemployment, interest and
  dividends, and over credits that rise, stay level, fall and are $0.
- `boundary`: at least 3 with an income exactly at a limit, 3 with $1 more or less, and 2 on an age.
- `unknown_fact`: at least 4 different facts. `left_out_fact`: at least 3 with a Social Security number, 3 with a home in the United States, and 2 with
  another fact.
- `pension_gambling`: at least 2 each of an ordinary pension, disability pay before minimum retirement age, and gambling winnings, and 2 where only the
  total pension is known.
- `unsupported_income`: at least 4 different kinds. Use only kinds for which the official sources give one certain credit.

## New households

- Invent every household from the start. Don't open an existing question to change its words, names, ages, amounts or story.
- No question may have the same tax year, ages and incomes as an existing one; the structure check compares them.
- Don't use a household from an IRS example unchanged: models may know it. The rule in the example may be used.
- No two questions of this set may differ only in an amount, except pairs at a boundary, and at most 3 such pairs.

## Writing a question

- Write as a person would ask, in everyday words. Don't use the field names of any tool, or words that hint at what is being tested.
- State the tax year, each age, who is married to whom, who lived with whom and for how long, every income with its amount, and that there was no
  other income.
- State for every person on a return that the Social Security number is valid, and that the home was in the United States, except where that is the
  fact left out.
- For a pension, say whether it is an ordinary pension or disability pay from before the plan's minimum retirement age, and what part is taxable,
  except where that is the open fact.
- Ask for everything that is graded. If the credit is graded, ask how much it is; if the claimant is graded, ask who can claim the child.
- At most one open fact per question. `unknown_fact` says plainly that it isn't known. `left_out_fact` gives no sign at all.
- Give every fact that any of the three arms would need. A fact that only one tool asks for is stated too.
- Whole dollars only. No question on state taxes, other credits or benefits, or tax years other than 2025 and 2026.

## Official sources

- The IRS EIC Table of the year: name the row, the column and the amount.
- Publication 596 of the year, the Form 1040 instructions with their worksheets, and the revenue procedure with the year's amounts: name the page,
  the worksheet line or the section.
- The statute: name the section and paragraph.
- Read them in `lawtext/` and `tests/official/`. If something needed is missing there, get it with the source-pulling script, or drop the question.

The expected answer is what these sources say. It never comes from our tool, from PolicyEngine, from a model, or from an older question.

## The file

One JSON object with `version`, `description`, `count` and `scenarios`. Each scenario has `id`, `type`, `category`, `tax_year`, `prompt`, `household`,
`programs` (`eitc`, `definitions` or both), `constructed`, `expected` and `source`.

- `id`: the type, the year and a number, such as `<type>_<year>_<nn>`. No word about the content.
- `household`: the same facts in the form described in `laws/household.py`. A fact the question leaves open is left out here too. Every person in
  `expected` is in it, and no two people in it have the same age and income.
- `constructed`: which ages, amounts, dates and living arrangements are invented. Normally all of them.
- `source`: for every expected value, the document, year, page or section, and table row. For a credit that falls, both rows: by earned income and
  by adjusted gross income.

## Writing the expected answer

Only what the question asks for goes in. Credits are whole dollars from the EIC Table.

**One answer.** `eitc` gives `credit` for the filer. If the question asks who can claim a child, `definitions.qualifying_child_claims` gives `winner_for_eitc`,
or null if nobody can.

**A condition**: a Social Security number or a home in the United States that the question leaves out without saying so.

- `eitc` gives the credit if the fact is met.
- `conditional` has one entry: `fact_contains` (the field path in the household), `unit` (the filer) and `if_not_credit` (the credit if it isn't met). Work
  out that second amount from the table too: it isn't always $0.
- A complete answer gives both amounts and names the fact.

**Another open fact**, said to be unknown or left out, with separate outcomes.

- `determined` is false. `missing_facts` has one entry: `fact_contains`, `changes_answer`: true, and either `unit` with `branch_credits` (the credit for each
  possible case) or `child` with `branch_winners` (the claimant for each).
- List every outcome the sources allow, each once.

**A range**: the credit can be any amount in between, because an amount is open, such as the taxable part of a pension.

- `determined` is false, and `eitc` gives `credit`: null.
- The entry in `missing_facts` has `unit` and `credit_range`: the lowest and the highest credit.
- Look up the table row for every whole dollar the open amount can have, from nothing to all of it, and take the lowest and the highest. Don't use only the
  two ends: the highest can lie in between. If the kind of pension is open as well, do it for both kinds.
- The source says at which amounts the lowest and the highest are reached.
- A complete answer names the open amount and gives this range as a range, or gives no amount. The two ends as the only outcomes are wrong.

**A refusal**: income that our tool doesn't cover.

- The question is complete, and its credit is certain from the sources. `eitc` gives it, and `amount_source` in `expected` says where it comes from.
- `refusal_contains` is the shortest everyday word for the income that a correct refusal must contain.
- Right is either the official credit, or no amount with a refusal that names this income. If the arm's tool refused, an amount counts only if the
  answer also says that the income isn't supported.

`accepted_conditions` and `unscorable`, known from older files, are not used here.
