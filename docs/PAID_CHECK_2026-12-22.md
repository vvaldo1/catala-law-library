# Paid check of the new tool messages, 2026-12-22

**partial, not for comparison.** One arm (`catala_mcp`), 20 dev questions, one run. Results:
`eval/results/eval_gemini-api_20261222_174312.jsonl`. Every tool call was read by hand. Nothing found here has been fixed.

gemini-3.6-flash answered all 20 rows, 17:43 to 17:48. 0 not run, 0 crashes, 0 retries. 29 tool calls: 19 calculated, 6
refused, 1 input error, 3 `coverage`. Tokens: 300,419 input (0 cached), 43,959 output, 49 requests; **$0.39** at list price
(0.75 and 3.75 dollars per million).

## Scores

| Group | Passed as scored | Answer right, read by hand |
|---|---:|---:|
| 10 new questions (`silent_*`) | 2 | 3 |
| 6 refusals | 5 | 6 |
| 4 older questions | 4 | 4 |

The older four: every older in-scope dev question with a credit above $0 that mentions neither an SSN nor a US home (rule fixed
before the run; exactly four fit).

## Every failure

| Question | Cause |
|---|---|
| silent_2025_01 child's SSN | Model made up the fact: it entered `valid_ssn: true` for the child |
| silent_2025_02 spouse's SSN | Model made up the fact: it entered `valid_ssn: true` for the spouse |
| silent_2025_04 where the child lived | Model made up the fact: 12 months together |
| silent_2026_05 who the boy is | Model made up the fact: foster child, then "child" in a second call |
| silent_2025_03 family home | Condition ignored: the tool said "$4,196 if the main home was in the United States for more than half the year, $0 if not"; the answer was $4,196 |
| silent_2026_01 home, no child | Condition ignored, the same way ($488 or $0) |
| silent_2026_02 one child's SSN | Right fact and both right amounts, but with a main credit of $0 that no tool result holds |
| silent_2026_03 grandmother's claim | **Mistake in the question, mine**: the text says half brother, the recorded facts say sibling, so the scorer could not match the filer. The answer is right |
| refusal_2025_22 pension | **Scorer wording**: it looks for "taxable pension", the answer says "pension income". The refusal is right |

## Were conditions passed on?

- The tool gave a sentence with a condition the question really leaves open in 6 answers (the older four, silent_2025_03 and
  silent_2026_01). The model passed it on in **0 of 6**.
- In 1 of the 5 SSN and US-home questions the user got both outcomes (silent_2026_02): there the model marked the SSN unknown
  itself, so the tool reported a missing fact.
- All three facts reported as missing by the tool in the other new questions reached the user with both amounts.
- The answer format has no place for a condition when `determined` is true, so this run can't tell whether the model ignores
  the sentence or has nowhere to put it.
- In 6 of the 10 new questions the model left a US home out of the call although the question states it (in 2 of them the SSNs
  too), so the tool named a condition that wasn't needed. It never called again to add the fact.

## Income the tool doesn't cover

Six refusal questions, 7 `calculate` calls. No income was entered under another type, and no final answer gave an amount or
hid the income. All six say the income isn't supported and no credit was calculated. In one (Social Security) the first call
left the income out and got $649; the model then called again with it, was refused, and refused.

## Competing claims

- In the two grandparent questions the parent was entered as claiming nobody. The question says so, so that was right. The tool
  asked to confirm; the model made no second call and didn't mention it.
- In silent_2026_03 the model left the grandmother's claim out. The tool reported it missing, and the user got both outcomes
  ($4,427 or $16). No claim was assumed.

## Also seen

- silent_2025_05 passes, but the model made up the spouse's age (40) because the tool requires one.
- silent_2026_04 passes with both right outcomes and also a main credit of $200, although nothing is determined. The same habit
  fails silent_2026_02. The two kinds of question are graded differently here.

## Recommended fixes, none made at the time (all done later the same day, see `docs/PAID_RECHECK_2026-12-22.md`)

1. Give the answer format a place for a condition, the same for every arm. This is a prompt change, so all arms must be frozen
   again. It also shows whether the model ignores conditions.
2. Say in the schema that an SSN, months together and a relationship are given only if the question states them, and list in
   `facts_used` which SSNs the call gave as valid. Made-up facts caused four of the nine failures, and the tool can't detect
   them otherwise.
3. Correct the half brother in silent_2026_03 ("half_sibling").
4. Look for "pension" instead of "taxable pension" in refusal_2025_22, for every arm.
5. Decide how a main amount beside both right outcomes is graded, and grade both kinds of question the same way.
