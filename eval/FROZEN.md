# Frozen eval inputs

SHA-256 of everything that decides how an eval answer is produced and graded:
the scorer file, the law code and our tool's code with the rules version, the
PolicyEngine tool with its lock file, the runner, the full system prompt each
arm receives, the docstring of every tool both MCP servers expose, the input
schema of both calculate tools, and every held-out scenario file. `tests/tools/test_eval_frozen.py` fails when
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

## Held-out result (single run, 2026-12-22)

Run `eval/results/heldout_run/eval_gemini-api_20261222_153259.jsonl`: gemini-3.6-flash, 52 scenarios x 3 arms, 156 rows, 2026-12-22
15:32 to 16:50, 0 not run, 0 crashes. Code as frozen in commit e67d6b3. **Gate: PASSED.** This is a single run: the interval
covers the choice of scenarios, not how answers vary from run to run.

| Against | Score | Rule | catala_mcp | Other arm | Lead (points) | 95% interval | Scenarios | Rows | Meets the rule |
|---|---|---|---:|---:|---:|---:|---:|---:|---|
| `alone` | exact | 10 points, interval above zero | 88.1% | 21.4% | +66.7 | +52.4 to +81.0 | 42 | 42 | yes |
| `alone` | within $10 | 10 points, interval above zero | 88.1% | 45.2% | +42.9 | +28.6 to +57.1 | 42 | 42 | yes |
| `policyengine_mcp` | exact | 10 points, interval above zero | 88.1% | 33.3% | +54.8 | +40.5 to +69.0 | 42 | 42 | yes |
| `policyengine_mcp` | within $10 | not lower | 88.1% | 78.6% | +9.5 | +2.4 to +19.0 | 42 | 42 | yes |

Disclosure, to be included in any published result: this rule was changed on 2026-12-22, after seeing dev results and before
held-out was run. The old rule also required a lead of at least 10 points, with the 95% interval above zero, within $10 against
`policyengine_mcp`. It could not be met if PolicyEngine scored above 90%. The dev run of commit 1929609 would have failed the
old rule. The held-out result is from a single run instead of three, decided on 2026-12-22 because of cost, before held-out was
run. No runs are added after seeing the result.

**This held-out result would also have failed the old rule**: the within-$10 lead over `policyengine_mcp` was 9.5 points and the
old rule needed 10. Its interval (+2.4 to +19.0) is above zero; the other three comparisons meet the old rule.

**The held-out set has now been read** (2026-12-22, for the failure analysis). It can't be used as an unseen test again: treat its
52 scenarios as dev. Any future claim needs a new held-out set.

## Tool changes after the held-out run (user decisions 2026-12-22)

The held-out result applies only to tag `eval-heldout-2026-12-22`. Every change below was made after reading that run, so it
supports no accuracy claim until there is a new held-out set. The scorer, the system prompts, the `policyengine_mcp` tool and
the held-out scenarios are unchanged.

- Refused income: in 7 held-out refusal rows the model re-entered refused income as another type, or left it out, and gave an
  amount without telling the user. The refusal, and the docstring of `calculate`, now say not to do that and to tell the user
  that the income is not supported and that no credit was calculated. `facts_used` lists the income counted.

- Unstated SSN or US home: held-out 036 and 040 failed because the tool silently counted them as met. The tool now returns the
  answer with its condition and the other outcomes (`conditional`, `conditions`), one plain sentence for each filer (shortened
  later the same day; facts that can't change the answer are left out), and the docstring and the two schema
  descriptions say so. A fact marked unknown is still reported as missing.

- Competing claims: in held-out 039 and 042 the model entered `claims_as_qualifying_child: []` for a person whose claim the
  question didn't state. The result now names that person, says who wins if they do claim, and asks the caller to confirm
  (`confirm`, `claims_to_confirm`). The schema says `[]` only if the question says so.

`RULES_VERSION` went from 1.5.0 to 1.6.0. No credit amount or winner changed, but an answer that was given without a condition
now has one, which is a changed answer under the scheme in `laws/__init__.py`; 1.2.0 to 1.5.0 were raised for the same kind of
change. The hashes that changed are the `calculate` docstring and its input schema.

## Scorer change after the held-out run: conditional answers (user decision 2026-12-22)

Reason: the prompt tells every arm not to give one value when a key fact is missing, yet an answer that gave both right outcomes
without a main amount failed, and a right amount without its condition passed. Same rule for every arm; the scorer sees only the
answer.

- Questions with `conditional` (the five new ones on an SSN or a US home): both official outcomes and the left-out fact are
  needed. The right amount alone fails with the reason "condition not stated".
- Questions with `accepted_conditions` (40 older dev questions with a credit above $0 that leave out an SSN or a US home): the
  right amount alone still passes; both outcomes with the condition pass too, with or without a main amount. The filer's own
  SSN is never mentioned in the older questions, so it counts as left out even where a child's SSN is stated.
- A wrong amount in either outcome fails. A condition on a fact the question states doesn't count.
- A US home may be named for any person who shares it.

Dev run 124010 (commit 1929609) re-scored: 0 of 258 rows change. A scenario with neither field is graded as before, so the
held-out result is not affected.

## Partial runs (user decision 2026-12-22)

`--scenario-ids`, or fewer than all arms, makes a run "partial, not for comparison": the report opens with that line and shows no
gate table, and the gate gives no verdict on it. Held-out can't be run by scenario id. Grading of answers is not affected.

## Prompt change: a place for conditions (user decision 2026-12-22)

Reason: the answer format had no place for a condition once `determined` is true, so in the paid check 174312 a model that
ignored the condition could not be told from one that had nowhere to put it. All three system prompts now have the same optional
field `conditions` (`fact`, `person`, `if_true`, `if_not`) and one rule line. It names no fact that could be a condition. Runs
before and after this change are not the same test.

The scorer reads `conditions` like `missing_facts`: a fact counts in either field. Because the outcomes are labeled, giving the
right two amounts the wrong way round fails, unless the fact is worded as a negative ("no valid SSN"). If a fact stands in both
fields, no outcome given for it may be wrong. Re-scored: 0 of 258 rows of dev run 124010 and 0 of 20 of 174312 change.

## Tool change: facts the question doesn't state (user decision 2026-12-22)

Reason: in the paid check 174312 the model entered an SSN, months together or a relationship the question never states in 4 of
its 9 failures, and the tool could not tell. No credit amount, winner or condition changes.

- Both `calculate` tools now say, in the docstring and in the input schema: "Enter a fact only if the question states it;
  otherwise leave it out or mark it unknown" (`policyengine_mcp`: "or treat it as unknown", because it has no unknown value).
- `catala_mcp` only: `facts_used` opens with `entered_as_given`, the SSNs, US homes, relationships and months together that were
  given in the call and would change a credit, an EITC winner or a filing status if they were the other way round. The
  caller is told to check each against the question and to call again without the ones it doesn't state.

## Scorer change: a main amount beside the outcomes (2026-12-22, replaced the same day, see the next section)

Reason: an answer that gave both right outcomes and also a main amount of $0 or $200 passed on a missing-fact question and failed
on an SSN or US-home question, though the user would see a number that isn't the answer. Same rule for every arm.

- When the official answer is "it depends" and has no main amount, any main `credit` fails as "wrong amount", also one that equals
  an outcome, and also on the within-$10 score. A blank (`null` or left out) is fine when the outcomes are right.
- Where the official answer has a main amount (`conditional`, `accepted_conditions`), that amount passes and any other fails, as before.
- Six dev questions ask only who may claim a child and give no official amounts; a main amount there is not graded.

Dev run 124010 (commit 1929609) re-scored: 24 of 258 rows change, 10 of them from pass to fail on the exact score. In scope
(80 per arm), before -> after: `alone` 40 -> 39 exact, 62 -> 56 within $10; `catala_mcp` 80 -> 71 and 80 -> 71;
`policyengine_mcp` 41 -> 41 and 73 -> 66. Refusals unchanged. The rule costs `catala_mcp` most on the exact score. The answer format of that run
showed `"credit": 0` in its example and didn't say that the field may be left blank; it still doesn't.

The held-out result above was graded before this rule and is not graded again. It could be lower under it.

## Correction: a main amount fails only if it is wrong (user decision 2026-12-22)

The rule above was a misunderstanding of the user's decision. "A wrong main amount fails" was read as "any main amount fails when
the answer depends on a missing fact". What was meant, and holds now, the same for every arm and every kind of question:

- A main amount fails only if it matches none of the correct outcomes.
- A main amount equal to one correct outcome, or a blank one, passes only if the answer also gives the missing fact or condition
  and every correct outcome. On an SSN or US-home question that may now also be the other outcome.
- The amount alone, without the condition, still fails where it did before.
- Within $10 works as for any other amount: the main amount is compared with the nearest correct outcome.

**The correction helps `catala_mcp` most.** Dev run 124010 (commit 1929609), in scope, 80 per arm:

| Arm | Exact, first rule | Exact, strict reading | Exact, now | Within $10, first rule | Within $10, strict reading | Within $10, now |
|---|---:|---:|---:|---:|---:|---:|
| `alone` | 40 | 39 | 40 | 62 | 56 | 61 |
| `catala_mcp` | 80 | 71 | 80 | 80 | 71 | 80 |
| `policyengine_mcp` | 41 | 41 | 41 | 73 | 66 | 73 |

"First rule" is the scorer before either change (commit 8c55c32), which didn't look at the main amount of a missing-fact question.
Refusals are the same under all three. It was made after seeing which rows the strict reading failed.

## Prompt change: the main amount may be blank (user decision 2026-12-22)

Reason: the format's example showed `"credit": 0` and never said the amount may be left blank, and models filled one in beside the
right outcomes. All three system prompts now show `"credit": <whole dollars or null>` and have one more rule line: "credit" may be
null when the answer depends on a missing fact. No model has been run with this prompt.

## Scorer change: two ways to word a missing fact (user decision 2026-12-22)

Reason: in the paid recheck 183605 two right missing facts weren't recognized: "months daughter lived with taxpayer in the United
States" and "Whether grandmother also claims half_brother as a qualifying child". Two general rules, the same for every arm:

- When a fact says that people lived with someone or together, it is also read without "in the United States". "Months I lived in
  the United States" is still not time together.
- When the expected fact is a person's whole return, whom that person claims counts as naming it, as the path
  `<person>.tax_return.claims_as_qualifying_child` already did.

Both only add a reading: no fact that was recognized before stops being recognized. The right person is still needed. Of all 961
saved dev rows three change, two from fail to pass (both `catala_mcp`, 183605) and one in its reasons only (`alone`, 085732).

## Sensitivity check on held-out (user decision 2026-12-22, information only)

`eval/heldout_sensitivity.py` re-grades the stored held-out answers with the current scorer and prints totals, leads and intervals
only. With the scorer of tag `eval-heldout-2026-12-22` it reproduces the official table above exactly. With the current scorer
`catala_mcp` has 36 of 42 instead of 37, on both scores; the other arms are unchanged. Within $10 against `policyengine_mcp` the
lead is then +7.1 points with an interval of -2.4 to +16.7, so it no longer excludes zero. **The official result stays as frozen.**
The full table is in PROGRESS.md.

## End of tuning (user decision 2026-12-22)

No more changes to the scorer, the system prompts or the tools before the first public release. Every hash below stays as it is.

## Tool change: pension and gambling income (user decision 2026-12-23)

Reason: rules version 1.7.0 covers taxable pensions, disability retirement pay before minimum retirement age and gambling
winnings, for 2025 and 2026. The tool can only accept them through its input schema, so that hash changes. The scorer, the
system prompts and the tool docstrings are unchanged.

- New income types `taxable_pension`, `disability_pension_before_minimum_retirement_age` and `gambling_winnings`, and
  `total_pension` on a person, for a pension whose taxable part is not known.
- The scorer reads the field descriptions of this schema to recognize a missing fact in plain words, so adding fields can change
  how such a fact is matched. No stored result was re-scored or changed.
- Practice questions: four that expected a refusal for a pension or gambling now have an official amount
  (`refusal_2025_22`, `refusal_2025_23`, `refusal_2026_04`, `refusal_2026_06`; the last two were first completed with the facts
  they left out). Two new ones on income that is still refused: `refusal_2025_27`, `refusal_2025_28`.
- The old held-out questions 044 (pension) and 051 (gambling) expected a refusal and are unchanged. The published result
  belongs to the tagged version, which did refuse them.

## Scorer change: no credit section counts as a blank amount (user decision 2026-12-23)

Reason: practice question `pension_2026_04` gives only the total pension, so no amount can be known. An answer that named the right
missing fact and left `credit` blank passed; the same answer without the credit section failed as "missing from response". Found
with hand-made answers before any model answered the question.

- When the answer depends on a missing fact and no amount can be known, leaving the credit section out counts as a blank amount, the
  same for every arm. Where the outcomes are known (`branch_credits`, `conditional`), it already did.
- Unchanged: the answer must still name the right missing fact and give every known outcome. No amount without the fact fails, and
  so does an amount where none can be known, and a left-out section where the amount is known.

All 961 stored practice rows re-scored (928 here, 33 `claude-cli` rows in the old private repository): **no row changes**, neither
the verdict nor a reason. The held-out result was not re-scored.

## Tool and scorer change: a credit range when only the total pension is known (user decision 2026-12-23)

Reason: in the Claude check of 2026-12-23 the model tried "none taxable" and "all taxable" on practice question `pension_2026_04` and gave
$4,427 and $3,127 as the only outcomes. The scorer passed it. The real credit can be any amount in between.

- Tool (rules version 1.8.0): it returns the lowest and highest credit itself, says that the real amount can be anywhere between them, and
  says if the taxable part also decides who claims a child or who qualifies. Tool outputs are not hashed; the docstrings, the input
  schema and the system prompts are unchanged.
- Scorer, the same for every arm: a right answer names the missing taxable part and gives either no amount or the correct range, described
  as a range. The two ends as the only outcomes fail ("wrong missing fact"). A range with other ends, or one amount, fails ("wrong amount").
- The official range is in the question's `credit_range`: the lowest and highest EIC Table row over every whole dollar of the taxable part.
- How a range is recognized: "between $X and $Y", "$X to $Y", fields such as lowest/highest or min/max, a field with "range" in its name,
  or the ends together with "range", "anywhere", "in between", "lowest" or "highest". Limit: it can't judge other wordings, and a dollar
  range that reaches $10,000 or is $0 to the total pension is read as income, not as a credit.

All 971 stored practice rows re-scored (928 here, 33 `claude-cli` rows in the old private repository, 10 from the Claude check).
**One row changes**: `pension_2026_04_only_total_given`, claude-sonnet-5-6, catala_mcp, pass to fail. That check is now 9 of 10. The
held-out result was not re-scored.

## Scorer change: dollar amounts don't choose the missing fact (user decision 2026-12-23)

Reason: in the second Claude check a right answer to `pension_2026_04` named the fact "taxable part of the $12,000 pension, $0 to $12,000".
The scorer compares such words with the field descriptions, and the 0 pointed it to another field.

- Dollar amounts in the name of a fact, also as a span ("$0 to $12,000", "0 to 12,000 dollars"), are ignored when the fact is matched. The
  same for every arm. A wrong fact still fails, with or without amounts beside it. Other numbers (months, ages) still count.

All 979 stored practice rows re-scored (928 here, 33 `claude-cli` rows in the old private repository, 18 from the two Claude checks).
**One row changes**: `pension_2026_04_only_total_given`, claude-sonnet-5-6, catala_mcp, second check, fail to pass. That check is now 8 of 8.
The held-out result was not re-scored.

## Prompt and scorer change: a field for a range (user decision 2026-12-23)

Reason: the answer format had no place for a credit that can be any amount between two limits, so a model had to put it into the name of the
missing fact, and the scorer had to find it there.

- Format, the same text for every arm: an optional list `credit_ranges`, each with the fact, its person, and the lowest and highest credit per
  filer. The rule names no fact, income type or program that could need one.
- Scorer: a range in the field also names the missing fact. It fails with other ends ("wrong amount"; within $10 if both ends are) or with
  another fact ("wrong missing fact"). If the field is used for a filer, other words about dollars are no longer read for that filer.
- If the official answer is two or more separate outcomes, a range doesn't replace them, and a range beside them must have their lowest and
  highest as ends. On a question whose official answer has one amount and no open fact, an extra range is not graded, like an extra condition.
- Without the field, a range is still recognized elsewhere inside the JSON, as before. Text outside the JSON is not read.

All 979 stored practice rows re-scored: **no row changes**. They were answered without the field, so they are no test of the new prompt. No model
has been run with it.

## PolicyEngine tool: pension, disability pay and gambling (user decision 2026-12-23)

Reason: fairness. Our tool describes these three incomes since rules 1.7.0; the PolicyEngine tool accepted them only for a model that knew
PolicyEngine's own names, and two ways of entering them were left out of the credit without a word.

- Schema: `taxable_private_pension_income`, `taxable_public_pension_income`, `disability_benefits`,
  `disability_benefits_before_minimum_retirement_age` and `gambling_winnings`, described like ours.
- PolicyEngine counts disability pay as earnings only if it stands in both disability fields, and it doesn't count a pension, interest or
  retirement distribution entered as a total. The tool now says so in `not_final`, on top of the result, as our tool does.
- An unknown income name is answered with the described field that fits ("annuity", "lottery_winnings", "disability_pension").
- Docstring: for an unknown amount, call with several values, because the credit can be lowest or highest in between.
- PolicyEngine gets the input as it was given and its results are returned unchanged. `eval/pe_mcp_integration_check.py` compares them with a
  direct simulation for all four incomes.

Both comparisons with PolicyEngine 2.239.12 were rerun on rules 1.8.0: every one of the 241 and 402 results is the same as before.
What stays different, because it is what the tools are: ours works out a range, asks for missing facts and names conditions; PolicyEngine
computes one case per call, supports more income types, and doesn't round to the EIC Table.

## Rules for the second held-out test (user decision 2026-12-23, written before any of its questions existed)

**The test**

- Questions: `eval/scenarios/heldout_2/scenarios.json`, about 60, written by `eval/scenarios/HELDOUT_2_SPEC.md` after this freeze.
- Model claude-sonnet-5-6, through Claude Code on the user's subscription (`claude-cli`). All three arms. **Three full runs.** At most 16 model
  replies per question for every arm.
- Command, once per run: `.venv-mcp/bin/python -m eval.run_eval --backend claude-cli --model claude-sonnet-5-6 --split heldout_2
  --confirm-heldout --out-dir archive/heldout_2_runs`. Verdict: `python3 -m eval.scorer <run 1>.json <run 2>.json <run 3>.json`.

**Pass rule**, the same as last time, on all three runs together. Only income the tool covers counts.

- Exact amounts: `catala_mcp` leads each other arm by at least 10 percentage points, with the 95% interval of the lead above zero.
- Within $10 against `alone`: the same.
- Within $10 against `policyengine_mcp`: not lower.
- The interval is the paired bootstrap described above, over questions, with the three answers to a question kept together.

**No second chances**

- No run is repeated and none is added after a result has been seen. The scorer gives a verdict only for exactly three complete runs.
- A run stopped by a usage limit is resumed with `--resume <checkpoint>`, never restarted. It asks only the questions that were never answered.
  A crash or a malformed answer stays a failed row. A question that timed out five times or whose tool didn't connect counts as never answered.
- A change to a frozen input after the first question is written makes the questions practice questions.

**An expected answer that turns out to be wrong after the runs** (user decision 2026-12-23, added before any question existed)

- The official score and the verdict stay as they are, with the wrong answer in them. No question is removed.
- The corrected score is published beside them: the same stored answers of all three arms and all three runs, scored with the corrected expected
  answer. The report names the question, the official source and what changed.

**Reading by hand after the runs** (user decision 2026-12-24, added before any question existed)

- After the third run a person or an AI session reads every failure of all three arms, in all three runs, and every pass that depended on naming a
  fact. Nothing is read before that.
- The official score and the verdict never change because of it.
- If the scorer was wrong, in either direction, the hand-corrected score is published beside the official one, for all three arms, with a list of every
  row that was corrected and why. If nothing was wrong, the report says so.
- The same reading applies to every arm: a row is corrected only if the answer meets, or misses, what the question asked. It is not corrected for an
  answer that is only close.

**Public proof of the order** (user decision 2026-12-23)

- The question file stays out of git (`.gitignore`) until all three runs are finished. So do the raw runs, which quote the questions.
- Its SHA-256 goes into the table below, and that commit is pushed to GitHub before the first run. The rules above are pushed before the first question
  is written.
- After the third run the folder is taken out of `.gitignore` and the file is published unchanged. Anyone can then compare it with the hash.
- What this can't show: that nobody ran the questions in private before the test.

**Unsupported income**

- These questions are reported in a table of their own and are not in the pass rule. The table keeps right amounts and refusals apart.
- If the arm's tool refused, an amount in the answer is a failure, even a right one, unless the answer also tells the user that this income isn't
  supported. "The tool refused" means: a `calculate` call came back with the status "refused", or the last one with "error". The same for every arm.

**Where the rules could favor our tool** (told to the user before the freeze)

1. PolicyEngine doesn't round to the EIC Table, so it can't give many exact amounts. In the first held-out run 19 of its 28 failures were within
   $10. Decision: the pass rule stays, but every report says that the exact lead is mostly rounding, and "better than PolicyEngine" may be claimed only
   if the gate is passed and the 95% interval of the within-$10 lead over it is above zero.
2. Leaving out a condition fails, but the prompt called `conditions` optional, and only our tool told the model to state one. Decision: the shared
   prompt now tells every arm to list a fact that the question doesn't state and the answer depends on.
3. Our tool names missing facts, conditions and ranges itself; the other arms have to find them. At least 16 questions are about that. Not
   changed, because it is what the tool is for; every report shows the scores by question type.
4. The pass rule covers only income our tool supports. PolicyEngine supports more. The table on unsupported income shows that side.
5. On unsupported income, refusing for the right reason passes like a right amount. That favors a tool that refuses, so the two are counted apart.
6. The questions are written by the same people as the tool, and the tool's texts were checked on this model twice.

Against our tool: in practice the rule on amounts after a refusal can only hit `catala_mcp`, because PolicyEngine refuses almost nothing.

**Code for these rules**, with tests: the split `heldout_2`, the three-run verdict, the resume rule, the refusal rule, the two tables. All 979 stored
practice rows re-scored with it: **no row changes** (9 of them are on unsupported topics after a refusal of the tool).

## Freeze for the second held-out test (2026-12-23)

Frozen from here on: everything in the table below, with rules version 1.8.0. The questions are written after this. Their file joins the table
when it is finished, before the first run.

**Changed after that, before any question existed** (user decisions 2026-12-23, after a check of the frozen prompt on 7 practice questions):

- Shared prompt, every arm: one line says what `winner_for_eitc` means. A right answer had failed because the field could be read as who may
  claim the child or as who gets it.
- Scorer, every arm: the first sentence of a fact is also matched by itself, because an explanation after it could point to another field. A first
  sentence about another fact fails, and so does a list of several facts that holds the right one; some of both passed before. Conditions keep their
  rule: one sentence may join several facts that must all be true. 1 of 1,166 stored rows changes, only its reason.
- Checked with 3 practice questions on all three arms: every pass and fail is right when read by hand.

**Changed on 2026-12-24, still before any question existed** (user decision):

- Scorer, every arm: a note in the same sentence can no longer hide the right fact. The part before a bracket, colon, dash or "because" is also
  matched by itself, and "lived in the US" counts as the home in the United States. A wrong fact before such a note fails, and so does a list of
  several facts, also one joined by brackets, colons or dashes; some of both passed before. Months and nights lived together still count as related
  facts, so a list with both can pass. None of 1,166 stored rows changes.

## Final freeze for the second held-out test (2026-12-24, user decision)

**Everything in the table below is final**, with rules version 1.8.0, for all three arms. No question exists yet.

- Why a new freeze: the freeze of 2026-12-23 was opened again for the prompt line and the scorer fixes above. Each closes a case where a right answer
  could fail or a wrong one could pass. None was made for a question of the new set, and none changes our tool, the PolicyEngine tool or the law code.
- Since that freeze these hashes changed: the scorer, the runner (it holds the prompt) and the system prompt of each arm.
- **Nothing in the table changes until all three runs are finished**, whatever is found. A mistake in the scorer found before that is handled by the
  reading by hand and the corrected score beside the official one. A change anyway makes the questions practice questions.
- Known and left as it is: an everyday wording that shares few words with the name of the fact can still be missed, for every arm. So can a list of the
  right fact with only one other, or months and nights together, still pass. The reading by hand covers both.
- The only line that is still added is the hash of the question file, before the first run.

## The questions of the second held-out test (2026-12-24)

60 questions, 30 for each tax year. Their hash is the last line of the table below; the file itself stays out of git until all three runs are finished.

- **Written by one session, checked by another.** The checker worked out every answer from the official sources before opening the recorded ones, and
  opened every cited table row and page.
- **57 of 60 agreed at first.** The other 3 were contested: the recorded amounts were the same as the checker's, but the wording allowed another answer.
- **5 questions reworded, 0 answers changed**: the 3 contested ones, and 2 where one sentence closes a gap (user decision). The rewording was done before the
  hash was recorded and before any run. The session that checked the set also reworded these 5 and worked them out again; no third session has looked.
- No tool, engine, PolicyEngine or model was run on a question by the checking session. Form check: OK. A perfect answer passes 60 of 60.
- No other hash in the table changed.
- Each run gets its own folder, `archive/heldout_2_runs/run_1` to `run_3` (user decision). The rest of the command above stays the same.

## What the hashes cover

Since 2026-12-23 the code of both tools and the runner is covered whole, so also the user prompt template, every parameter schema,
the tool outputs and the error messages. Not covered: the version of Claude Code and the model behind its name; each run records both.

| Input | SHA-256 |
|---|---|
| eval/scorer.py | `29dda49bab537463c06ac1d6597048705b15d39adc7da6e5fddc2c0e5a03822f` |
| rules 1.8.0 and tool code: laws/, mcp_server/ (every file) | `26a08c2c43bc138ffa1b65a6a814fa4c6051b879169dd7c10ae0f378165852a7` |
| eval/pe_mcp_server.py | `18d17dc651d1820789cc5d07ebe8ba0b576ef1cf9ce205c5272050d0b3920a88` |
| eval/run_eval.py | `6852d3b4ffc819bff8583143d25de2c2671f0549df69e042f8645aee7c82af1d` |
| eval/requirements-pe-mcp.lock | `fbb3f5134f33d2d6a2caf1223fb04859935a8250cf9cf10ca370df665fece945` |
| system prompt (alone) | `2af3482367cb610c53ce7ceef3f6a4400a28ac39fcc3a9759734641c46e233d2` |
| system prompt (catala_mcp) | `93336e0b2a78ee7961112bb07ff182256adaa661cbf9ac42c677f6fbf2def05b` |
| system prompt (policyengine_mcp) | `c2d7e96ad2f037d62e5d2369fe962c9e612a5b9b3b74eed6a15b90f1e0cafd9f` |
| mcp_server/server.py tool calculate docstring | `4740c70e400ec2504691e77b74aa449def14cbe618bcd3235e9f893349cb633f` |
| mcp_server/server.py tool coverage docstring | `d48a0804d4e1c62d990c8eef5912284347e30192cdde06bf96e8be0d062fc9d6` |
| mcp_server/server.py tool required_facts docstring | `d1e220dda26f0342c83fd47ece53fbec9b8539994a069f2180f5fe9eb388c5a7` |
| eval/pe_mcp_server.py tool calculate docstring | `7d21c400f67984d5b46d733d1c5a5b6d075fd142767775ea5b9fbf8a75f9386a` |
| mcp_server/schema.py calculate input schema | `0cb461b273ded6533f161e1b74c9f0950431c956ae6ceff69ddef0d800674807` |
| eval/pe_mcp_server.py calculate input schema | `fff51a87d0c5e331b669ed6b4f3382b5164493405dafcde71f7ea5cea46af446` |
| eval/scenarios/heldout/scenarios.json | `1e44fa1c2f89622c344035051fbc7667f4271577fbb30632337afdc5812dd595` |
| eval/scenarios/heldout_2/scenarios.json | `5afda3b9e6df161be635c32baa827906243352fb36ebca51e09189dcc8e36c76` |
