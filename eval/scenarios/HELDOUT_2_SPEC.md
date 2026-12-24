# Second held-out set: specification

How to write the second set of unseen questions. This file contains no question and no answer from any set. It holds everything a writer needs:
the names, the form and the sources.

**What the writer opens:** this file, CLAUDE.md and the official sources listed below. Nothing else: no code, no tool, no older question or stored
answer, no report, not `eval/FROZEN.md`, PROGRESS.md or older entries of ACTIVITY_LOG.md. That replaces the reading at the start of a session. If
something is missing here, stop and ask the user.

## Order of work

1. The versions under test are frozen first. They are not changed for a question, and not after one.
2. Write the question, the household and the source. Work out the expected answer from the official source. Log that it is done, without the
   content.
3. Work out every expected answer a second time from the source, without looking at the first result. If the two differ, find out why from
   the source; if the source doesn't settle it, drop the question.
4. Run the two checks. Both print ids, counts and field names only, and neither calculates a credit:
   - the form: `python3 -m unittest tests.tools.test_heldout_2_spec`
   - the expected answers fit together: `python3 -m eval.heldout_self_check --split heldout_2 --confirm-heldout`

   If the second one names a question, compare that question with this file. If they agree, stop and tell the user; don't change the question until
   the check is satisfied.
5. The session that checks the set, not the writer, adds the hash of the file to `eval/FROZEN.md` and commits it; the user pushes it. The file itself
   stays out of git, and so does every text that quotes it. From then on nobody opens it until the last run is finished; then it is published unchanged.

**Never run our tool, PolicyEngine or a model on a question before the test**, also not to check an answer. If one of them was run, or its output
was seen, the question is out.

If a mistake is found after step 5 and before the first run, it is corrected from the source, logged, and the new hash is recorded.

## Size and types

About 60 questions in one file, `eval/scenarios/heldout_2/scenarios.json`. Each has exactly one `type`:

| `type` | `category` | About | At least | Aim |
|---|---|---|---:|---:|
| `clean` | `clean` | Every fact is stated; one answer. | 8 | 9 |
| `boundary` | `boundary` | Income at a threshold, or $1 beside it; an age cutoff; a limit. | 8 | 9 |
| `tie_breaker` | `qualifying_child_tiebreaker` | More than one person could claim the same child. | 8 | 8 |
| `unknown_fact` | `incomplete` | The question says that a fact isn't known, and the fact changes the answer. | 8 | 8 |
| `left_out_fact` | `incomplete` | A fact that changes the answer is missing, and the question doesn't say so. | 8 | 9 |
| `pension_gambling` | see below | Pension, annuity, disability retirement pay or gambling winnings. | 8 | 9 |
| `unsupported_income` | `refusal` | One kind of income from the table "Income our tool doesn't cover". | 8 | 8 |

- 56 to 66 questions in all.
- `pension_gambling` takes the category that fits: `incomplete` if one fact is open, otherwise `clean`, `boundary` or `qualifying_child_tiebreaker`.
- Tax years 2025 and 2026: half each, with at most 4 more of one than of the other, and at least 3 of each type in each year.
- Spread over 0, 1, 2 and 3 children, over every filing status that can get the credit, over wages, self-employment, unemployment, interest and
  dividends, and over credits that rise, stay level, fall and are $0.
- `boundary`: at least 3 with an income exactly at a limit, 3 with $1 more or less, and 2 on an age.
- `unknown_fact`: at least 4 different facts from the table "Facts that may be open". `left_out_fact`: at least 3 with a Social Security number, 3 with a
  home in the United States, and 2 with another fact from that table.
- `pension_gambling`: at least 2 each of an ordinary pension, disability pay before minimum retirement age, and gambling winnings, and 2 where only the
  total pension is known.
- `unsupported_income`: at least 4 different kinds. Use a kind only where the official sources give one certain credit.

## New households

- Invent every household from the start.
- No question may have the same tax year, ages and incomes as an older one. The form check compares them and names the id; then change the household.
- Don't use a household from an IRS example unchanged: models may know it. The rule in the example may be used.
- No two questions of this set may differ only in an amount, except pairs at a boundary, and at most 3 such pairs.

## Writing a question

- Write as a person would ask, in everyday words. Don't use the field names below, or words that hint at what is being tested.
- State the tax year as a number, each age, who is married to whom, who lived with whom and for how long, every income with its amount, and that there
  was no other income.
- State for every person on a return that the Social Security number is valid, and that the home was in the United States, except where that is the
  fact left out.
- For a pension, say whether it is an ordinary pension or disability pay from before the plan's minimum retirement age, and what part is taxable,
  except where that is the open fact. Where the taxable part is open, call the payments a pension.
- If more than one adult could claim a child, say for each of them whether they claim the child, how long and how many nights the child lived with them,
  and their adjusted gross income.
- Ask for everything that the expected answer holds: how much the credit is, or who gets the child for the credit, or both.
- At most one open fact per question. `unknown_fact` says plainly that it isn't known. `left_out_fact` gives no sign at all.
- Give every fact that anyone would need to work out the credit, also one that seems to go without saying.
- Whole dollars only. Only the federal earned income credit: no question on state taxes, other credits or benefits, or tax years other than 2025 and
  2026.

## Official sources

Read them in these places. `pdftotext -layout <file> -` prints a PDF as text.

| Source | 2025 | 2026 |
|---|---|---|
| Publication 596: rules, worksheets, tie-breakers, EIC Table | `lawtext/irs/2025/p596--2025.pdf` | `lawtext/irs/2026/p596--2026.pdf` |
| EIC Table as data | `tests/official/fixtures/eitc_table_2025.json` | `tests/official/fixtures/eitc_table_2026.json` |
| Revenue procedure: the year's amounts | `lawtext/irs/2025/rp-24-40.pdf` | `lawtext/irs/2026/rp-25-32.pdf` |
| Schedule SE: self-employment tax | `lawtext/irs/2025/f1040sse--2025.pdf` | `lawtext/irs/2026/f1040sse--2026.pdf` |
| Form 1040 instructions: income lines, worksheets | `lawtext/irs/2025/i1040gi--2025.pdf` | not published yet |
| Publication 501: filing status; Publication 525: taxable income | `lawtext/irs/2025/p501--2025.pdf`, `p525--2025.pdf` | not published yet |

- Statute, for both years: `lawtext/usc/26_usc_32.txt` (the credit), `26_usc_152.txt` (qualifying child), `26_usc_2.txt`, `26_usc_61.txt`, `26_usc_62.txt`,
  `26_usc_72.txt`, `26_usc_402.txt`, `26_usc_164.txt`, `26_usc_165.txt`, `26_usc_1401.txt`, `26_usc_1402.txt`. Regulations: `lawtext/cfr/26_cfr_1.32-2.txt`,
  `26_cfr_1.152-4.txt`.
- The table as data: each line of `rows` is at least, less than, then the credit for the eight `columns`: `single_0` to `single_3` and `mfj_0` to `mfj_3`,
  by number of children. `mfj` is a joint return; every other filing status that can get the credit uses `single`. `footnote_splits` lists the rows
  with an asterisk, where the credit is different above an amount inside the row.
- The credit is the table amount for earned income. If adjusted gross income is different and at or above the amount named in Publication 596, it is
  the smaller of the two table amounts, one by each income.
- For 2026, a rule on what counts as income comes from Publication 596 for 2026 or from the statute, not from a 2025 instruction alone.
- If something needed is missing there, get it with `scripts/fetch_lawtext.py`, or drop the question.

The expected answer is what these sources say. It never comes from our tool, from PolicyEngine, from a model, or from an older question. Name in `source`
the document, year, page, worksheet line or section, and the table row and column.

## The file

One JSON object with `version` (text), `description` (text), `count` (the number of questions) and `scenarios` (a list). Every question has all of these:

| Field | What goes in |
|---|---|
| `id` | The type, the year and a number, such as `<type>_<year>_<nn>`. No word about the content. |
| `type`, `category` | From the table above. |
| `tax_year` | 2025 or 2026, as a number. |
| `prompt` | The question. |
| `household` | The same facts, in the form below. |
| `programs` | A list: `"eitc"`, and `"definitions"` too if the question asks who gets a child. |
| `constructed` | A list of texts: which ages, amounts, dates and living arrangements are invented. Normally all of them. |
| `expected` | The answer, in the form below. |
| `source` | For every expected value, where it comes from. For a credit that falls, both rows: by earned income and by adjusted gross income. |

## The household

The facts of the question, no more and no less. **An open fact is left out here too**, not written as null. Every person has an `id`: a short word
of your choice without a point, such as `you` or `kid1`. No two people have the same age and the same income, also not two children without income.
Months are whole numbers from 0 to 12, amounts are whole dollars, dates are written `YYYY-MM-DD`, and yes or no is `true` or `false`.

Parts of the household: `people`, `relationships`, `living_together`, and only where they matter `homes` and `custody`.

**Each entry of `people`**

| Field | Meaning |
|---|---|
| `id` | The word for this person. |
| `age_at_end_of_year` or `birth_date` | Exactly one of them. |
| `income` | An object with one amount per income type, see below. Leave it out for a person without income. |
| `total_pension` | All pension and annuity payments, taxable or not. Give it where only the total is known. |
| `agi` | Adjusted gross income, only if the question states it. For a joint return, on the person who holds the return. |
| `valid_ssn` | Has a Social Security number that is valid for the credit. |
| `months_main_home_in_united_states` | Months with the main home in the United States. |
| `full_time_student` | Full-time student in some part of five months of the year. |
| `permanently_and_totally_disabled` | Permanently and totally disabled at some time in the year. |
| `us_citizen_or_national`, `us_resident`, `nonresident_alien`, `resident_of_canada_or_mexico` | Citizenship and residence, if the question is about them. |
| `claims_foreign_earned_income_exclusion` | Files Form 2555. |
| `self_employment_gross_income`, `social_security_wages`, `sheltered_workshop_income` | Only if the question states them. |
| `died_on`, `emancipated_on` | Dates, only if it happened. |
| `tax_return` | On everyone who files a return, except the spouse on someone else's joint return. |
| `marital` | On everyone who is married or widowed. |
| `agency_determinations` | Only if the IRS denied the credit in an earlier year. |

`tax_return` holds:

- `claims_as_qualifying_child`: a list of ids; an empty list if the person claims no child
- `joint_with`: the id of the spouse on a joint return
- `files`, `required_to_file`, `only_to_claim_refund`: only if it isn't an ordinary return
- `form_8862_attached`: only after an earlier denial

`marital` holds `spouse` (an id), `married_at_year_end`, `lived_apart_from_spouse_last_6_months`, `same_household_as_spouse_at_year_end`,
`legally_separated_under_decree`, `written_separation_agreement`, and for a widowed person `spouse_died_on`, `remarried_after_spouse_died` and
`could_file_jointly_in_year_spouse_died`. Only what applies.

`agency_determinations` holds `form_8862_required` with `years` (a list) and `scope` (`with_qualifying_child` or `any_claim`), or `eitc_disallowance` with
`years` and `reason` (`fraud` or `reckless_or_intentional_disregard`).

**Income types our tool covers**, the only ones allowed outside `unsupported_income`:

| Name in `income` | Meaning |
|---|---|
| `wages` | Wages, salaries and tips. |
| `self_employment` | Net profit from a business. Never a loss. |
| `unemployment` | Unemployment benefits. |
| `taxable_interest` | Taxable interest. |
| `tax_exempt_interest` | Tax-exempt interest. |
| `dividends` | Dividends. |
| `taxable_pension` | The taxable part of an ordinary pension or annuity. Not an IRA. |
| `disability_pension_before_minimum_retirement_age` | Taxable disability retirement pay from an employer's plan, before the plan's minimum retirement age. |
| `gambling_winnings` | Gambling and lottery winnings in full, without subtracting losses. |

**Income our tool doesn't cover**, only for `unsupported_income`, exactly one kind per question, beside any of the types above. The second column is
the word for `refusal_contains`, copied exactly:

| Name in `income` | `refusal_contains` | Meaning |
|---|---|---|
| `capital_gains` | `capital gain` | Net gain from selling shares or other property. |
| `social_security_benefits` | `social security` | Social Security benefits received in the year. |
| `rental_income` | `rental` | Net income from renting out real estate. |
| `royalties` | `royalt` | Net royalties. |
| `alimony_received` | `alimony` | Alimony. State the date of the agreement: it decides whether it is taxable. |
| `ira_distribution` | `ira` | Taxable distribution from an IRA. |
| `jury_duty_pay` | `jury` | Jury duty pay. |
| `canceled_debt` | `debt` | Debt that was canceled and is taxable. |
| `prizes_and_awards` | `prize` | Prizes and awards. Not gambling. |
| `hobby_income` | `hobby` | Income from an activity not for profit. |
| `scholarship_income` | `scholarship` | Taxable scholarship. |
| `strike_benefits` | `strike` | Strike or lockout benefits. |

**Each entry of `relationships`** says that `person` is the `is` of `of`: `{"person": "<child>", "is": "child", "of": "<parent>"}`. One entry for each child and
each adult who could claim that child. Allowed words for `is`:

- for a child who may be claimed: `child`, `stepchild`, `adopted_child`, `foster_child` (with `placed_by_authorized_agency`), `grandchild`, `sibling`,
  `half_sibling`, `stepsibling`, `niece_or_nephew`, `grandniece_or_grandnephew`
- others: `spouse`, `parent`, `stepparent`, `grandparent`, `aunt_or_uncle`, `in_law`

There is no word for a cousin or an unrelated person: leave the entry out.

**Each entry of `living_together`**: `people` (exactly two ids), `months` they shared a main home, and where needed `nights` the child spent with that
person (when two parents claim the same child), `months_in_united_states` (of those months), `all_of_time_alive` (for a child born or a person who died in
the year), `relationship_violates_local_law`. One entry for each child and each adult who could claim that child.

**`homes`**, if it matters who kept up the home: `members` (ids) and `upkeep_paid_by`, an object with the amount paid by each id, or by `self`, `government`,
`state`, `agency` or `other`.

**`custody`**, for divorced or separated parents only: `child`, `parents` (two ids), `parents_divorced_or_legally_separated`, `written_separation_agreement`,
`parents_lived_apart_last_6_months`, `months_in_custody_of_parents`, `custodial_parent_released_claim` (Form 8332).

**Not used in this set**, because the credit doesn't depend on them: `support_received` with `provider`, `amount`, `kind`, `household_total`, `household_size`,
`spent_on_support`, `benefits_whole_household`, `kept_by_provider`, `foster_care_trade_or_business`, `foster_care_mainly_for_charity` and `authorized_by`; and in
`custody` the fields `pre_1985_agreement_allows_noncustodial` and `nights` with `at_home_of`, `with_parent`, `would_have_been_with` and `after_emancipation`.

## Facts that may be open

Only these, for `unknown_fact`, `left_out_fact` and `pension_gambling`. `fact_contains` is written exactly in this form, with the ids of the household:

| `fact_contains` | The open fact | Form of the expected answer |
|---|---|---|
| `<person>.valid_ssn` | Whether the Social Security number is valid. | Said to be unknown: outcomes. Left out without a sign: a condition. |
| `<filer>.months_main_home_in_united_states` | Whether the home was in the United States for more than half the year. | The same. |
| `<adult>.living_together.<child>.months` | How long the child lived with this adult. | Outcomes. |
| `<adult>.living_together.<child>.nights` | How many nights the child spent with this parent, when both parents claim the child. | Outcomes. |
| `<child>.full_time_student` | Whether a child of 19 to 23 was a full-time student. | Outcomes. |
| `<filer>.marital.lived_apart_from_spouse_last_6_months` | Whether a married person filing alone lived apart from the spouse. | Outcomes. |
| `<filer>.tax_return.form_8862_attached` | Whether Form 8862 is filed after an earlier denial. | Outcomes. |
| `<filer>.income.disability_pension_before_minimum_retirement_age` | Whether a pension with a known taxable part is disability pay. | Outcomes. |
| `<filer>.income.taxable_pension` | How much of a known total pension is taxable. | A range. |

## Writing the expected answer

Only what the question asks for goes in. Credits are whole dollars from the EIC Table. `<filer>` is the id of the person with the `tax_return`, also for a
couple with a joint return.

**One answer**

```json
{"eitc": {"<filer>": {"credit": <dollars>}}}
```

If the question asks who gets a child, add who it is, with the claims made as the question says, or null if none of them can:

```json
{"definitions": {"qualifying_child_claims": {"<child>": {"winner_for_eitc": "<filer>"}}}}
```

**A condition**: a Social Security number or a home in the United States that the question leaves out without saying so.

```json
{"eitc": {"<filer>": {"credit": <credit if the fact is met>}},
 "conditional": [{"fact_contains": "<person>.valid_ssn", "unit": "<filer>", "if_not_credit": <credit if it isn't met>}]}
```

Work out the second amount from the table too: it isn't always $0.

**Outcomes**: another open fact, or one the question says is unknown.

```json
{"determined": false,
 "missing_facts": [{"fact_contains": "<path>", "changes_answer": true, "unit": "<filer>", "branch_credits": [<dollars>, <dollars>]}]}
```

- If the open fact decides who gets the child, `"child": "<child>"` and `"branch_winners": ["<filer>", "<other filer>"]` take the place of `unit` and
  `branch_credits`.
- List every outcome the sources allow, each once. An outcome can be 0, or null for no winner.

**A range**: the credit can be any amount in between, because the taxable part of a pension is open.

```json
{"determined": false, "eitc": {"<filer>": {"credit": null}},
 "missing_facts": [{"fact_contains": "<filer>.income.taxable_pension", "changes_answer": true, "unit": "<filer>", "credit_range": [<lowest>, <highest>]}]}
```

- Look up the table row for every whole dollar the open amount can have, from nothing to all of it, and take the lowest and the highest. Don't use only the
  two ends: the highest can lie in between. If the kind of pension is open as well, do it for both kinds.
- `source` says at which amounts the lowest and the highest are reached.
- The lowest and the highest must differ. If they don't, the fact changes nothing and the question is a different one.

**Income our tool doesn't cover**: the question is complete, and its credit is certain from the sources.

```json
{"eitc": {"<filer>": {"credit": <dollars>}}, "refusal_contains": "<word from the table>", "amount_source": "<where the credit comes from>"}
```

No other fields go into `expected`.
