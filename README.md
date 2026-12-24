# Catala Law Library

US tax rules written as code that an AI app can call, so the AI doesn't have to work out a tax credit from memory. The rules
are written in [Catala](https://github.com/CatalaLang/catala), a programming language made for law. Every answer names the
law it rests on, the tax year and the version of the rules.

**This is not tax or legal advice.** It is a calculation from the facts it is given. The facts may be wrong, incomplete or
invented by the AI that sent them. Check the result against IRS publications or with a tax professional before you file.

This is an independent project. It is **not affiliated with or endorsed by** the IRS, Anthropic, Google, PolicyEngine or the
Catala team.

## What it covers

- The federal earned income tax credit (EITC), tax years **2025 and 2026**.
- The rules underneath it: who is a qualifying child, who wins when several people claim the same child, and filing status,
  including head of household. These also work for 2024.
- Self-employment tax, as far as the credit needs it.
- Income from wages, self-employment, unemployment, interest and dividends.
- Pensions and annuities, by their taxable part. If only the total is known, the tool asks for the taxable part and
  gives the lowest and highest possible credit, never a single amount. It also asks whether the pension is disability pay from
  before the employer's minimum retirement age, because that counts as earned income.
- Gambling winnings, in full. Losses are never subtracted, because they don't reduce the income the credit looks at.

When a missing fact would change the answer, the tool names the fact and gives the outcome for each case.

## What it doesn't cover

- Any other income, such as Social Security, IRA withdrawals, capital gains, alimony or rent. The tool refuses and says why.
- Any other credit, tax or benefit, and all state and local taxes.
- Other tax years.
- Business losses, the optional methods for self-employment tax, and special rules for clergy and church employees.
- Three or more people claiming the same child.
- A scholarship as part of a child's support, and agreements where several people share the support of a relative.

## Install

Tried only on Linux (Debian 13) with Python 3.13 and opam 2.3. You need git, a C compiler, `make`, Python with `venv` (on Debian:
`python3-venv`) and [opam](https://opam.ocaml.org/doc/Install.html).

1. Install Catala. This takes about 5 minutes and 1.2 GB:

   ```
   opam init
   opam install -y catala.1.3.2
   eval $(opam env)
   ```

   `opam init` asks how to set up your shell; press Enter to accept, or answer 5 to leave your shell's settings alone. Without
   `-y`, the second command asks for a `y` and installs nothing if you only press Enter. opam may also ask to install system
   packages (`libgmp-dev`, `ninja-build` and `pkg-config` on Debian).

2. Get the code and install the server's packages in their own environment:

   ```
   git clone https://github.com/vvaldo1/catala-law-library catala_law_library
   cd catala_law_library
   python3 -m venv .venv-mcp
   .venv-mcp/bin/python -m pip install -r mcp_server/requirements.lock
   ```

3. Check that it runs:

   ```
   python3 -m unittest tests.official.test_pub501_2025
   ```

   This should end with `OK`. If it says `catala_runtime not found`, step 1 didn't finish, or Catala is in an opam switch not
   called `default`: then run `eval $(opam env)` in that switch and try again.

   To check the server too:

   ```
   .venv-mcp/bin/python -m tests.tools.mcp_integration_check
   ```

   This should print a line that contains `OK for our server`. The PolicyEngine server it skips is needed only to repeat our
   comparison.

4. Try an example without an AI app:

   ```
   python3 -m scripts.example
   ```

   This asks the example question [below](#connect-it-to-an-ai-app) and should print `Credit: $576`.

The whole test suite is `python3 -m unittest` (about two minutes). It should end with
`OK (expected failures=12)`: nine examples for years this library doesn't cover, and three
[suspected errors in IRS examples](#suspected-errors-in-irs-examples).

## Connect it to an AI app

The server runs on your own computer and speaks MCP, the protocol many AI apps use to call tools. Your AI app still sends your
questions, and the tool's answers, to its own provider.

In Claude Code, with `/path/to/catala_law_library` replaced by the real folder (`--scope user` makes the tools available in every
folder; without it, only in the folder where you run the command):

```
claude mcp add --scope user catala-law -e PYTHONPATH=/path/to/catala_law_library -- /path/to/catala_law_library/.venv-mcp/bin/python -m mcp_server.server
```

In apps with a JSON settings file, such as Claude Desktop:

```json
{
  "mcpServers": {
    "catala-law": {
      "command": "/path/to/catala_law_library/.venv-mcp/bin/python",
      "args": ["-m", "mcp_server.server"],
      "env": {"PYTHONPATH": "/path/to/catala_law_library"}
    }
  }
}
```

If Catala isn't in opam's `default` switch, also set `OPAM_SWITCH_PREFIX` to that switch's folder.

The app then has three tools: `coverage` (what is covered), `required_facts` (what to ask the user) and `calculate`. A question
to try: *"I'm 30, single, with a valid SSN. I lived in the US all of 2025, have no children, nobody can claim me, and earned
$7,500 in wages. What is my earned income credit for 2025?"* The answer should be $576.

## Report an error

Please open an issue at [github.com/vvaldo1/catala-law-library/issues](https://github.com/vvaldo1/catala-law-library/issues).
**Issues are public: don't post real tax or personal details**, such as names, Social Security numbers, tax forms or your real
income. Make up an example that shows the same problem.

What helps: the tax year, the made-up facts, the answer you got, the answer you expected, and the IRS page or law that says so.

## How well does it work?

**In one test of 42 questions, an AI using this tool gave the exact IRS amount far more often than the same AI alone or with a
PolicyEngine tool. When a difference of up to $10 is accepted, there is no clear lead over PolicyEngine.**

That result belongs to one older version, git tag `eval-heldout-2026-12-22`. **The current version has no accuracy claim**: the
tool and the answer format changed after the test, and they have not been tested on new questions.

The test: 52 written questions, each answered by the same model (gemini-3.6-flash) in three ways. 42 are inside what this
library covers; 10 are outside it, mostly because of the kind of income. An answer counts only if everything graded in it is right: the amount, and
where asked, who may claim the child or which fact is missing.

| Correct, of 42 | AI alone | AI + this library | AI + PolicyEngine |
|---|---:|---:|---:|
| Exact IRS amount | 9 (21.4%) | **37 (88.1%)** | 14 (33.3%) |
| Within $10 | 19 (45.2%) | 37 (88.1%) | 33 (78.6%) |

The official result, and next to it a later check: the same stored answers graded again with today's grading rules. The check is
for information and doesn't replace the official result.

| Lead of this library, in percentage points (95% interval) | Official: 37 of 42 | Check: 36 of 42 |
|---|---|---|
| Exact, over AI alone | +66.7 (+52.4 to +81.0) | +64.3 (+50.0 to +78.6) |
| Within $10, over AI alone | +42.9 (+28.6 to +57.1) | +40.5 (+26.2 to +54.8) |
| Exact, over PolicyEngine | +54.8 (+40.5 to +69.0) | +52.4 (+38.1 to +66.7) |
| Within $10, over PolicyEngine | +9.5 (+2.4 to +19.0) | **+7.1 (-2.4 to +16.7): no clear lead** |

Most of the exact lead over PolicyEngine is rounding. The IRS sets the credit from a printed table with $50 steps, and this
library follows the table. PolicyEngine uses the formula behind it, which usually lands within a few dollars.

What you should know about this result:

- **The pass rule was changed on 2026-12-22**, after seeing results on practice questions and before the test was run. The old
  rule also asked for a lead of at least 10 points, with the interval above zero, over PolicyEngine within $10. It could not
  be met if PolicyEngine scored above 90%. The practice run of commit 1929609 would have failed the old rule.
- **The test result would also have failed the old rule**: the lead was 9.5 points and 10 were needed. The other three
  comparisons meet both rules.
- **It is a single run instead of the planned three**, decided because of cost before the test was run. The intervals cover the choice of
  questions, not how much a model's answers vary from run to run. No run was added after seeing the result.
- **It applies to one version only** (commit e67d6b3, the tag above) and to one model.
- **You can't check independently when the rules were frozen.** The questions, the grading and the pass rule were fixed before the
  test was run, but the full history that shows this is private. For the order of events you have only our word; see
  [About the history](#about-the-history).
- **The questions have since been read** to find out why answers failed. They can't be used as an unseen test again, so a new
  claim needs new questions.
- One more question was taken out before the test, because the IRS publication and the statute seem to disagree on its answer.
- The questions, the grading and the PolicyEngine tool in this test were all made in this project, largely by AI models. The
  PolicyEngine tool is a thin wrapper of ours, not a PolicyEngine product.
- **The 10 questions outside coverage** were graded separately: 2 right for AI alone, 10 with this library, 3 with PolicyEngine;
  within $10: 5, 10 and 10. The 10 of 10 is not a success of the tool. In only 2 did the AI refuse. In 8 it gave the
  right amount for income the tool doesn't cover, in 7 of them after the tool had refused, by relabelling the income or
  leaving it out, without telling the user.
- All 5 questions this library got wrong had a missing fact. The AI alone and with PolicyEngine failed the same five.

**The next test, with new questions, is in preparation, and this time you can check the order.** The rules of the test are published in
[`eval/FROZEN.md`](eval/FROZEN.md) before any question exists, and the SHA-256 of the question file is added there before the first of its three
runs. The questions stay unpublished until all three runs are finished. Then they are published too, and anyone can compare them with the hash.
This shows that rules and questions weren't changed after a result. It can't show that nobody tried the questions in private before.

Every row and the failure analysis are in [`eval/results/heldout_run/`](eval/results/heldout_run/). The grading rules and their
changes are in [`eval/FROZEN.md`](eval/FROZEN.md).

## Known limitations

- **AI models sometimes invent facts** you didn't give, such as a valid SSN, an age or the cost of a home. The tool lists the
  entered facts that decide the answer and asks for a check, but it can't tell an invented fact from a real one. In a small
  check of 14 questions ([report](docs/PAID_RECHECK_2026-12-22.md)) this happened in 4, and one invented fact stayed in the final
  answer. An [earlier check](docs/PAID_CHECK_2026-12-22.md) led to the reminder the tool gives now.
- **AI models sometimes drop a condition.** The tool may say "$4,328 if the child has a valid SSN, $419 if not", and the AI
  may pass on only the first amount. In the same check this happened in 2 of 8 answers.
- **The tool can't notice income entered under the wrong name.** It now tells the AI not to do this, but can't stop it.
- Facts you leave out may be taken as met, for example that you are a US citizen or that you kept up the home. The answer lists
  them under `assumed`.
- Decisions that belong to an agency, such as whether someone is disabled, are taken as given.
- **Some readings of the law are ours.** No official source we use settles them, and they can change an answer:
  - Ages follow the IRS rule that a person reaches an age the day before the birthday. The IRS states it in Publication 501 and the
    Form 1040 instructions, not the statute.
  - On a joint return, a ban on claiming the credit, or the duty to file Form 8862, counts for the return when either spouse has it.
  - A nonresident alien spouse on a joint return is taken to have chosen to be treated as a US resident (26 U.S.C. § 6013(g)).
- The table rule was fitted to the IRS tables for 2024 to 2026, where it matches every cell. The IRS doesn't publish the rule, so
  2027 will be its first real test.

So: give the AI all the facts yourself, and read what it says it assumed.

## Changing the rules

The law code is in the `.catala_en` files under `laws/federal/`. The Python in `generated/` is compiled from them:

```
eval $(opam env)
catala python --no-stdlib laws/federal/eitc/eitc.catala_en -o laws/federal/eitc/generated/eitc.py
catala python --no-stdlib laws/federal/definitions/definitions.catala_en -o laws/federal/definitions/generated/definitions.py
catala python --no-stdlib laws/federal/payroll/payroll.catala_en -o laws/federal/payroll/generated/payroll.py
```

The warnings about unused variables and fields are expected. Run the tests afterwards.

## How the rules are checked

- Every cell of the IRS EITC tables for 2025 and 2026 (22,248 checks), all matching.
- The worked examples in IRS Publications 501 and 596, apart from the three below.
- 777 cases at the edges of the rules, such as $1 above and below each limit.
- A comparison with PolicyEngine, where every difference is labeled. IRS sources decide what is right, not PolicyEngine.

Mistakes we made ourselves while building this, recorded up to December 20, 2026, are in [`docs/INCIDENTS.md`](docs/INCIDENTS.md). The
most serious one: early law code recognized the test examples instead of applying the law. It was rewritten, and a test now
guards against it.

### Suspected errors in IRS examples

Three examples in IRS Publication 596 seem to use an income limit from an earlier year. We call them *suspected* errors: the IRS
has not confirmed them. The tests keep the IRS's stated answer and are marked as expected failures. If one ever starts to pass, the test suite fails, so
we notice.

| Example | It says | The IRS's own limit and table for that year say |
|---|---|---|
| Pub. 596 (2025), p. 15, Example 6 | $50,000 of earnings is too much for the credit with one child | limit $50,434; the table gives $65 |
| Pub. 596 (2026), p. 15, Example 6 | the same $50,000 | limit $51,593; the table gives $251 |
| Pub. 596 (2026), p. 15, Example 7 | $50,000 of earnings and $50,500 of income are too much | limit $51,593; the table gives $171 |

## About the history

The project was developed in a private repository, and its full history stays private. This public copy starts with two commits:
the version used in the test, tagged `eval-heldout-2026-12-22`, and the current version. The tagged version differs from the code
that ran only in privacy and license fixes: private working papers and local folder names were taken out, and copies of the law
from Cornell's website were replaced by official ones with the same words. The whole test suite at the tag still reports the three
suspected IRS errors as failures.

Two result files of early practice runs with Claude are left out of both commits, because they contain or contained session and
message ids: one with 30 calls that all failed, one with 3 answers. No number in this README comes from them.

`eval/FROZEN.md` at the tag still lists the original
hashes of the questions, the grading and the tools, and they match the files at the tag.

**What you can't check yourself:** that these hashes were written down before the test was run. That order is recorded only in the
private history.

Because of this, **commit hashes in the documents can't be looked up here**, for example `e67d6b3` (the version that was tested) or
`1929609` (a practice run). Some files also name papers that aren't published, such as `PROGRESS.md`, `ACTIVITY_LOG.md`
and `docs/PLAN.pdf`.

## How it was built

Most of the code, tests and documents were written by AI coding agents (Claude Code and Google's Gemini), directed by vvaldo1,
who made the project decisions. That is why the rules are checked against official IRS tables and examples rather than trusted
as written. No tax professional has reviewed them.

## License

[AGPL-3.0-or-later](LICENSE)
