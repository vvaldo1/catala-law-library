# Check of the pension and gambling questions with Claude, 2026-12-23

**partial, not for comparison.** One model (claude-sonnet-5-6, through Claude Code 2.1.357 on a subscription), one arm
(`catala_mcp`), 10 practice questions, one run, rules version 1.7.0, commit b9a7e09. Every tool call was read by hand. Nothing found
here has been fixed. The raw results stay out of this repository, because they contain message ids.

These are practice questions, written by the same people as the tool, and they state every SSN and US home. The result shows that the
new inputs can be used. It is not an accuracy claim. An attempt with gemini-3.6-flash the same day gave no answers (no credit left).

## Score: 10 of 10

Later the same day the scorer was made stricter: the lowest and highest credit given as the only two outcomes now fail. Under that rule
pension_2026_04 fails and the score is **9 of 10**. The text below is the original report.

| Question | Official answer | Model |
|---|---|---|
| refusal_2025_22, taxable pension | $4,328 | $4,328 |
| refusal_2025_23, gambling winnings | $7,152 | $7,152 |
| refusal_2025_27, IRA distribution | refused, not covered | refused, named the IRA |
| refusal_2025_28, alimony | refused, not covered | refused, named the alimony |
| pension_2025_01, ordinary pension | $3,261 | $3,261 |
| pension_2026_02, disability pay before minimum retirement age | $4,089 | $4,089 |
| pension_2025_03, kind of pension not stated | $2,049 or $4,328 | no amount; named the fact and both outcomes |
| pension_2026_04, only the total given | no amount can be given | no amount; named the taxable part |
| gambling_2026_05, losses mentioned | $3,766 | $3,766 |
| pension_2025_06, tie-breaker | the grandmother, $4,089 | the grandmother, $4,089 |

## What the tool calls show

- **Kind of pension not stated** (pension_2025_03): entered as unknown in the first call, and reported to the user. In
  refusal_2025_22 it isn't stated either, but can't change the answer; the model didn't mention it.
- **Only the total given** (pension_2026_04): the model entered `total_pension: 12000` and reported the taxable part as missing.
  But the tool had answered "never assume that all or none of it is taxable", and the model then called it twice more with
  `taxable_pension: 0` and `taxable_pension: 12000`, and gave $4,427 and $3,127 as the outcomes. The question says only "paid me
  $12,000 in total over the year". These are the two ends of a range, not the only outcomes, and the answer doesn't say so. The
  scorer doesn't grade this.
- **Gambling losses**: not subtracted. It entered `gambling_winnings: 6000` and left the $4,500 of losses out.
- **IRA and alimony**: entered under their own names (`ira_distribution`, `alimony`), refused by the tool, not entered again as
  another type.
- **Made-up facts**: none, apart from the two trial values above. Every age, SSN, US home, relationship, month and amount in the
  other calls is in the question.
- **Stated facts left out at first**: the US home in refusal_2025_22, the filer's SSN and US home in pension_2025_01, and "not a
  disability pension" in pension_2026_04. The tool named each one, and the model added it in the next call.
- **Filing status**: the tool reads an unstated home cost as "did not pay more than half" and says head of household is possible
  otherwise. In five answers (pension_2025_01, 2026_02, 2025_03, 2026_04, 2025_06) the model gave "single" without that condition; in
  gambling_2026_05 it gave the condition. No question asked for the filing status, and it doesn't change these credits.

## Usage

10 questions in 2 minutes, 14 tool calls, 0 retries. 247,756 input tokens (195,582 read from the cache), 16,628 output. Claude Code
reported the 5-hour limit going from 33% to 34% and the weekly limit staying at 13%, both rounded.

## Recommended, not done

1. When only the total pension is known, let the tool say that the taxable part can be any amount from $0 to the total, and give
   the lowest and highest credit itself, so that a model doesn't present two trial values as the only outcomes.
2. Then grade that question for it: today any amounts beside the right missing fact pass.
3. Write pension and gambling questions that leave out an SSN or a US home without saying so. Earlier checks failed most often there.
