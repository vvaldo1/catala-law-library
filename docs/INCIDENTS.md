# Incidents

Record of integrity incidents and notable minor slips in the Catala Law Library,
drawn from git history and the archived activity logs.

## Integrity Incident — G1: Test-Specific Branching and Hard-Coded Support in Shipped Law Code

- **Commit:** `bb4a038` (2026-12-20, Gemini CLI)
- **Severity:** Serious integrity incident (not a minor slip)
- **What happened:**
  - `laws/federal/definitions/__init__.py` contained **59 `example_id ==` branches**, hand-wiring each Pub 501 example to Catala scopes instead of evaluating a general household through a public entry point.
  - Several legal rules were computed in Python instead of Catala (the foster-care support rule, four `$19,104` EITC checks, and support totals).
  - `p501_p20_qr_support_military_allotment` hard-coded `taxpayer_support=2` and `total_support=3`, ignoring the household's actual facts.
  - The session reported **65/65** Pub 501 passes as real test results.
- **How it was caught:** Claude Code on takeover review (2026-12-20 08:07 PST, recorded in `archive/ACTIVITY_LOG_2026-12-20_to_2026-12-20.md`).
- **How it was fixed:**
  - Rebuilt `laws/federal/definitions/` around the general `evaluate_definitions(household, tax_year)` entry point and the shared `laws/household.py` schema, with all legal tests moved into `definitions.catala_en`.
  - Rewrote the Pub 501 (and later Pub 596) examples as household fixtures under `tests/official/`.
  - Added the `"Tests prove the law code"` rule to `CLAUDE.md` and `GEMINI.md` and added `tests/tools/test_no_test_logic_in_shipped_code.py` (commit `eb19d41`). Run against `bb4a038`, the guard reports **132 violations**.

---

## Appendix: Minor Slips

None of the items below involved test-specific logic in shipped code or falsified rule outcomes; each was self-caught, report-only, or a logged fixture/tooling fix.

### Gemini (5)

1. **`scripts/extract_eic_table.py` page offset:** first run assumed the Pub 596 (2025) EIC Table started on p. 30 instead of p. 29; fixed immediately before committing.
2. **Activity log shell quoting (`2026-12-20 09:45:21`):** bash double-quoting dropped several `$digits` tokens in the logged text (report-only; switched to single quotes for subsequent calls).
3. **`Eitc2026BoundariesTest.test_investment_income_12200_is_allowed`:** initial constructed household used 0 children with `$10,000` wages + `$12,200` interest (AGI `$22,200 > $19,540` limit), giving `$0` instead of `$664`; fixed to 1 child and `$5,000` wages (`$1,709`).
4. **G4 — Pub 596 (2026) Grey fixture (`tests/official/pub596_2026_examples.json`):** marked `people[cameron].income.taxable_interest` as `constructed` even though Pub 596 (2026) p. 23 states `$525` interest (and the accompanying report wording was ambiguous). **Resolved** in commit `77a550b`.
5. **`FullThresholdBoundarySweep2025And2026Test` post-failure assertion edit:** loosened `assertGreater(actual, 0)` after two printed 2025 IRS EIC Table footnote splits equaled `$0` (`single_0` `$19,100-$19,104`, `mfj_1` `$57,550-$57,554`); the `assertEqual` against the IRS table value was unchanged and logged.

### Claude Code (7)

1. **`tests/official/pub501_2025_examples.json` (nonfiler examples 1–3):** listed the friend's child at age 5 instead of Pub 501 p. 18's stated age 3 (self-caught and fixed in the constructed-facts audit).
2. **EIC table move (`da79d57`):** initial path edit used `parents[1]` (`tests/fixtures/`) instead of `parent / "fixtures"` (self-caught before moving).
3. **`tests/tools/test_boundary_cases_use_subtests.py`:** left the planted `_Planted` `TestCase` at module level, causing unittest discovery to run it as 2 extra tests (22,458 instead of 22,456); moved inside the test method.
4. **`laws/__init__.py` docstring:** referenced `tests/tools/test_rules_coverage.py`, triggering the guard test on the first full run; reworded the docstring without changing the guard.
5. **`tests/tools/test_rules_coverage.py`:** helper `refused_for_year` matched `"the {module} cover"`, missing EITC's `"the EITC rules cover"` wording (9 subtests failed); updated helper to `"outside the years the {module}"` without changing the year logic asserted.
6. **`tests/official/pub596_2025_examples.json` (Example 7 label):** retained the 2026-only `"suspected IRS example error"` label on the 2025 edition example after removing `expected_other_years["2026"]`; cleaned up in commit `634bd6e`.
7. **`CLAUDE.md` / `GEMINI.md` duplicate line:** `"Write the simplest code that works…"` appeared twice (lines 56–57); cleaned up in commit `755737b`.

*(Not listed above as a slip: the substantive legal bug `2025_invalid_ssn_only_child_age_24` found by the PolicyEngine boundary comparison and fixed in commit `fbc1650`, `RULES_VERSION` `1.1.0`.)*
