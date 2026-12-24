# Second check of the pension and gambling questions with Claude, 2026-12-23

**partial, not for comparison.** One model (claude-sonnet-5-6, through Claude Code 2.1.357 on a subscription), one arm
(`catala_mcp`), 8 practice questions, one run, rules version 1.8.0, commit fe5ef57. Every tool call and answer was read by hand.
Nothing found here has been fixed. The raw results stay out of this repository, because they contain message ids.

Six questions are new. Each has pension or gambling income and leaves out one SSN or US home without saying so. The other two are
from the first check. These are practice questions, written by the same people as the tool. This is not an accuracy claim.

## Score: 7 of 8

Later the same day the scorer was changed to ignore dollar amounts when it matches a missing fact. Under that rule pension_2026_04 passes and
the score is **8 of 8**. The text below is the original report.

| Question | Official answer | Model | Scorer |
|---|---|---|---|
| omitted_2025_01, son's SSN; pension | $3,948; $0 without the SSN | the same, both given | pass |
| omitted_2025_02, spouse's SSN; disability pay | $3,749; $0 without | the same, both given | pass |
| omitted_2025_03, US home; gambling | $6,399; $0 without | the same, both given | pass |
| omitted_2026_04, US home; disability pay | $637; $0 without | the same, both given | pass |
| omitted_2026_05, one child's SSN; gambling losses | $6,877; $4,094 without | the same, both given | pass |
| omitted_2026_06, grandchild's SSN; pension decides the tie-breaker | the grandparent, $3,878; $0 without | the same, both given | pass |
| pension_2025_03, kind of pension not stated | $2,049 or $4,328 | no amount; both outcomes and the question to ask | pass |
| pension_2026_04, only the total given | between $3,127 and $4,427 | "between $3,127 and $4,427", anywhere between if part is taxable | **fail** |

## The failure is the scorer's

The answer to pension_2026_04 is right by the rule of 2026-12-23: it names the missing taxable part and gives the correct range as a
range. The scorer didn't recognize the fact, because the model wrote it as "taxable_pension (taxable part of the $12,000 pension, $0 to
$12,000; ...)". The scorer compares such words with the tool's field descriptions, and the "$0" made it read disability pay instead. The
same fact without "$0 to $12,000" passes. The tool's own sentence says "anything from $0 to $12,000", so other models will likely write
it too. The score stays at 7 of 8. Read by hand, all 8 answers are right.

## What the answers show

- **Conditions**: all six reached the user in plain words with both amounts, five of them at the very top. In omitted_2026_04
  the whole answer was JSON, and the condition is in its explanation, so a person would have to read JSON to find it.
- **Range**: reached the user. In the first check the model had tried $0 and $12,000 itself and gave two amounts as the only outcomes. This
  time it made one call and passed the range on. It also listed the two ends, with the sentence that a partly taxable pension can give any
  amount in between.
- **Made-up facts**: none in the 9 tool calls. Every age, amount, SSN, US home and relationship entered is in the question.
- **Stated facts left out of a call**: the SSNs and US homes in pension_2026_04, some US homes in five others. The model didn't pass
  on the tool's sentence about them, which is right, because the question states them. In omitted_2026_06 it added the US homes in a
  second call.
- **One wrong sentence**: in omitted_2025_01 the model says that at 58 the filer "couldn't claim the credit without a qualifying child if
  the age limit for that claim applied". The age limit is 25 to 64 (26 U.S.C. § 32(c)(1)(A)(ii)(II)), so 58 meets it. The amount isn't
  affected. The scorer doesn't grade it.
- **Filing status**: where head of household is possible, the model said so in every answer.

## Usage

8 questions in 1 minute 40 seconds, 9 tool calls, 0 retries. 182,974 input tokens (148,681 read from the cache), 13,743 output. Claude
Code reported the 5-hour limit going from 2% to 3% and the weekly limit staying at 14%, both rounded.

## Recommended, not done

1. Let the scorer ignore dollar amounts when it matches a missing fact to a field, with this answer as a test, and re-score the stored rows.
2. Let the scorer also accept range words in the text around the JSON. Today it reads only the JSON, so an answer that says "between" in its
   text but gives two bare amounts in the JSON would fail.
3. Give the JSON format a field for a range (a change to the frozen prompt), so that a model doesn't have to describe it in the fact's name.
