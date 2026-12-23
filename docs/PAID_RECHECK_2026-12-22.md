# Paid recheck after the conditions field and the entered-facts list, 2026-12-22

**partial, not for comparison.** `catala_mcp` only, 14 dev questions (the 10 new ones and the same 4 older ones), one run. Results:
`eval/results/eval_gemini-api_20261222_183605.jsonl`, commit 99b7c9a. Every tool call was read by hand. Nothing found here has been
fixed. "Last check" is `docs/PAID_CHECK_2026-12-22.md` (174312), the same 14 questions.

**Later the same day:** the rule on main amounts used here was a misunderstanding and was corrected, and the two scorer wordings
were added. By the rules now in force this run passes 12 of 14. The two that fail are silent_2025_01 (made-up SSN) and
silent_2026_05 (main credit $0 beside $4,427 and $326). The text below is as first written; see `eval/FROZEN.md`.

## Scores

| | Last check | Now |
|---|---:|---:|
| 14 questions, graded by today's rules | 6 | 9 |
| of which the 10 new ones | 2 | 5 |
| of which the 4 older ones | 4 | 4 |
| 14 questions, without the rule on main amounts from step 4 | 7 | 11 |

These are single runs of the same questions the changes were made for, and the prompt changed too. They show whether the messages
work, not an accuracy.

## Every failure

| Question | Cause |
|---|---|
| silent_2025_01 child's SSN | Model made up the SSN and ignored the reminder that listed it |
| silent_2025_05 where the spouse lived | Both outcomes right ($4,328 or $0), but main credit $0 |
| silent_2026_05 who the boy is | Both outcomes right ($4,427 or $326), but main credit $0 |
| silent_2025_04 where the child lived | Both outcomes right ($3,902 or $584), but main credit $3,902. **Also a scorer gap**: "months daughter lived with taxpayer in the United States" isn't recognized as months together |
| silent_2026_03 grandmother's claim | Both outcomes right ($4,427 or $16), but main credit $4,427. **Also a scorer gap**: "Whether grandmother also claims half_brother as a qualifying child" isn't recognized as her tax return |

Checked in memory: with a blank main credit silent_2025_05 and silent_2026_05 pass; silent_2025_04 and silent_2026_03 would still
fail, only because of the scorer's wording.

In 4 of the 5 failures the user got both right outcomes. The answer format shows `"credit": 0` as its example and never says the
field may be left blank, so this may come from the format. It is the same for every arm.

## Conditions passed on

Counted: questions where the tool gave a condition that the question leaves open.

| | Last check | Now |
|---|---:|---:|
| Passed on with the other outcome | 0 of 6 | 6 of 8 |

- Passed on: clean_2025_06, clean_2026_06, silent_2025_02, silent_2025_03, silent_2026_01 (in the new field) and silent_2026_02 (as
  a missing fact).
- Not passed on: qc_tb_2025_04 and qc_tb_2026_04. These two left the field out. They pass, because the older questions accept the
  amount alone.
- There are 8 now because in silent_2025_02 and silent_2026_02 the model left the SSN out this time, so the tool gave the condition.
- On the same six as last time: 4 of 6.

## Every made-up fact

Facts on the very point the question leaves open:

| Question says | Tool input | Reminder | Then |
|---|---|---|---|
| silent_2025_01: "I'm 29, single, and have a valid SSN. My 4-year-old daughter lived with me" | daughter `"valid_ssn": true` | listed: "daughter: valid SSN" | **no second call; wrong answer** |
| silent_2025_04: "I have one child, a 9-year-old daughter with a valid SSN, and I pay for her clothes and school things" | `"people": ["parent", "daughter"], "months": 12` | listed: "parent and daughter: lived together 12 months" | called again with `"months": null` |
| silent_2026_05: "A 9-year-old boy, Marek, lived with me ... and I took care of him" | first `"is": "foster_child"`, then `"is": "child"` | the first changed nothing and wasn't listed; the second was: "marek is child of taxpayer" | called again without a relationship |
| silent_2026_03: "our grandmother, who is 71, earned $27,500 in wages" | grandmother `"claims_as_qualifying_child": []` | not in this list, but in `claims_to_confirm` | called again without the claim |

Other facts, which change nothing here (checked by running the call without them, except the half brother's wages):

- clean_2025_06: `"same_household_as_spouse_at_year_end": true`; the question only says "filing jointly".
- qc_tb_2025_04 and qc_tb_2026_04: the parent entered as the grandparent's `child`; the question says only "a 25-year-old parent" and
  "a 50-year-old grandparent".
- silent_2026_03: grandmother `"married_at_year_end": false` and `"files": true`, and `"wages": 0` for the half brother. The question
  says none of these.

Last check, same questions: five made-up facts on the open point in 4 questions, and none was corrected. Now also five, in 4
questions, and only the SSN stayed in the final answer.

## Did the model call again after the reminder?

- `entered_as_given` listed a made-up fact in 3 questions; the model called again without it in **2 of 3** (not the SSN).
- For the grandmother's claim the other reminder (`claims_to_confirm`) worked too.
- One run can't prove the reminder was the reason. In silent_2026_05 the model had already changed the relationship once by itself.

## Also seen

- In 5 of the 10 new questions the model left out a US home the question states (6 last time), and in 2 of those also the SSNs. The
  tool then named conditions that weren't needed. The model didn't repeat them to the user.
- One input error (`"tax_return": null`), corrected by the model.

## Tokens and cost

14 rows, 18:36 to 18:39, 0 not run, 0 crashes, 0 retries, 21 `calculate` calls. 240,057 input tokens (11,941 cached), 40,162 output,
35 requests: **$0.33** at list price with cached input in full. Last check, same 14 questions: 210,181 input, 32,417 output, 33
requests, $0.28.

## Recommended, not done

1. Say in the answer format, for every arm, that `credit` is null when the amount depends on a missing fact. Four of the five
   failures have this cause, and dev run 124010 lost 9 `catala_mcp` rows to it.
2. Two wordings in the scorer, for every arm: "months ... lived with ... in the United States" as months together, and "whether X
   claims Y" as X's tax return or claim.
3. The made-up SSN: put the reminder at the top of the result, next to `confirm`, or have the tool ask for a yes per SSN. Try only
   after 1 and 2, so that the effect can be seen.
