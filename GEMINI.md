# Catala Law Library

Open-source US laws written in Catala, checked against official sources, compared with PolicyEngine, and served to AIs through an MCP server.

## This folder is public
- This is the only working copy, and it is public on GitHub. Everything committed here can be read by anyone, for good.
- Never commit keys, private email addresses, home-folder paths or session IDs (also no message, request or tool-call IDs). Read the staged changes for them before every commit.
- Commit only with the GitHub no-reply address (`git config user.email`).
- PROGRESS.md, ACTIVITY_LOG.md and archive/ stay on the user's computer. Git ignores them; never force-add them.
- The old private repository is an archive: read from it, never change it. PROGRESS.md says where it is.
- Never rewrite published commits or the tag `eval-heldout-2026-12-22`.

## How to work
- Work alone. Do not spawn subagents.
- At the start of each session: read this file, PROGRESS.md, and the carry-over and last entries of ACTIVITY_LOG.md. Run `python3 scripts/activitylog.py check`.
- Read files only when you need them. Don't load the whole repo.
- Tests first: write the failing test, then the code.
- Commit after every finished step, with a message that says what changed and why.
- Tell me before installing anything, deleting anything, running a model, or pushing to GitHub.
- When I give a decision or an instruction, record it in the activity log before acting on it.
- CLAUDE.md and GEMINI.md are identical. Change both together.

## Activity log
- Write an entry through scripts/activitylog.py after every finished step. Never type a time by hand.
- Each entry: What, Files, Commands, Result, Decision, Next.
- Record exact numbers, commands and test results. Say plainly when something failed or was a mistake.
- Archive when the check says it's due (24 hours or 300 lines), and fill in the carry-over.
- PROGRESS.md is the short summary: current state, open problems, next steps, no history. Update it at the end of each session.

## Tests prove the law code
- Tests reach the law only through its public entry points (e.g. evaluate_definitions(household, tax_year)); a test builds the input, calls, and compares outputs.
- Shipped code (laws/, mcp_server/) never names a test example, reads a fixture, imports a test framework, or branches on which test runs. tests/tools/test_no_test_logic_in_shipped_code.py enforces this; it must pass.
- Fixtures state facts as the official source gives them. Any age, amount or date the source doesn't state is marked "constructed" in the fixture.
- An expected value is the official source's conclusion, never a value copied from our own output.
- The whole suite is `python3 -m unittest`. It ends with OK and 12 expected failures: 9 for years not covered, 3 suspected errors in IRS examples.

## Layout
- laws/federal/ : Catala code and the Python compiled from it (definitions/, eitc/, payroll/). Later programs get their own folder.
- laws/states/ : not there yet; one folder per state, written as its own law, using federal values only where it refers to them
- lawtext/ : official statute, regulation and IRS texts pulled by script, each with its URL and date
- tests/official/ : IRS tables and IRS worked examples (the standard)
- tests/boundary/ : cases at every threshold and cutoff
- tests/policyengine/ : comparison runs, pinned version, test-only
- tests/tools/ : tests of the server, the evaluation and the scripts
- eval/ : plain-language scenarios with known answers, the runner and the scorer
- mcp_server/ : the MCP server and tools AI models call, Python
- docs/ : published reports

## Scope and order
- Release 1, published: federal EITC, qualifying child with tie-breakers, filing status including head of household, tax years 2025 and 2026. Income limited to wages, self-employment, unemployment, interest, dividends, taxable pensions and gambling winnings; anything else is refused with a reason.
- Next: a new held-out set, then Release 2.
- Release 2: tax core, CTC, payroll taxes; tax years 2023 and 2024 join. Release 3: one complete state without income tax.
- Every amount and rule carries its effective dates. Every answer names its period and rules version.

## Evaluation
- The held-out result belongs only to tag `eval-heldout-2026-12-22`. The current version has no accuracy claim; a new claim needs a new held-out set.
- The old held-out set (eval/scenarios/heldout/) has been read, so it counts as practice questions now. It may be read, but never changed: it is the evidence for the published result, and its hash is in eval/FROZEN.md.
- No session opens `eval/scenarios/heldout_2/` unless its task is to write, check or run that set. That includes reading, searching and diffing it, and the raw runs in `archive/heldout_2_runs/`, until all 3 runs are finished. The same holds for any later held-out set.
- The session that writes the set reads what `eval/scenarios/HELDOUT_2_SPEC.md` lists, instead of PROGRESS.md and the activity log.
- Changing a frozen input (scorer, prompts, tool descriptions, input schemas) needs my decision, the reason and the new hash in eval/FROZEN.md. The full disclosures there go with any published result.

## Rules
- Official sources decide what is correct: IRS tables, IRS worked examples and, once SNAP is added, USDA case reviews. PolicyEngine is a comparison only.
- Never import PolicyEngine in shipped code. Record the PolicyEngine version in every stored comparison.
- Label every PolicyEngine disagreement: IRS table rounding, PolicyEngine simplification, PolicyEngine bug, or our bug.
- Test cases at every threshold, phase-in end, phase-out start and end, age cutoff and limit, $1 on each side; report boundary agreement separately.
- Statute text comes from the source-pulling script; never type statute text by hand.
- Cite the statute section next to every rule. No comments except citations and anything truly non-obvious.
- Every number in the law code names its source.
- Never change a test to make a failure go away.
- Unsupported situations are refused with the reason, never guessed.
- Mark anything unverified as "check" in PROGRESS.md.
- License: AGPL-3.0-or-later for the whole project.
- Write the simplest code that works: standard library and existing code first, no new abstractions unless needed.
