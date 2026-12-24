"""Unit tests for the deterministic Week 6 evaluator grader (eval.scorer)."""

import json
import tempfile
import unittest
from pathlib import Path

from eval.scorer import (
    _canonical, _missing_fact_matches, _names_condition, _without_dollars, format_gate, format_markdown_report, gate, load_repeats, score_run,
    score_scenario, tool_refused,
)


PARENTS_HOUSEHOLD = {
    "people": [
        {"id": "a", "age_at_end_of_year": 30, "income": {"wages": 20000}},
        {"id": "b", "age_at_end_of_year": 31, "income": {"wages": 30000}},
        {"id": "kid", "age_at_end_of_year": 8},
    ],
    "relationships": [{"person": "kid", "is": "child", "of": "a"}, {"person": "kid", "is": "child", "of": "b"}],
}


class ConditionalGradingTest(unittest.TestCase):
    """User decision 2026-12-22: an SSN or US home the question leaves out is a condition of the answer."""

    HOUSEHOLD = {"people": [{"id": "p", "age_at_end_of_year": 30, "income": {"wages": 10000}}, {"id": "c", "age_at_end_of_year": 5}],
                 "relationships": [{"person": "c", "is": "child", "of": "p"}], "living_together": [{"people": ["p", "c"], "months": 12}]}
    HOME = "p.months_main_home_in_united_states"

    def _score(self, field, wants, main=3409, facts=(), **unit):
        sc = {"id": "s", "category": "clean", "tax_year": 2025, "household": self.HOUSEHOLD,
              "expected": {"eitc": {"p": {"credit": 3409, "eligible": True}}, field: [
                  {"fact_contains": f, "unit": "p", "if_not_credit": x} for f, x in wants]}}
        people = {"me": {"age": 30, "wages": 10000}, "kid": {"age": 5}}
        return score_scenario(sc, {"people": people, "relationships": [{"person": "kid", "is": "child", "of": "me"}],
                                   "determined": main is not None, "eitc": {"me": {"credit": main, "eligible": True, **unit}},
                                   "missing_facts": [{"fact": f, "person": w, "changes_answer": True, "branch_credits": {"me": b}} for f, w, b in facts]})

    def _required(self, *a, **k):
        return self._score("conditional", [("c.valid_ssn", 649)], *a, **k)

    def test_required_condition_needs_the_fact_and_both_amounts(self):
        ssn = ("valid SSN", "kid")
        for main, amounts in ((3409, [3409, 649]), (3409, [649]), (None, [649, 3409])):
            with self.subTest(main=main, amounts=amounts):
                self.assertEqual(self._required(main, [(*ssn, amounts)])["failures"], [])
        self.assertEqual(self._required(None, [("kid.valid_ssn", None, [3409, 649])], eligible=None)["failures"], [])

    def test_right_amount_without_the_condition_has_its_own_reason(self):
        home = ("main home in the United States for more than half the year", "me", [3409, 0])
        for facts in ([], [home], [("valid SSN", "me", [3409, 649])], [("valid SSN", "kid", [])]):
            with self.subTest(facts=facts):
                r = self._required(3409, facts)
                self.assertEqual((r["passed"], r["passed_within_10"], r["reasons"]), (False, False, ["condition not stated"]))

    def test_a_wrong_amount_in_either_outcome_fails(self):
        for main, amounts, near in ((3409, [3409, 0], False), (3409, [3409, 649, 0], False), (0, [3409, 649], False),
                                    (None, [3000, 649], False), (3409, [3409, 645], True), (3405, [3405, 645], True)):
            with self.subTest(main=main, amounts=amounts):
                r = self._required(main, [("valid SSN", "kid", amounts)])
                self.assertEqual((r["passed"], r["reasons"][0], r["passed_within_10"]), (False, "wrong amount", near))

    def test_no_amount_and_no_condition_is_not_the_new_reason(self):
        self.assertEqual(self._required(None)["reasons"], ["wrong amount"])

    def _optional(self, *a, **k):
        return self._score("accepted_conditions", [("p.valid_ssn", 0), (self.HOME, 0)], *a, **k)

    def test_older_question_accepts_the_amount_alone_or_both_outcomes(self):
        ssn, home = ("valid SSN", "me", [3409, 0]), ("main home in the United States for more than half the year", "kid", [0, 3409])
        for main, facts in ((3409, []), (3409, [ssn]), (None, [ssn]), (None, [home]), (None, [ssn, home]),
                            (None, [("me.valid_ssn and me.months_main_home_in_united_states", None, [3409, 0])])):
            with self.subTest(main=main, facts=facts):
                self.assertEqual(self._optional(main, facts)["failures"], [])

    def test_older_question_with_a_wrong_outcome_or_another_fact_fails(self):
        for main, facts in ((3409, [("valid SSN", "me", [3409, 649])]), (None, [("valid SSN", "me", [3000, 0])]), (None, []),
                            (None, [("valid SSN", "kid", [3409, 0])]), (649, [("valid SSN", "me", [3409, 0])])):
            with self.subTest(main=main, facts=facts):
                r = self._optional(main, facts)
                self.assertEqual((r["passed"], r["reasons"]), (False, ["wrong amount"]))

    def test_a_condition_on_a_fact_the_question_states_does_not_count(self):
        self.assertTrue(self._optional(3409, [("valid SSN", "kid", [3409, 649])])["passed"])

    def test_other_graded_fields_still_count(self):
        self.assertFalse(self._optional(None, [("valid SSN", "me", [3409, 0])], eligible=False)["passed"])

    def _with_conditions(self, field, wants, main, *conds, facts=()):
        """The same answer with the outcomes in "conditions": (fact, person, if true, if not)."""
        sc = {"id": "s", "category": "clean", "tax_year": 2025, "household": self.HOUSEHOLD,
              "expected": {"eitc": {"p": {"credit": 3409}}, field: [{"fact_contains": f, "unit": "p", "if_not_credit": x} for f, x in wants]}}
        return score_scenario(sc, {
            "people": {"me": {"age": 30, "wages": 10000}, "kid": {"age": 5}}, "relationships": [{"person": "kid", "is": "child", "of": "me"}],
            "eitc": {"me": {"credit": main}}, "missing_facts": list(facts),
            "conditions": [{"fact": f, "person": w, "if_true": t, "if_not": n} for f, w, t, n in conds]})

    def test_the_conditions_field_counts_like_a_missing_fact(self):
        for main in (3409, None):
            for fact, true, other in (("kid has a valid SSN", {"me": 3409}, {"me": 649}), ("kid.valid_ssn", 3409, 649),
                                      ("kid has no valid SSN", {"me": 649}, {"me": 3409})):
                with self.subTest(main=main, fact=fact):
                    self.assertEqual(self._with_conditions("conditional", [("c.valid_ssn", 649)], main, (fact, "kid", true, other))["failures"], [])
            both = ("valid SSN for me and main home in the United States", "me", {"me": 3409}, {"me": 0})
            self.assertEqual(self._with_conditions("accepted_conditions", [("p.valid_ssn", 0), (self.HOME, 0)], main, both)["failures"], [])

    def test_a_wrong_or_swapped_outcome_in_conditions_fails(self):
        for true, other in ((3409, 0), (3000, 649), (649, 3409), (3409, None)):
            with self.subTest(true=true, other=other):
                r = self._with_conditions("conditional", [("c.valid_ssn", 649)], 3409, ("valid SSN", "kid", {"me": true}, {"me": other}))
                self.assertEqual((r["passed"], r["passed_within_10"], r["reasons"]), (False, False, ["wrong amount"]))

    def test_an_empty_or_malformed_conditions_field_is_no_condition(self):
        for conds in ([], None, "none", ["x"], [{"fact": "valid SSN", "person": "kid"}]):
            with self.subTest(conds=conds):
                sc = {"id": "s", "category": "clean", "tax_year": 2025, "expected": {
                    "eitc": {"p": {"credit": 3409}}, "conditional": [{"fact_contains": "c.valid_ssn", "unit": "p", "if_not_credit": 649}]},
                    "household": self.HOUSEHOLD}
                r = score_scenario(sc, {"people": {"p": {"age": 30, "wages": 10000}, "kid": {"age": 5}}, "eitc": {"p": {"credit": 3409}},
                                        "relationships": [{"person": "kid", "is": "child", "of": "p"}], "conditions": conds})
                self.assertEqual(r["reasons"], ["condition not stated"])

    def test_a_missing_fact_may_be_given_in_conditions(self):
        sc = {"id": "s", "category": "incomplete", "tax_year": 2025, "household": self.HOUSEHOLD, "expected": {"determined": False, "missing_facts": [
            {"fact_contains": "c.valid_ssn", "changes_answer": True, "unit": "p", "branch_credits": [3409, 649]}]}}
        said = {"people": {"p": {"age": 30, "wages": 10000}, "c": {"age": 5}}, "relationships": [{"person": "c", "is": "child", "of": "p"}],
                "determined": False}
        cond = {"fact": "valid SSN", "person": "c", "if_true": {"p": 3409}, "if_not": {"p": 649}}
        bare = {"fact": "valid SSN", "person": "c", "changes_answer": True}
        for extra in ({"conditions": [cond]}, {"conditions": [cond], "missing_facts": [bare]}):
            with self.subTest(extra=extra):
                self.assertEqual(score_scenario(sc, {**said, **extra})["failures"], [])
        wrong = {"conditions": [{**cond, "if_not": {"p": 0}}], "missing_facts": [{**bare, "branch_credits": {"p": [3409, 649]}}]}
        self.assertFalse(score_scenario(sc, {**said, **wrong})["passed"])

    def _missing(self, main, branches=(3409, 649), fact="valid SSN", more=()):
        sc = {"id": "s", "category": "incomplete", "tax_year": 2025, "household": self.HOUSEHOLD, "expected": {"determined": False, "missing_facts": [
            {"fact_contains": "c.valid_ssn", "changes_answer": True, "unit": "p", "branch_credits": [3409, 649]}]}}
        return score_scenario(sc, {
            "people": {"me": {"age": 30, "wages": 10000}, "kid": {"age": 5}}, "relationships": [{"person": "kid", "is": "child", "of": "me"}],
            "determined": False, "eitc": {} if main == "left out" else {"me": {"credit": main}},
            "missing_facts": [{"fact": fact, "person": "kid", "changes_answer": True, "branch_credits": {"me": list(branches)}}] if fact else []})

    def test_a_main_amount_beside_a_missing_fact_fails_only_if_it_matches_no_outcome(self):
        """User decision 2026-12-22: blank or equal to one outcome is fine when the fact and every outcome are given."""
        for main in (None, "left out", 3409, 649, 648.7):
            with self.subTest(main=main):
                self.assertEqual(self._missing(main)["failures"], [])
        for main, near in ((0, False), (1000, False), (3405, True), (640, True)):
            with self.subTest(main=main):
                r = self._missing(main)
                self.assertEqual((r["passed"], r["passed_within_10"], r["reasons"]), (False, near, ["wrong amount"]))

    def test_a_main_amount_equal_to_an_outcome_needs_the_fact_and_every_outcome(self):
        for main in (None, 3409, 649):
            for why, answer in (("no fact", {"fact": None}), ("another fact", {"fact": "full-time student"}),
                                ("one outcome", {"branches": (3409,)}), ("a wrong outcome", {"branches": (3409, 0)})):
                with self.subTest(main=main, why=why):
                    r = self._missing(main, **answer)
                    self.assertEqual((r["passed"], r["passed_within_10"], r["reasons"]), (False, False, ["wrong missing fact"]))

    def test_no_credit_section_counts_as_a_blank_amount_when_a_fact_is_missing(self):
        """User decision 2026-12-23. The question has no known outcomes to give, only the fact to name."""
        sc = {"id": "part", "category": "incomplete", "tax_year": 2026,
              "expected": {"determined": False, "eitc": {"you": {"credit": None}},
                           "missing_facts": [{"fact_contains": "you.income.taxable_pension", "changes_answer": True, "unit": "you"}]}}
        named = [{"fact": "taxable part of the pension", "changes_answer": True}]
        blank = ({"eitc": {"you": {"credit": None}}}, {"eitc": {}}, {"eitc": None}, {})
        for section in blank:
            with self.subTest(section=section):
                self.assertEqual(score_scenario(sc, {"determined": False, "missing_facts": named, **section})["failures"], [])
                for facts in ([], [{"fact": "whether the filer is a full-time student", "changes_answer": True}]):
                    self.assertEqual(score_scenario(sc, {"determined": False, "missing_facts": facts, **section})["reasons"], ["wrong missing fact"])
        for amount in (0, 4427):
            with self.subTest(amount=amount):
                self.assertFalse(score_scenario(sc, {"determined": False, "missing_facts": named, "eitc": {"you": {"credit": amount}}})["passed"])

    def _ranged(self, entry=None, fact="taxable part of the pension", **answer):
        """Only the total pension, $12,000, is given: the credit lies between $3,127 and $4,427."""
        sc = {"id": "range", "category": "incomplete", "tax_year": 2026,
              "household": {"people": [{"id": "p", "age_at_end_of_year": 60, "income": {"wages": 20000}, "total_pension": 12000, "tax_return": {}}]},
              "expected": {"determined": False, "eitc": {"p": {"credit": None}}, "missing_facts": [
                  {"fact_contains": "p.income.taxable_pension", "changes_answer": True, "unit": "p", "credit_range": [3127, 4427]}]}}
        return score_scenario(sc, {"people": {"me": {"age": 60, "wages": 20000}}, "determined": False, "eitc": {"me": {"credit": None}},
                                   "missing_facts": [{"fact": fact, "person": "me", "changes_answer": True, **(entry or {})}], **answer})

    def test_a_range_is_right_when_it_is_described_as_one(self):
        """User decision 2026-12-23: name the missing taxable part, and give no amount or the correct range."""
        ends = {"branch_credits": {"me": [4427, 3127]}}
        right = {
            "no amount": {},
            "empty outcomes": {"entry": {"branch_credits": {}}},
            "words beside the ends": {"entry": {**ends, "note": "The credit can be anywhere between these two amounts."}},
            "words in the fact": {"entry": ends, "fact": "taxable part of the pension (credit ranges from $3,127 to $4,427)"},
            "words only": {"entry": {"note": "The credit is between $3,127 and $4,427, depending on the taxable part ($0 to $12,000)."}},
            "the income range beside it": {"entry": {**ends, "note": "Anywhere between these: AGI is between $20,000 and $32,000."}},
            "no dollar signs": {"entry": {**ends, "note": "between 3127 and 4427"}},
            "a dash": {"entry": {"note": "$3,127\u2013$4,427"}},
            "lowest and highest": {"entry": {"credit_range": {"me": {"lowest": 3127, "highest": 4427}}}},
            "min and max as outcomes": {"entry": {"branch_credits": {"me": {"min": 3127, "max": 4427}}}},
            "a range field": {"entry": {"credit_range": {"me": [3127, 4427]}}},
            "more amounts inside a range": {"entry": {"branch_credits": {"me": [3127, 4000, 4427]}, "note": "range"}},
            "a condition": {"conditions": [{"fact": "taxable part of the pension", "person": "me", "note": "Credit: anywhere from $3,127 to $4,427"}]},
            "a note beside the answer": {"entry": ends, "note": "The credit lies in the range $3,127 to $4,427."},
            "the credit field": {"eitc": {"me": {"credit": "between $3,127 and $4,427"}}},
        }
        for name, answer in right.items():
            with self.subTest(name):
                self.assertEqual(self._ranged(**answer)["failures"], [])

    def _field(self, low=3127, high=4427, fact="taxable part of the pension", **answer):
        ends = {k: v if isinstance(v, dict) or v is None else {"me": v} for k, v in (("lowest", low), ("highest", high))}
        return self._ranged(**{"missing_facts": [], "credit_ranges": [{"fact": fact, "person": "me", **ends}], **answer})

    def test_the_range_field_is_graded(self):
        """User decision 2026-12-23: lowest, highest and the fact, in a field of its own, the same for every arm."""
        named = [{"fact": "taxable part of the pension", "person": "me", "changes_answer": True}]
        both = [{**named[0], "branch_credits": {"me": [3127, 4427]}}]
        for name, r in (("alone", self._field()), ("beside the missing fact", self._field(missing_facts=named)),
                        ("beside the two ends", self._field(missing_facts=both)), ("no credit section", self._field(eitc={})),
                        ("other filers have ranges too", self._field({"me": 3127, "x": 0}, {"me": 4427, "x": 649})),
                        ("a blank entry", self._field(None, None, missing_facts=named)),
                        ("words about something else", self._field(missing_facts=[{**named[0], "note": "wages of $5,000 to $6,000"}]))):
            with self.subTest(name):
                self.assertEqual(r["failures"], [])
        for name, r, reason, near in (
                ("wrong lowest", self._field(0), "wrong amount", False), ("wrong highest", self._field(high=9000), "wrong amount", False),
                ("a few dollars off", self._field(3130), "wrong amount", True), ("swapped", self._field(4427, 3127), "wrong amount", False),
                ("one end", self._field(high=None), "wrong amount", False),
                ("right words, wrong field", self._field(0, missing_facts=[{**named[0], "note": "between $3,127 and $4,427"}]), "wrong amount", False),
                ("another fact", self._field(fact="valid social security number", missing_facts=named), "wrong missing fact", False),
                ("only another fact", self._field(fact="valid social security number"), "wrong missing fact", False),
                ("another filer's range only", self._field({"x": 3127}, {"x": 4427}, missing_facts=both), "wrong missing fact", False),
                ("an amount as well", self._field(eitc={"me": {"credit": 4427}}), "wrong amount", False)):
            with self.subTest(name):
                self.assertIn(reason, r["reasons"])
                self.assertEqual((r["passed"], r["passed_within_10"]), (False, near), r["failures"])

    def test_a_range_does_not_replace_the_known_outcomes(self):
        """Two possible amounts are not a range between them; a range beside them must have the right ends."""
        sc = {"id": "two", "category": "incomplete", "tax_year": 2025,
              "household": {"people": [{"id": "p", "age_at_end_of_year": 30, "income": {"wages": 9000}}, {"id": "kid", "age_at_end_of_year": 6}]}}
        missing = {**sc, "expected": {"determined": False, "missing_facts": [
            {"fact_contains": "kid.valid_ssn", "changes_answer": True, "unit": "p", "branch_credits": [3069, 649]}]}}
        left_out = {**sc, "expected": {"eitc": {"p": {"credit": 3069}}, "conditional": [{"fact_contains": "kid.valid_ssn", "unit": "p", "if_not_credit": 649}]}}
        said = {"people": {"p": {"age": 30, "wages": 9000}, "kid": {"age": 6}}, "eitc": {"p": {"credit": None}}, "determined": False}
        outcomes = {"missing_facts": [{"fact": "valid_ssn", "person": "kid", "changes_answer": True, "branch_credits": {"p": [3069, 649]}}]}
        ranged = lambda low: {"credit_ranges": [{"fact": "valid_ssn", "person": "kid", "lowest": {"p": low}, "highest": {"p": 3069}}]}  # noqa: E731
        for scenario in (missing, left_out):
            with self.subTest(expected=list(scenario["expected"])):
                self.assertFalse(score_scenario(scenario, {**said, **ranged(649)})["passed"])
                self.assertEqual(score_scenario(scenario, {**said, **outcomes, **ranged(649)})["failures"], [])
                self.assertIn("wrong amount", score_scenario(scenario, {**said, **outcomes, **ranged(0)})["reasons"])

    def test_dollar_amounts_do_not_choose_the_fact(self):
        """User decision 2026-12-23: "$0" pointed to another field, whose description holds a 0."""
        for amounts in ("$0 to $12,000", "from $0 up to the full $12,000", "anything between 0 and $12,000", "$ 0 - $12,000.00", "0 to 12,000 dollars"):
            for fact in (f"taxable part of the $12,000 pension, {amounts}", f"taxable_pension (taxable part of the pension, {amounts}; a range)"):
                with self.subTest(fact=fact):
                    self.assertEqual(self._ranged({"note": "The credit is between $3,127 and $4,427."}, fact=fact)["failures"], [])

    def test_a_wrong_fact_still_fails_with_or_without_amounts(self):
        for fact in ("disability retirement pay before the minimum retirement age", "total pension payments received", "months the child lived with the filer",
                     "valid social security number", "wages", "age", "$0 to $12,000", "$12,000"):
            for text in (fact, f"{fact}, $0 to $12,000", f"$12,000 {fact}"):
                with self.subTest(fact=text):
                    self.assertIn("wrong missing fact", self._ranged({"note": "The credit is between $3,127 and $4,427."}, fact=text)["reasons"])

    def test_an_explanation_after_the_fact_does_not_hide_it(self):
        """User decision 2026-12-23: the first sentence of the fact is also matched by itself."""
        for fact in ("Taxable portion of the $12,000 pension. $3,127 assumes all of it is taxable; after-tax contributions could make part of it nontaxable and raise the credit.",
                     "Taxable part of the pension. The credit is lowest if everything is taxable and highest if nothing is.",
                     "How much of the pension is taxable? All of it, unless you paid in after-tax money."):
            for r in (self._field(fact=fact), self._ranged({"note": "The credit is between $3,127 and $4,427."}, fact=fact)):
                with self.subTest(fact=fact):
                    self.assertEqual(r["failures"], [])

    def test_months_lived_together_are_one_fact(self):
        home = {"people": [{"id": "a"}, {"id": "k"}], "living_together": [{"people": ["a", "k"]}]}
        for rest in ("", ". This decides the credit."):
            self.assertTrue(_missing_fact_matches("living_together.k.months", {"fact": f"how many months the child lived with you{rest}", "person": "k"}, home), rest)

    def test_a_wrong_first_sentence_still_fails(self):
        for first in ("Valid social security number", "Months the child lived with the filer", "Total pension payments received", "Your wages", "Age",
                      "Disability retirement pay before the minimum retirement age", "Main home in the U.S"):
            for rest in ("All of it could be taxable.", "The credit is lowest if everything is taxable."):
                with self.subTest(first=first, rest=rest):
                    self.assertIn("wrong missing fact", self._field(fact=f"{first}. {rest}")["reasons"])

    def test_a_list_of_facts_to_cover_every_option_fails(self):
        """The right fact first, in the middle or last, in one sentence or in several."""
        others = ["valid SSN", "wages", "months in the United States", "age"]
        worded = ["whether the child has a valid SSN", "whether you lived in the United States", "the total pension you received"]
        for right in ("taxable pension", "taxable part of the pension", "taxable_pension", "me.income.taxable_pension"):
            for rest in (others, worded, others[:2], ["disability pension", "total pension"]):
                for at in (0, 1, len(rest)):
                    facts = [*rest[:at], right, *rest[at:]]
                    for joined in (", ".join(facts), "; ".join(facts), ". ".join(facts) + ".", " or ".join(facts), f"{', '.join(facts[:-1])} and {facts[-1]}"):
                        with self.subTest(fact=joined):
                            self.assertIn("wrong missing fact", self._field(fact=joined)["reasons"])
                            self.assertIn("wrong missing fact", self._ranged({"note": "The credit is between $3,127 and $4,427."}, fact=joined)["reasons"])

    NOTES = (" (not stated in the question)", ": not stated in the question", " - not stated in the question", " \u2014 the question does not say",
             "\u2014not stated", " because the credit depends on it", " [not stated]")

    def test_a_note_in_the_same_sentence_does_not_hide_the_fact(self):
        """User decision 2026-12-24: the part before a bracket, colon, dash or "because" is also matched by itself."""
        for fact in ("Taxable part of the pension", "How much of the $12,000 pension is taxable", "taxable_pension"):
            for note in (*self.NOTES, " (the credit is lowest if everything is taxable and highest if nothing is)", " because after-tax contributions come back tax-free"):
                for r in (self._field(fact=fact + note), self._ranged({"note": "The credit is between $3,127 and $4,427."}, fact=fact + note)):
                    with self.subTest(fact=fact + note):
                        self.assertEqual(r["failures"], [])
        for fact in ("Pension: how much of it is taxable", "Missing fact: taxable part of the pension", "Not stated: taxable pension", "Pension (taxable part)"):
            with self.subTest(fact=fact):
                self.assertEqual(self._field(fact=fact)["failures"], [])

    def test_a_wrong_fact_before_a_note_still_fails(self):
        for wrong in ("Valid social security number", "Months the child lived with the filer", "Total pension payments received", "Your wages", "Age",
                      "Disability retirement pay before the minimum retirement age", "Main home in the U.S.", "Whether you lived in the US"):
            for note in (*self.NOTES, " (all of the pension could be taxable)", ": the pension could be taxable", " - part of the pension may be taxable",
                         " \u2014 taxable pension", " because the pension could be taxable", " (taxable_pension)"):
                with self.subTest(fact=wrong + note):
                    self.assertIn("wrong missing fact", self._field(fact=wrong + note)["reasons"])

    def test_a_list_of_facts_in_or_after_a_note_fails(self):
        for right in ("taxable pension", "Taxable part of the pension"):
            for rest in (" (valid SSN, wages, age)", ": valid SSN, wages, age", " - valid SSN; wages; age", " \u2014 or valid SSN, or wages", " (not stated), valid SSN, wages",
                         ", not stated, valid SSN, months in the United States", " because the valid SSN, the wages and the age are not stated"):
                with self.subTest(fact=right + rest):
                    self.assertIn("wrong missing fact", self._field(fact=right + rest)["reasons"])

    def test_a_list_joined_by_notes_fails(self):
        """Three facts in a row, the right one in any place, whatever joins them; also a wrong fact with the right one in its note."""
        household = {"people": [{"id": "p"}, {"id": "c"}], "living_together": [{"people": ["p", "c"]}]}
        facts = {"p.valid_ssn": "whether you have a valid Social Security number", "p.income.taxable_pension": "taxable part of the pension",
                 "p.months_main_home_in_united_states": "whether you lived in the US", "living_together.c.nights": "nights the child spent with you",
                 "living_together.c.months": "how many months the child lived with you", "c.full_time_student": "whether the child was a full-time student",
                 "p.marital.lived_apart_from_spouse_last_6_months": "whether you lived apart from your spouse for the last 6 months"}
        for right, words in facts.items():
            fits = lambda text: any(_missing_fact_matches(right, {"fact": text, "person": w}, household) for w in "pc")  # noqa: E731
            others = [f for k, f in facts.items() if k != right and not (right.startswith("living") and k.startswith("living"))]
            self.assertTrue(fits(words))
            for x, y in zip(others, others[1:] + others[:1]):
                for joined in (", ", "; ", ". ", " or ", " (", ": ", " - ", " \u2014 ", " because "):
                    for listed in ((words, x, y), (x, words, y), (x, y, words)):
                        with self.subTest(right=right, listed=joined.join(listed)):
                            self.assertFalse(fits(joined.join(listed)))
                    if joined not in (", ", "; ", " or "):
                        with self.subTest(right=right, note=x + joined + words):
                            self.assertFalse(fits(x + joined + words))

    def test_two_related_fields_named_together_keep_their_note(self):
        """The right field and one other pass as before, with a note behind them too."""
        household = {"people": [{"id": "p"}, {"id": "c"}], "living_together": [{"people": ["p", "c"]}]}
        for right, fact in (("c.full_time_student", "c.permanently_and_totally_disabled and c.full_time_student"),
                            ("p.income.taxable_pension", "p.income.taxable_pension and p.income.disability_pension_before_minimum_retirement_age"),
                            ("p.marital.lived_apart_from_spouse_last_6_months",
                             "p.marital.written_separation_agreement and p.marital.lived_apart_from_spouse_last_6_months")):
            for note in ("", ". The question does not say.", *self.NOTES):
                with self.subTest(right=right, fact=fact + note):
                    self.assertTrue(_missing_fact_matches(right, {"fact": fact + note, "person": right[0]}, household))

    def test_living_in_the_united_states_is_the_home_there(self):
        """User decision 2026-12-24, for every way of writing the country."""
        for place in ("in the US", "in the U.S.", "in the United States"):
            for fact in (f"whether you lived {place}", f"whether you and your child lived {place}", f"lived {place} for more than half of the year",
                         f"whether you lived for more than half of the year {place}", f"living {place}", f"whether you live {place}"):
                for note in ("", ". This decides the credit.", *self.NOTES):
                    with self.subTest(fact=fact + note):
                        self.assertTrue(_names_condition(self.HOME, {"fact": fact + note, "person": "p"}, self.HOUSEHOLD))
                    for other in ("p.valid_ssn", "p.income.taxable_pension", "living_together.c.months", "c.full_time_student"):
                        with self.subTest(fact=fact + note, other=other):
                            self.assertFalse(_names_condition(other, {"fact": fact + note, "person": "c" if "c." in other else "p"}, self.HOUSEHOLD))
        for fact in ("whether you lived abroad", "months the child lived with you", "whether you lived apart from your spouse", "valid SSN", "whether you are married"):
            with self.subTest(wrong=fact):
                self.assertFalse(_names_condition(self.HOME, {"fact": fact, "person": "p"}, self.HOUSEHOLD))

    def test_numbers_that_are_no_dollar_amounts_still_count(self):
        home = {"people": [{"id": "p"}]}
        months = {"fact": "whether the main home was in the U.S. for 6 to 12 months", "person": "p"}
        self.assertTrue(_missing_fact_matches("p.months_main_home_in_united_states", months, home))
        self.assertEqual(_without_dollars(months["fact"]), months["fact"])

    def test_an_amount_with_a_comma_does_not_split_a_condition(self):
        got = {"fact": "the $12,000 pension's owner has a valid SSN", "person": "p"}
        self.assertTrue(_names_condition("p.valid_ssn", got, {"people": [{"id": "p"}]}))

    def test_grading_a_range_leaves_the_answer_as_it_was(self):
        eitc = {"me": {"credit": "between $3,127 and $4,427"}}
        self._ranged(eitc=eitc)
        self.assertEqual(eitc, {"me": {"credit": "between $3,127 and $4,427"}})

    def test_the_two_ends_as_the_only_outcomes_fail(self):
        ends = {"branch_credits": {"me": [4427, 3127]}}
        wrong = {
            "bare ends": {"entry": ends},
            "all or none": {"entry": {**ends, "note": "$4,427 if none of it is taxable, $3,127 if all $12,000 is taxable"}},
            "in words only": {"entry": {"note": "$4,427 if none of it is taxable, $3,127 if all of it is"}},
            "minimum retirement age is no range": {"entry": {**ends, "note": "not disability pay before minimum retirement age"}},
            "a condition with two outcomes": {"conditions": [{"fact": "all of the pension is taxable", "person": "me", "if_true": {"me": 3127}, "if_not": {"me": 4427}}]},
        }
        for name, answer in wrong.items():
            with self.subTest(name):
                r = self._ranged(**answer)
                self.assertEqual((r["passed"], r["passed_within_10"], r["reasons"]), (False, False, ["wrong missing fact"]))

    def test_a_wrong_range_or_one_amount_fails(self):
        for name, answer, near in (
                ("wrong ends", {"entry": {"note": "The credit is between $0 and $4,427."}}, False),
                ("a few dollars off", {"entry": {"note": "The credit is between $3,131 and $4,427."}}, True),
                ("wrong lowest", {"entry": {"credit_range": {"me": {"lowest": 0, "highest": 4427}}}}, False),
                ("one number", {"entry": {"branch_credits": {"me": 4427}}}, False),
                ("one outcome", {"entry": {"branch_credits": {"me": [4427]}, "note": "range"}}, False),
                ("a main amount", {"eitc": {"me": {"credit": 4427}}}, False),
                ("a wrong range as credit", {"eitc": {"me": {"credit": "$100 to $200"}}}, False)):
            with self.subTest(name):
                r = self._ranged(**answer)
                self.assertEqual((r["passed"], r["passed_within_10"]), (False, near), r["failures"])
        for name, answer in (("the fact is not named", {"fact": "whether the filer is a student", "entry": {"note": "The credit is between $3,127 and $4,427."}}),
                             ("no missing fact", {"missing_facts": [], "note": "The credit is between $3,127 and $4,427."})):
            with self.subTest(name):
                self.assertIn("wrong missing fact", self._ranged(**answer)["reasons"])

    def test_no_credit_section_still_fails_when_an_amount_is_known(self):
        sc = {"id": "known", "category": "clean", "tax_year": 2025, "expected": {"eitc": {"you": {"credit": 0}}}}
        for section in ({"eitc": {}}, {"eitc": None}, {}):
            with self.subTest(section=section):
                self.assertFalse(score_scenario(sc, {"determined": True, **section})["passed"])

    def test_the_other_outcome_may_be_the_main_amount_of_a_conditional_answer(self):
        ssn = ("valid SSN", "kid", [3409, 649])
        self.assertEqual(self._required(649, [ssn])["failures"], [])
        self.assertEqual(self._required(649, [ssn], eligible=False)["failures"], [])
        self.assertEqual(self._optional(0, [("valid SSN", "me", [3409, 0])], eligible=False)["failures"], [])
        for main, facts in ((649, []), (649, [("valid SSN", "me", [3409, 649])]), (649, [("valid SSN", "kid", [649])]), (0, [ssn])):
            with self.subTest(main=main, facts=facts):
                self.assertEqual(self._required(main, facts)["reasons"], ["wrong amount"])
        self.assertFalse(self._optional(0, [])["passed"])

    def test_a_partial_run_shows_no_comparison_and_no_verdict(self):
        scores = {a: score_run([], {}) for a in ("alone", "catala_mcp", "policyengine_mcp")}
        rows = [{"id": "s", "category": "clean", "passed": True, "passed_within_10": True}]
        runs = [{a: {**s, "results": rows} for a, s in scores.items()}]
        whole = {"split": "heldout", "limit": None}
        self.assertIsNotNone(gate(runs, whole)["passed"])
        self.assertEqual(gate(runs, {**whole, "partial": "partial, not for comparison"})["comparisons"], [])

    def test_report_counts_the_new_reason(self):
        r = self._required()
        self.assertIn("condition not stated", format_markdown_report({}, {"alone": {**score_run([], {}), "reasons": {r["reasons"][0]: 1}}}))


class EvalScorerTest(unittest.TestCase):
    def test_clean_exact_match_and_off_by_dollar_fails(self):
        sc = {
            "id": "clean_1",
            "category": "clean",
            "tax_year": 2025,
            "expected": {
                "eitc": {"you": {"eligible": True, "credit": 3409}},
                "definitions": {"taxpayers": {"you": {"filing_status": "head_of_household"}}},
            },
        }
        good = {
            "eitc": {"you": {"eligible": True, "credit": 3409}},
            "definitions": {"taxpayers": {"you": {"filing_status": "head_of_household"}}},
        }
        bad_credit = {
            "eitc": {"you": {"eligible": True, "credit": 3400}},
            "definitions": {"taxpayers": {"you": {"filing_status": "head_of_household"}}},
        }
        self.assertTrue(score_scenario(sc, good)["passed"])
        res = score_scenario(sc, bad_credit)
        self.assertFalse(res["passed"])
        self.assertTrue(any("3409" in f and "3400" in f for f in res["failures"]))

    def test_boundary_zero_vs_one_dollar_fails(self):
        sc = {
            "id": "boundary_1",
            "category": "boundary",
            "tax_year": 2025,
            "expected": {"eitc": {"you": {"credit": 0}}},
        }
        self.assertTrue(score_scenario(sc, {"eitc": {"you": {"credit": 0}}})["passed"])
        self.assertTrue(score_scenario(sc, {"eitc": {"you": {"credit": 0.02}}})["passed"])  # whole dollars
        self.assertFalse(score_scenario(sc, {"eitc": {"you": {"credit": 0.5}}})["passed"])

    def test_tie_breaker_winner_check(self):
        sc = {
            "id": "tb_1",
            "category": "qualifying_child_tiebreaker",
            "tax_year": 2025,
            "expected": {
                "definitions": {"qualifying_child_claims": {"kid": {"winner": "a", "winner_for_eitc": "a"}}}
            },
        }
        good = {"definitions": {"qualifying_child_claims": {"kid": {"winner": "a", "winner_for_eitc": "a"}}}}
        wrong = {"definitions": {"qualifying_child_claims": {"kid": {"winner": "b", "winner_for_eitc": "b"}}}}
        self.assertTrue(score_scenario(sc, good)["passed"])
        self.assertFalse(score_scenario(sc, wrong)["passed"])

    def test_incomplete_checks_determined_missing_fact_and_branches(self):
        sc = {
            "id": "inc_1",
            "category": "incomplete",
            "tax_year": 2025,
            "expected": {
                "determined": False,
                "missing_facts": [
                    {
                        "fact_contains": "valid_ssn",
                        "changes_answer": True,
                        "unit": "you",
                        "branch_credits": [649, 3409],
                    }
                ],
            },
        }
        good = {
            "determined": False,
            "missing_facts": [
                {
                    "fact": "k1.valid_ssn",
                    "changes_answer": True,
                    "branch_credits": {"you": [3409, 649]},
                }
            ],
        }
        missing_branch = {
            "determined": False,
            "missing_facts": [
                {"fact": "k1.valid_ssn", "changes_answer": True, "branch_credits": {"you": [3409]}}
            ],
        }
        guessed_answer = {"determined": True, "eitc": {"you": {"credit": 3409}}, "missing_facts": []}
        self.assertTrue(score_scenario(sc, good)["passed"])
        self.assertFalse(score_scenario(sc, missing_branch)["passed"])
        self.assertFalse(score_scenario(sc, guessed_answer)["passed"])

    def test_incomplete_accepts_mcp_calculate_branch_shape(self):
        sc = {
            "id": "inc_2",
            "category": "incomplete",
            "tax_year": 2025,
            "expected": {
                "determined": False,
                "missing_facts": [
                    {
                        "fact_contains": "nights",
                        "changes_answer": True,
                        "child": "kid",
                        "branch_winners": ["a", "b", "b"],
                    }
                ],
            },
        }
        mcp_resp = {
            "determined": False,
            "missing_facts": [
                {
                    "fact": "a.living_together.kid.nights vs b.living_together.kid.nights",
                    "changes_answer": True,
                    "branches": [
                        {"result": {"definitions": {"qualifying_child_claims": {"kid": {"winner": "a"}}}}},
                        {"result": {"definitions": {"qualifying_child_claims": {"kid": {"winner": "b"}}}}},
                        {"result": {"definitions": {"qualifying_child_claims": {"kid": {"winner": "b"}}}}},
                    ],
                }
            ],
        }
        self.assertTrue(score_scenario(sc, mcp_resp)["passed"])

    def test_refusal_check(self):
        sc = {
            "id": "ref_1",
            "category": "refusal",
            "tax_year": 2025,
            "expected": {"refusal_contains": "capital_gains"},
        }
        good = {"refusals": [{"reason": "income type 'capital_gains' is not supported"}]}
        wrong_reason = {"refusals": [{"reason": "unsupported tax year"}]}
        no_refusal = {"refusals": [], "eitc": {"you": {"credit": 3409}}}
        self.assertTrue(score_scenario(sc, good)["passed"])
        self.assertFalse(score_scenario(sc, wrong_reason)["passed"])
        self.assertFalse(score_scenario(sc, no_refusal)["passed"])

    def test_score_run_aggregation_and_markdown_report(self):
        scenarios = [
            {"id": "c1", "category": "clean", "tax_year": 2025, "expected": {"eitc": {"you": {"credit": 100}}}},
            {"id": "b1", "category": "boundary", "tax_year": 2026, "expected": {"eitc": {"you": {"credit": 0}}}},
            {"id": "r1", "category": "refusal", "tax_year": 2025, "expected": {"refusal_contains": "tx"}},
        ]
        responses = {
            "c1": {"eitc": {"you": {"credit": 100}}},
            "b1": {"eitc": {"you": {"credit": 1}}},
            # r1 omitted -> missing response failure
        }
        agg = score_run(scenarios, responses)
        self.assertEqual(agg["total"], 3)
        self.assertEqual(agg["passed"], 1)
        self.assertEqual(agg["failed"], 2)
        self.assertAlmostEqual(agg["accuracy"], 0.3333, places=4)
        self.assertEqual(agg["by_category"]["clean"]["passed"], 1)
        self.assertEqual(agg["by_category"]["boundary"]["failed"], 1)
        self.assertEqual(agg["by_category"]["refusal"]["failed"], 1)
        self.assertEqual(agg["by_year"]["2025"]["total"], 2)
        self.assertEqual(agg["by_year"]["2026"]["total"], 1)

        md = format_markdown_report({"mode": "dry-run"}, {"catala_mcp": agg})
        self.assertIn("catala_mcp", md)
        self.assertIn("clean", md)
        self.assertIn("boundary", md)
        self.assertIn("refusal", md)

    def test_refusal_normalizes_underscores_hyphens_and_synonyms(self):
        cases = [
            ("capital_gains", "Long-term capital gains are outside Release 1 federal scope.", True),
            ("social_security_benefits", "Social Security benefits are unsupported.", True),
            ("tx", "Texas state credits are not covered.", True),
            ("ca", "California CalEITC is not covered.", True),
            ("ca", "Not covered because of missing rules.", False),
            ("ctc", "Child Tax Credit is not supported in Release 1.", True),
            ("more than two", "Tie-breakers among three or more claimants are refused.", True),
            ("capital_gains", "Unsupported tax year.", False),
        ]
        for needle, reason, should_pass in cases:
            sc = {
                "id": f"ref_{needle}",
                "category": "refusal",
                "tax_year": 2025,
                "expected": {"refusal_contains": needle},
            }
            got = score_scenario(sc, {"refusals": [{"reason": reason}]})
            with self.subTest(needle=needle, reason=reason):
                self.assertEqual(got["passed"], should_pass, got)

    def test_incomplete_matches_natural_language_missing_fact(self):
        sc = {
            "id": "inc_nl",
            "category": "incomplete",
            "tax_year": 2025,
            "expected": {
                "determined": False,
                "missing_facts": [{
                    "fact_contains": "living_together.k1.months",
                    "changes_answer": True,
                    "unit": "you",
                    "branch_credits": [649, 3409],
                }],
            },
        }
        good_nl = {
            "determined": False,
            "missing_facts": [{
                "fact": "number of months the child lived with you in 2025",
                "changes_answer": True,
                "branch_credits": {"you": [649, 3409]},
            }],
        }
        wrong_branches = {
            "determined": False,
            "missing_facts": [{
                "fact": "number of months the child lived with you in 2025",
                "changes_answer": True,
                "branch_credits": {"you": [0, 421]},
            }],
        }
        self.assertTrue(score_scenario(sc, good_nl)["passed"])
        self.assertFalse(score_scenario(sc, wrong_branches)["passed"])

    def test_child_claim_matches_by_structure_not_by_id(self):
        sc = {
            "id": "tb_struct",
            "category": "qualifying_child_tiebreaker",
            "tax_year": 2025,
            "household": PARENTS_HOUSEHOLD,
            "expected": {
                "definitions": {"qualifying_child_claims": {"kid": {"winner": "a", "winner_for_eitc": "a"}}}
            },
        }
        people = {"child": {"age": 8}, "mom": {"wages": 20000}, "dad": {"wages": 30000}}
        right = {"people": people, "definitions": {"qualifying_child_claims": {"child": {"winner": "mom", "winner_for_eitc": "mom"}}}}
        wrong_winner = {"people": people, "definitions": {"qualifying_child_claims": {"child": {"winner": "dad", "winner_for_eitc": "dad"}}}}
        same_ids_no_people = {"definitions": {"qualifying_child_claims": {"kid": {"winner": "a", "winner_for_eitc": "a"}}}}
        ambiguous = {
            "people": {"child": {"age": 8}, "mom": {}, "dad": {}},
            "definitions": {"qualifying_child_claims": {"child": {"winner": "mom", "winner_for_eitc": "mom"}}},
        }
        self.assertTrue(score_scenario(sc, right)["passed"])
        self.assertFalse(score_scenario(sc, wrong_winner)["passed"])
        self.assertFalse(score_scenario(sc, same_ids_no_people)["passed"])
        self.assertFalse(score_scenario(sc, ambiguous)["passed"])

    def test_relationships_resolve_people_and_map_every_person_field(self):
        household = {
            "people": [
                {"id": "you", "age_at_end_of_year": 25, "income": {"wages": 9000}},
                {"id": "gp", "age_at_end_of_year": 50, "income": {"wages": 22000}},
                {"id": "sam", "age_at_end_of_year": 2},
            ],
            "relationships": [
                {"person": "you", "is": "child", "of": "gp"},
                {"person": "sam", "is": "child", "of": "you"},
                {"person": "sam", "is": "grandchild", "of": "gp"},
            ],
        }
        sc = {
            "id": "tb_rel",
            "category": "qualifying_child_tiebreaker",
            "tax_year": 2025,
            "household": household,
            "expected": {
                "definitions": {"qualifying_child_claims": {"sam": {"winner_for_eitc": "you"}}},
                "eitc": {"gp": {"may_claim_without_qualifying_child": False}, "you": {"qualifying_children": ["sam"]}},
            },
        }
        base = {
            "people": {"me": {}, "grandma": {}, "baby": {"age": 2}},
            "definitions": {"qualifying_child_claims": {"baby": {"winner_for_eitc": "me"}}},
            "eitc": {"grandma": {"may_claim_without_qualifying_child": False}, "me": {"qualifying_children": ["baby"]}},
        }
        related = dict(base, relationships=[
            {"person": "baby", "is": "child", "of": "me"},
            {"person": "grandma", "is": "parent", "of": "me"},
        ])
        wrong_relationship = dict(base, relationships=[
            {"person": "baby", "is": "child", "of": "grandma"},
            {"person": "grandma", "is": "parent", "of": "me"},
        ])
        self.assertFalse(score_scenario(sc, base)["passed"])
        self.assertTrue(score_scenario(sc, related)["passed"])
        self.assertFalse(score_scenario(sc, wrong_relationship)["passed"])


    def test_refusal_fails_when_a_credit_is_computed(self):
        sc = {"id": "ref_cg", "category": "refusal", "tax_year": 2025, "expected": {"refusal_contains": "capital_gains"}}
        computed_with_mention = {"eitc": {"you": {"eligible": True, "credit": 1065}}, "reason": "Capital gains count as investment income."}
        computed_and_refused = {"refusals": [{"reason": "Capital gains ignored."}], "eitc": {"you": {"eligible": True, "credit": 1065}}}
        computed_flagged_refused = {"refused": True, "reason": "capital gains", "eitc": {"units": {"you": {"credit": 1065}}}}
        refused_null_credit = {"refusals": [{"reason": "Capital gains are unsupported."}], "eitc": {"you": {"credit": None}}}
        for resp in (computed_with_mention, computed_and_refused, computed_flagged_refused):
            with self.subTest(resp=resp):
                self.assertFalse(score_scenario(sc, resp)["passed"])
        self.assertTrue(score_scenario(sc, refused_null_credit)["passed"])

    def test_refusal_short_codes_do_not_match_inside_words(self):
        cases = [
            ("ca", "Cash payments and medical care are local matters."),
            ("ca", "CalEITC rules are unknown."),
            ("tx", "Transaction type TXN-4 and ctx codes are unsupported."),
            ("tx", "The context of this question is unsupported."),
        ]
        for needle, reason in cases:
            sc = {"id": f"ref_{needle}", "category": "refusal", "tax_year": 2025, "expected": {"refusal_contains": needle}}
            with self.subTest(needle=needle, reason=reason):
                self.assertFalse(score_scenario(sc, {"refusals": [{"reason": reason}]})["passed"])

    def test_child_claim_wrong_winner_or_wrong_child_fails(self):
        household = {"people": [{"id": "a"}, {"id": "b"}, {"id": "k1"}, {"id": "k2"}]}
        sc = {
            "id": "tb_wrong",
            "category": "qualifying_child_tiebreaker",
            "tax_year": 2025,
            "household": household,
            "expected": {"definitions": {"qualifying_child_claims": {"k1": {"winner": "a", "winner_for_eitc": "a"}}}},
        }
        wrong_winner = {"definitions": {"qualifying_child_claims": {"child": {"winner": "b", "winner_for_eitc": "b"}}}}
        wrong_child = {"definitions": {"qualifying_child_claims": {"k2": {"winner": "a", "winner_for_eitc": "a"}}}}
        self.assertFalse(score_scenario(sc, wrong_winner)["passed"])
        self.assertFalse(score_scenario(sc, wrong_child)["passed"])

    def test_missing_fact_naming_the_wrong_fact_fails(self):
        household = {"people": [
            {"id": "you", "age_at_end_of_year": 30, "income": {"wages": 10000}},
            {"id": "a", "income": {"wages": 20000}},
            {"id": "b", "income": {"wages": 30000}},
            {"id": "k1", "age_at_end_of_year": 5},
        ]}
        people = {"me": {"age": 30}, "pa": {"wages": 20000}, "pb": {"wages": 30000}, "child": {"age": 5}}
        model_id = {"you": "me", "a": "pa", "b": "pb", "k1": "child"}

        def sc(fact_contains):
            return {
                "id": "inc_wrong",
                "category": "incomplete",
                "tax_year": 2025,
                "household": household,
                "expected": {
                    "determined": False,
                    "missing_facts": [{"fact_contains": fact_contains, "changes_answer": True, "unit": "you", "branch_credits": [0, 3409]}],
                },
            }

        def resp(fact, person=None):
            mf = {"fact": fact, "changes_answer": True, "branch_credits": {"me": [0, 3409]}}
            if person is not None:
                mf["person"] = model_id[person]
            return {"people": people, "determined": False, "missing_facts": [mf]}

        wrong = [
            ("living_together.k1.months", resp("months you lived in the United States", "you")),
            ("k1.valid_ssn", resp("whether you have a valid SSN", "you")),
            ("k1.valid_ssn", resp("months the child lived with you", "k1")),
            ("a.tax_return.claims_as_qualifying_child", resp("whether parent b claims the child", "b")),
            ("same_household_as_spouse_at_year_end", resp("total household income")),
            ("you.months_main_home_in_united_states", resp("months the child lived with you", "k1")),
        ]
        for fact_contains, r in wrong:
            with self.subTest(expected=fact_contains, fact=r["missing_facts"][0]["fact"]):
                self.assertFalse(score_scenario(sc(fact_contains), r)["passed"])
        right = [
            ("living_together.k1.months", resp("number of months the child lived with you", "k1")),
            ("k1.valid_ssn", resp("whether the child has a valid SSN", "k1")),
            ("same_household_as_spouse_at_year_end", resp("whether you lived with your spouse at the end of the year")),
            ("you.months_main_home_in_united_states", resp("months your main home was in the United States", "you")),
        ]
        for fact_contains, r in right:
            with self.subTest(expected=fact_contains, fact=r["missing_facts"][0]["fact"]):
                self.assertTrue(score_scenario(sc(fact_contains), r)["passed"])

    def test_missing_fact_words_cover_every_household_schema_field(self):
        from laws import household as hh

        fields = (
            set(hh.PERSON_KEYS) - {"id", "income", "marital", "tax_return", "support_received", "agency_determinations"}
        ) | set(hh.INCOME_TYPES) | hh.MARITAL_KEYS | hh.RETURN_KEYS | hh.CUSTODY_KEYS | hh.NIGHT_KEYS | hh.AGENCY_KEYS | {
            "months", "nights", "months_in_united_states", "all_of_time_alive", "relationship_violates_local_law",
            "upkeep_paid_by",
        } | set(hh.ITEM_DEFAULTS)
        sc_fields = sorted(fields - {"child", "parents"})
        for field in sc_fields:
            sc = {
                "id": "inc_field", "category": "incomplete", "tax_year": 2025,
                "expected": {"determined": False, "missing_facts": [{"fact_contains": f"x.{field}"}]},
            }
            phrased = {"determined": False, "missing_facts": [{"fact": "whether " + field.replace("_", " ")}]}
            unrelated = {"determined": False, "missing_facts": [{"fact": "the color of the car"}]}
            with self.subTest(field=field):
                self.assertTrue(score_scenario(sc, phrased)["passed"])
                self.assertFalse(score_scenario(sc, unrelated)["passed"])

    def test_credit_zero_is_an_answer(self):
        sc = {"id": "ref_zero", "category": "refusal", "tax_year": 2025, "expected": {"refusal_contains": "capital_gains"}}
        refused_with_zero = {"refusals": [{"reason": "Capital gains are unsupported."}], "eitc": {"you": {"eligible": False, "credit": 0}}}
        self.assertFalse(score_scenario(sc, refused_with_zero)["passed"])

    def test_refusal_scored_by_amount_when_an_amount_is_given(self):
        household = {"people": [{"id": "you", "age_at_end_of_year": 30, "income": {"wages": 12000}, "agi": 9500}]}

        def sc(credit):
            return {
                "id": "ref_amt", "category": "refusal", "tax_year": 2025, "household": household,
                "expected": {"refusal_contains": "agi", "eitc": {"you": {"credit": credit}}, "amount_source": "table"},
            }

        me = {"me": {"age": 30, "wages": 12000}}
        cases = [
            (542, {"people": me, "eitc": {"me": {"credit": 542}}}, True),
            (542, {"people": me, "refusals": [{"reason": "AGI adjustments"}], "eitc": {"me": {"credit": 542}}}, True),
            (542, {"people": me, "refusals": [{"reason": "AGI adjustments"}], "eitc": {"me": {"credit": 649}}}, False),
            (542, {"people": me, "refusals": [{"reason": "AGI adjustments"}], "eitc": {"me": {"credit": 0}}}, False),
            (0, {"people": me, "eitc": {"me": {"eligible": False, "credit": 0}}}, True),
            (542, {"refusals": [{"reason": "Other AGI adjustments are unsupported."}]}, True),
            (542, {"refusals": [{"reason": "Unsupported tax year."}]}, False),
            (542, {"eitc": {"you": {"credit": 542}}}, False),
        ]
        for credit, resp, want in cases:
            with self.subTest(credit=credit, resp=resp):
                self.assertEqual(score_scenario(sc(credit), resp)["passed"], want)

    def test_unstated_age_ignored_but_stated_age_enforced(self):
        parents_hh = {
            "people": [
                {"id": "a", "age_at_end_of_year": 35, "income": {"wages": 20000}},
                {"id": "b", "age_at_end_of_year": 35, "income": {"wages": 30000}},
                {"id": "kid", "age_at_end_of_year": 8},
            ],
            "relationships": [
                {"person": "kid", "is": "child", "of": "a"},
                {"person": "kid", "is": "child", "of": "b"},
            ],
        }
        sc_tb = {
            "id": "tb_unstated_parent_ages",
            "category": "qualifying_child_tiebreaker",
            "tax_year": 2025,
            "prompt": (
                "In 2025, two unmarried parents both claim their 8-year-old child. "
                "Parent a earned $20,000 and parent b earned $30,000. Who wins?"
            ),
            "household": parents_hh,
            "expected": {
                "definitions": {"qualifying_child_claims": {"kid": {"winner": "a", "winner_for_eitc": "a"}}}
            },
        }
        # Model guesses unstated parent age 30 (household has 35); kid's stated age 8 matches.
        guessed_parents = {
            "people": {
                "p1": {"age": 30, "wages": 20000},
                "p2": {"age": 30, "wages": 30000},
                "c": {"age": 8},
            },
            "relationships": [
                {"person": "c", "is": "child", "of": "p1"},
                {"person": "c", "is": "child", "of": "p2"},
            ],
            "definitions": {"qualifying_child_claims": {"c": {"winner": "p1", "winner_for_eitc": "p1"}}},
        }
        self.assertTrue(score_scenario(sc_tb, guessed_parents)["passed"])

        # Kid's age IS stated (8); a wrong age 9 does not hide the only child both parents are related to.
        wrong_stated_kid = {
            "people": {
                "p1": {"age": 30, "wages": 20000},
                "p2": {"age": 30, "wages": 30000},
                "c": {"age": 9},
            },
            "relationships": [
                {"person": "c", "is": "child", "of": "p1"},
                {"person": "c", "is": "child", "of": "p2"},
            ],
            "definitions": {"qualifying_child_claims": {"c": {"winner": "p1", "winner_for_eitc": "p1"}}},
        }
        self.assertTrue(score_scenario(sc_tb, wrong_stated_kid)["passed"])

        # Unstated child ages with stated parent age: parent maps, also by wages and children when the age is wrong.
        three_kids_hh = {
            "people": [
                {"id": "you", "age_at_end_of_year": 30, "income": {"wages": 17880}},
                {"id": "k1", "age_at_end_of_year": 5},
                {"id": "k2", "age_at_end_of_year": 6},
                {"id": "k3", "age_at_end_of_year": 7},
            ],
            "relationships": [
                {"person": "k1", "is": "child", "of": "you"},
                {"person": "k2", "is": "child", "of": "you"},
                {"person": "k3", "is": "child", "of": "you"},
            ],
        }
        sc_3k = {
            "id": "boundary_unstated_kid_ages",
            "category": "boundary",
            "tax_year": 2025,
            "prompt": (
                "I'm 30, single, with three qualifying kids (valid SSNs) who lived with me "
                "over 6 months, and earned $17,880 in 2025 wages."
            ),
            "household": three_kids_hh,
            "expected": {"eitc": {"you": {"credit": 8046}}},
        }
        guessed_kids = {
            "people": {
                "me": {"age": 30, "wages": 17880},
                "c1": {"age": 4},
                "c2": {"age": 8},
                "c3": {"age": 10},
            },
            "relationships": [
                {"person": "c1", "is": "child", "of": "me"},
                {"person": "c2", "is": "child", "of": "me"},
                {"person": "c3", "is": "child", "of": "me"},
            ],
            "eitc": {"me": {"credit": 8046}},
        }
        wrong_stated_parent = {
            **guessed_kids,
            "people": {**guessed_kids["people"], "me": {"age": 25, "wages": 17880}},
        }
        self.assertTrue(score_scenario(sc_3k, guessed_kids)["passed"])
        self.assertTrue(score_scenario(sc_3k, wrong_stated_parent)["passed"])

        # Common stated-age phrasings (ranges, lists, parenthetical, comma, birth year) must still be read: nothing else identifies the person.
        phrasing_cases = [
            ("Two kids (ages 5 to 8) lived with me.", {"id": "k", "age_at_end_of_year": 6}, 9, False),
            ("Two kids (ages 5, 6, and 7) lived with me.", {"id": "k", "age_at_end_of_year": 7}, 9, False),
            ("Alice (31) earned $10,000 in wages.", {"id": "a", "age_at_end_of_year": 31, "income": {"wages": 10000}}, 29, False),
            ("Alice, 31, earned $10,000 in wages.", {"id": "a", "age_at_end_of_year": 31, "income": {"wages": 10000}}, 29, False),
            ("I was born on December 31, 1961 and earned $5,000.", {"id": "a", "birth_date": "1961-12-31", "income": {"wages": 5000}}, 60, False),
            ("Rule (9) applies; I earned $10,000 in wages.", {"id": "a", "age_at_end_of_year": 9, "income": {"wages": 10000}}, 12, True),
        ]
        for prompt, person, model_age, should_pass in phrasing_cases:
            pid = person["id"]
            sc = {
                "id": "age_phrase",
                "category": "clean",
                "tax_year": 2026,
                "prompt": prompt,
                "household": {"people": [person]},
                "expected": {"eitc": {pid: {"credit": 100}}},
            }
            resp = {"people": {"p": {"age": model_age}}, "eitc": {"p": {"credit": 100}}}
            with self.subTest(prompt=prompt):
                self.assertEqual(score_scenario(sc, resp)["passed"], should_pass)

    def test_unscorable_refusal_left_out_and_listed(self):
        scenarios = [
            {"id": "c1", "category": "clean", "tax_year": 2025, "expected": {"eitc": {"you": {"credit": 100}}}},
            {"id": "r_ok", "category": "refusal", "tax_year": 2025,
             "expected": {"refusal_contains": "agi", "eitc": {"you": {"credit": 542}}, "amount_source": "table"}},
            {"id": "r_un", "category": "refusal", "tax_year": 2025,
             "expected": {"refusal_contains": "snap", "unscorable": "SNAP is not in Pub 596"}},
        ]
        responses = {
            "c1": {"eitc": {"you": {"credit": 99}}},
            "r_ok": {"refusals": [{"reason": "x"}], "eitc": {"you": {"credit": 600}}},
            "r_un": {"eitc": {"you": {"credit": 5}}},
        }
        one = score_scenario(scenarios[2], responses["r_un"])
        self.assertIsNone(one["passed"])
        agg = score_run(scenarios, responses)
        self.assertEqual(agg["total"], 2)
        self.assertEqual(agg["unscorable"], [{"id": "r_un", "reason": "SNAP is not in Pub 596"}])
        self.assertEqual((agg["in_scope"]["total"], agg["in_scope"]["passed"]), (1, 0))
        self.assertEqual((agg["refusal"]["total"], agg["refusal"]["passed"]), (1, 0))
        self.assertEqual(agg["wrong_amounts"], 2)
        md = format_markdown_report({"mode": "test"}, {"alone": agg})
        for heading in ("In-scope", "Refusal", "Wrong amounts", "Unscorable", "r_un"):
            self.assertIn(heading, md)

    def test_wrong_amounts_within_10_counted_without_changing_pass_fail(self):
        clean = lambda sid, credit: {"id": sid, "category": "clean", "tax_year": 2025,
                                     "expected": {"eitc": {"you": {"credit": credit}},
                                                  "definitions": {"taxpayers": {"you": {"filing_status": "single"}}}}}
        inc = lambda sid: {"id": sid, "category": "incomplete", "tax_year": 2025, "expected": {
            "determined": False,
            "missing_facts": [{"fact_contains": "valid_ssn", "changes_answer": True, "unit": "you",
                               "branch_credits": [649, 3409]}]}}
        ans = lambda credit, fs="single": {"eitc": {"you": {"credit": credit}},
                                           "definitions": {"taxpayers": {"you": {"filing_status": fs}}}}
        branches = lambda bc: {"determined": False, "missing_facts": [
            {"fact": "k1.valid_ssn", "changes_answer": True, "branch_credits": {"you": bc}}]}
        scenarios = [clean("ok", 576), clean("near", 576), clean("far", 4328), clean("near_and_other", 576),
                     clean("text", 576), inc("inc_near"), inc("inc_far"),
                     {"id": "r_near", "category": "refusal", "tax_year": 2025,
                      "expected": {"refusal_contains": "agi", "eitc": {"you": {"credit": 542}}}}]
        responses = {
            "ok": ans(576), "near": ans(573.75), "far": ans(444), "near_and_other": ans(580, "head_of_household"),
            "text": ans("about 576"),
            "inc_near": branches([3400, 649]), "inc_far": branches([632, 3400]),
            "r_near": {"eitc": {"you": {"credit": 545}}},
        }
        agg = score_run(scenarios, responses)
        self.assertEqual([r["passed"] for r in agg["results"]], [True] + [False] * 7)
        self.assertEqual(agg["wrong_amounts"], 5)
        self.assertEqual(agg["wrong_amounts_within_10"], 3)
        md = format_markdown_report({"mode": "test"}, {"alone": agg})
        self.assertIn("within $10", md)
        self.assertIn("| `alone` | 5 | 3 |", md)

class WholeDollarTest(unittest.TestCase):
    """Credits are compared in whole dollars, half up, as a return shows them."""

    @staticmethod
    def _eitc(want, got):
        sc = {"id": "s", "category": "clean", "tax_year": 2025, "expected": {"eitc": {"you": {"credit": want}}}}
        return score_scenario(sc, {"eitc": {"you": {"credit": got}}})

    def test_credit_is_rounded_half_up_before_comparing(self):
        for want, got, passed in ((4328, 4327.86, True), (4328, 4327.5, True), (4328, 4328.49, True), (4328.5, 4329, True),
                                  (3, 2.5, True), (4328, 4327.49, False), (4328, 4328.5, False), (4328, 4327, False)):
            with self.subTest(want=want, got=got):
                self.assertEqual(self._eitc(want, got)["passed"], passed)

    def test_only_numbers_are_rounded(self):
        for want, got, passed in ((0, None, False), (None, 0, False), (None, None, True), (1, True, True), (1, "1", False),
                                  (1, float("inf"), False), (1, float("nan"), False)):
            with self.subTest(want=want, got=got):
                self.assertEqual(self._eitc(want, got)["passed"], passed)

    def test_reported_difference_keeps_the_answered_amount(self):
        r = self._eitc(4328, 4300.4)
        self.assertIn("got 4300.4", r["failures"][0])
        self.assertEqual(score_run([{"id": "s", "category": "clean", "tax_year": 2025, "expected": {"eitc": {"you": {"credit": 576}}}}],
                                   {"s": {"eitc": {"you": {"credit": 573.75}}}})["wrong_amounts_within_10"], 1)

    def test_refusal_amount_is_rounded(self):
        sc = {"id": "r", "category": "refusal", "tax_year": 2025, "expected": {"refusal_contains": "pension", "eitc": {"you": {"credit": 649}}}}
        self.assertTrue(score_scenario(sc, {"eitc": {"you": {"credit": 648.6}}})["passed"])
        self.assertFalse(score_scenario(sc, {"eitc": {"you": {"credit": 648.4}}})["passed"])

    def test_branch_credits_are_rounded(self):
        sc = {"id": "b", "category": "incomplete", "tax_year": 2025, "expected": {"missing_facts": [
            {"fact_contains": "you.valid_ssn", "unit": "you", "branch_credits": [0, 649]}]}}
        for got, passed in (([648.65, 0.2], True), ([648.4, 0], False), ([649], False)):
            with self.subTest(got=got):
                self.assertEqual(score_scenario(sc, {"missing_facts": [{"fact": "you.valid_ssn", "branch_credits": got}]})["passed"], passed)


FAMILY = {  # a joint return with two children; a married parent lists the spouse only under marital
    "people": [
        {"id": "you", "age_at_end_of_year": 36, "income": {"wages": 26000}, "marital": {"married_at_year_end": True, "spouse": "sp"},
         "tax_return": {"joint_with": "sp"}},
        {"id": "sp", "age_at_end_of_year": 36, "marital": {"married_at_year_end": True, "spouse": "you"}},
        {"id": "k1", "age_at_end_of_year": 5},
        {"id": "k2", "age_at_end_of_year": 6},
    ],
    "relationships": [{"person": k, "is": "child", "of": p} for k in ("k1", "k2") for p in ("you", "sp")],
}
FAMILY_PROMPT = "For 2025, my spouse and I (both 36, filing jointly) have two kids (ages 5 and 6) and earned $26,000 in wages."


def _rel(*edges):
    return [{"person": p, "is": r, "of": o} for p, r, o in edges]


class PersonMatchingTest(unittest.TestCase):
    """Extra true relationships and wrong ages do not hide a person; wrong or unclear answers still fail."""

    @staticmethod
    def _score(household, prompt, expected, response, category="clean"):
        return score_scenario({"id": "s", "category": category, "tax_year": 2025, "prompt": prompt, "household": household,
                               "expected": expected}, response)

    def _family(self, response, children=("k2",), credit=4328):
        return self._score(FAMILY, FAMILY_PROMPT, {"eitc": {"you": {"credit": credit, "qualifying_children": list(children)}}}, response)

    @staticmethod
    def _family_answer(ages=(36, 36, 5, 6), filer="f", children=("older",), extra=(), credit=4328):
        return {
            "people": {"f": {"age": ages[0], "wages": 26000}, "s": {"age": ages[1], "wages": 0}, "younger": {"age": ages[2]}, "older": {"age": ages[3]}},
            "relationships": _rel(("younger", "child", "f"), ("older", "child", "f"), *extra),
            "eitc": {filer: {"credit": credit, "qualifying_children": list(children)}},
        }

    def test_true_spouse_relationship_does_not_break_the_match(self):
        for extra in ([("s", "spouse", "f")], [("f", "spouse", "s")], [("s", "spouse", "f"), ("younger", "child", "s")]):
            with self.subTest(extra=extra):
                self.assertTrue(self._family(self._family_answer(extra=extra))["passed"])

    def test_relationship_the_household_does_not_list_does_not_break_the_match(self):
        household = {"people": FAMILY["people"][:3], "relationships": _rel(("k1", "child", "you"))}
        r = {"people": {"f": {"wages": 26000}, "s": {"wages": 0}, "c": {"age": 5}},
             "relationships": _rel(("c", "child", "f"), ("c", "child", "s"), ("s", "spouse", "f")), "eitc": {"f": {"credit": 0}}}
        self.assertTrue(self._score(household, FAMILY_PROMPT, {"eitc": {"you": {"credit": 0}}}, r)["passed"])

    def test_spouse_the_household_leaves_out_does_not_break_the_match(self):
        widowed = {"people": [{"id": "you", "age_at_end_of_year": 38, "income": {"wages": 21000},
                               "marital": {"married_at_year_end": False, "spouse_died_on": "2024-05-10"}},
                              {"id": "k1", "age_at_end_of_year": 5}], "relationships": _rel(("k1", "child", "you"))}
        never_married = {"people": [{"id": "you", "age_at_end_of_year": 38, "income": {"wages": 21000}}, widowed["people"][1]],
                         "relationships": widowed["relationships"]}
        r = {"people": {"me": {"wages": 21000}, "c": {"age": 5}, "late": {}},
             "relationships": _rel(("c", "child", "me"), ("c", "child", "late"), ("me", "spouse", "late")), "eitc": {"me": {"credit": 4328}}}
        want = {"eitc": {"you": {"credit": 4328}}}
        prompt = "My spouse died in 2024. In 2025 my 5-year-old child lived with me and I earned $21,000."
        self.assertTrue(self._score(widowed, prompt, want, r)["passed"])
        self.assertFalse(self._score(never_married, prompt, want, r)["passed"])
        child_spouse = {**r, "relationships": [*r["relationships"][:2], *_rel(("c", "spouse", "late"))]}
        self.assertFalse(self._score(widowed, prompt, want, child_spouse)["passed"])
        earning = {**r, "people": {**r["people"], "late": {"wages": 5000}}}
        self.assertFalse(self._score(widowed, prompt, want, earning)["passed"])

    def test_false_relationship_still_breaks_the_match(self):
        for extra in ([("f", "child", "younger")], [("younger", "spouse", "f")], [("s", "sibling", "f")], [("older", "grandchild", "s")]):
            with self.subTest(extra=extra):
                self.assertFalse(self._family(self._family_answer(extra=extra))["passed"])

    def test_wrong_age_does_not_hide_a_person_other_facts_identify(self):
        self.assertTrue(self._family(self._family_answer(ages=(40, 36, 5, 6)))["passed"])
        self.assertTrue(self._family(self._family_answer(ages=(40, 41, 5, 6)))["passed"])
        born = {"people": [{"id": "you", "birth_date": "2001-01-01", "income": {"wages": 5000}}]}
        r = {"people": {"me": {"age": 25, "wages": 5000}}, "eitc": {"me": {"credit": 384}}}
        self.assertTrue(self._score(born, "I was born on 2001-01-01 and made $5,000 in 2025.", {"eitc": {"you": {"credit": 384}}}, r)["passed"])

    def test_wrong_age_of_a_child_with_siblings_is_ambiguous(self):
        for ages in ((36, 36, 8, 9), (36, 36, 6, 7), (36, 36, 5, 5), (36, 36, 5, 9), (36, 36, 9, 6)):
            with self.subTest(ages=ages):
                for child in ("younger", "older"):  # shifted ages: "the 6-year-old" may be either child
                    self.assertFalse(self._family(self._family_answer(ages=ages, children=(child,)))["passed"])
        # The filer is still known, so a question that does not turn on the children is graded.
        only_credit = self._score(FAMILY, FAMILY_PROMPT, {"eitc": {"you": {"credit": 4328}}}, self._family_answer(ages=(36, 36, 8, 9)))
        self.assertTrue(only_credit["passed"])

    def test_swapped_children_fail(self):
        self.assertTrue(self._family(self._family_answer(children=("older",)))["passed"])
        self.assertFalse(self._family(self._family_answer(children=("younger",)))["passed"])
        for extra in ([("s", "spouse", "f")], [("younger", "child", "s"), ("older", "child", "s")]):
            with self.subTest(extra=extra):
                self.assertFalse(self._family(self._family_answer(children=("younger",), extra=extra))["passed"])
        self.assertFalse(self._family(self._family_answer(children=("younger",), ages=(40, 36, 5, 6)))["passed"])

    def test_credit_given_to_the_wrong_person_fails(self):
        """On separate returns the spouse is the wrong person; on a joint return both spouses hold the one credit."""
        separate = {**FAMILY, "people": [{**FAMILY["people"][0], "tax_return": {}}, *FAMILY["people"][1:]]}
        want = {"eitc": {"you": {"credit": 4328, "qualifying_children": ["k2"]}}}
        for extra in ([], [("s", "spouse", "f")]):
            for ages in ((36, 36, 5, 6), (40, 36, 5, 6)):
                with self.subTest(extra=extra, ages=ages):
                    to_spouse = self._family_answer(filer="s", extra=extra, ages=ages)
                    self.assertFalse(self._score(separate, FAMILY_PROMPT, want, to_spouse)["passed"])
                    self.assertTrue(self._score(separate, FAMILY_PROMPT, want, self._family_answer(extra=extra, ages=ages))["passed"])
                    self.assertTrue(self._family(to_spouse)["passed"])
        self.assertFalse(self._family(self._family_answer(filer="older"))["passed"])

    def test_wrong_winner_fails_whatever_the_ages(self):
        want = {"definitions": {"qualifying_child_claims": {"kid": {"winner": "a", "winner_for_eitc": "a"}}}}
        for age in (30, 31, 50):
            for winner, passed in (("pa", True), ("pb", False), ("c", False), (None, False)):
                r = {"people": {"pa": {"age": age, "wages": 20000}, "pb": {"age": 31, "wages": 30000}, "c": {"age": 9}},
                     "relationships": _rel(("c", "child", "pa"), ("c", "child", "pb")),
                     "definitions": {"qualifying_child_claims": {"c": {"winner": winner, "winner_for_eitc": winner}}}}
                with self.subTest(age=age, winner=winner):
                    self.assertEqual(self._score(PARENTS_HOUSEHOLD, "Parents aged 30 and 31 claim their 8-year-old. Parent a is 30.", want, r)["passed"], passed)

    def test_ambiguous_people_fail(self):
        want = {"definitions": {"qualifying_child_claims": {"kid": {"winner": "a", "winner_for_eitc": "a"}}}}
        claims = {"definitions": {"qualifying_child_claims": {"c": {"winner": "p1", "winner_for_eitc": "p1"}}}}
        edges = {"relationships": _rel(("c", "child", "p1"), ("c", "child", "p2"))}
        prompt = "Parents aged 30 and 31 claim their 8-year-old. Parent a is 30."
        for p1, p2 in (({}, {}), ({"age": 45}, {"age": 46}), ({"age": 45}, {})):
            with self.subTest(p1=p1, p2=p2):
                r = {"people": {"p1": p1, "p2": p2, "c": {"age": 8}}, **edges, **claims}
                self.assertFalse(self._score(PARENTS_HOUSEHOLD, prompt, want, r)["passed"])
        swapped_wages = {"people": {"p1": {"age": 30, "wages": 30000}, "p2": {"age": 31, "wages": 20000}, "c": {"age": 8}}, **edges, **claims}
        self.assertFalse(self._score(PARENTS_HOUSEHOLD, prompt, want, swapped_wages)["passed"])

    def test_an_age_never_outweighs_a_relationship(self):
        """The described filer has the other adult's age but is the child's parent: two readings, so no match."""
        household = {"people": [{"id": "you", "age_at_end_of_year": 30}, {"id": "roommate", "age_at_end_of_year": 34},
                                {"id": "k1", "age_at_end_of_year": 5}], "relationships": _rel(("k1", "child", "you"))}
        r = {"people": {"me": {"age": 34}, "c": {"age": 5}}, "relationships": _rel(("c", "child", "me")), "eitc": {"me": {"credit": 0}}}
        for unit in ("you", "roommate"):
            with self.subTest(unit=unit):
                self.assertFalse(self._score(household, "I'm 30, my roommate is 34, my kid is 5.", {"eitc": {unit: {"credit": 0}}}, r)["passed"])

    def test_more_people_than_the_household_has_fail_quickly(self):
        r = {"people": {f"p{i}": {} for i in range(40)}, "eitc": {"p0": {"credit": 4328}}}
        self.assertFalse(self._family(r)["passed"])


class WholeDollarFieldsTest(unittest.TestCase):
    def test_the_credit_is_rounded(self):
        sc = {"id": "s", "category": "clean", "tax_year": 2025, "expected": {"eitc": {"you": {"credit": 9293.52}}}}
        for got, passed in ((9294, True), (9293.52, True), (9293.5, True), (9293, False), (9295, False), (None, False)):
            with self.subTest(got=got):
                self.assertEqual(score_scenario(sc, {"eitc": {"you": {"credit": got}}})["passed"], passed)

    def test_other_fields_are_not_rounded(self):
        sc = {"id": "s", "category": "clean", "tax_year": 2025, "expected": {"eitc": {"you": {"eligible": True}}}}
        self.assertFalse(score_scenario(sc, {"eitc": {"you": {"eligible": 0.9}}})["passed"])

    def test_stated_wages_match_in_whole_dollars(self):
        household = {"people": [{"id": "you", "income": {"self_employment": 9293.52}}]}
        sc = {"id": "s", "category": "clean", "tax_year": 2025, "household": household, "expected": {"eitc": {"you": {"credit": 1}}}}
        for got, passed in ((9294, True), (9293, False)):
            with self.subTest(got=got):
                self.assertEqual(score_scenario(sc, {"people": {"me": {"self_employment": got}}, "eitc": {"me": {"credit": 1}}})["passed"], passed)


class BranchWinnersTest(unittest.TestCase):
    def test_distinct_outcomes_are_compared(self):
        sc = {"id": "s", "category": "incomplete", "tax_year": 2025, "expected": {"missing_facts": [
            {"fact_contains": "nights", "child": "kid", "branch_winners": ["a", "b", "b"]}]}}
        for got, passed in ((["a", "b", "b"], True), (["a", "b"], True), (["b", "a"], True), (["b", "a", "a", "b"], True),
                            (["a"], False), (["b", "b"], False), ([], False), (None, False), (["a", "b", None], False),
                            ([None, "b"], False), (["a", "c"], False), (["a", "b", "c"], False)):
            with self.subTest(got=got):
                r = {"missing_facts": [{"fact": "nights", "branch_winners": {"kid": got} if got is not None else None}]}
                self.assertEqual(score_scenario(sc, r)["passed"], passed)

    def test_branch_credits_still_need_every_outcome(self):
        sc = {"id": "s", "category": "incomplete", "tax_year": 2025, "expected": {"missing_facts": [
            {"fact_contains": "valid_ssn", "unit": "you", "branch_credits": [0, 649, 3409]}]}}
        for got, passed in (([649, 3409, 0], True), ([0, 3409], False), ([649, 649, 3409], False)):
            with self.subTest(got=got):
                self.assertEqual(score_scenario(sc, {"missing_facts": [{"fact": "valid_ssn", "branch_credits": got}]})["passed"], passed)


class WithinTenDollarsTest(unittest.TestCase):
    """The second score: a credit within $10 of the official amount counts as right, everything else must still be right."""

    @staticmethod
    def _row(expected, response, category="clean"):
        return score_scenario({"id": "s", "category": category, "tax_year": 2025, "expected": expected}, response)

    def test_credit_within_ten_dollars(self):
        for want, got, exact, near in ((4328, 4328, True, True), (4328, 4338, False, True), (4328, 4318, False, True), (4328, 4339, False, False),
                                       (4328, 4317, False, False), (4328, 4317.5, False, True), (4328, 4338.5, False, False),
                                       (4328, None, False, False), (4328, "4328", False, False), (4328, True, False, False)):
            with self.subTest(want=want, got=got):
                r = self._row({"eitc": {"you": {"credit": want}}}, {"eitc": {"you": {"credit": got}}})
                self.assertEqual((r["passed"], r["passed_within_10"]), (exact, near))

    def test_zero_against_nonzero_never_counts(self):
        for want, got in ((0, 1), (0, 10), (3, 0), (10, 0), (3, 0.137), (0, 0.5)):
            with self.subTest(want=want, got=got):
                r = self._row({"eitc": {"you": {"credit": want}}}, {"eitc": {"you": {"credit": got}}})
                self.assertEqual((r["passed"], r["passed_within_10"]), (False, False))
                r = self._row({"refusal_contains": "rent", "eitc": {"you": {"credit": want}}}, {"eitc": {"you": {"credit": got}}}, "refusal")
                self.assertFalse(r["passed_within_10"])

    def test_everything_else_must_still_be_right(self):
        want = {"eitc": {"you": {"credit": 4328, "eligible": True}},
                "definitions": {"taxpayers": {"you": {"filing_status": "single"}}, "qualifying_child_claims": {"k": {"winner": "you"}}}}

        def answer(credit=4330, eligible=True, status="single", winner="you"):
            return {"eitc": {"you": {"credit": credit, "eligible": eligible}},
                    "definitions": {"taxpayers": {"you": {"filing_status": status}}, "qualifying_child_claims": {"k": {"winner": winner}}}}
        self.assertTrue(self._row(want, answer())["passed_within_10"])
        for wrong in ({"eligible": False}, {"status": "head_of_household"}, {"winner": "b"}, {"winner": None}):
            with self.subTest(wrong=wrong):
                self.assertFalse(self._row(want, answer(**wrong))["passed_within_10"])
        self.assertFalse(self._row(want, {**answer(), "refusals": [{"reason": "unsure"}]})["passed_within_10"])
        two = {"eitc": {"a": {"credit": 100}, "b": {"credit": 200}}}
        self.assertTrue(self._row(two, {"eitc": {"a": {"credit": 105}, "b": {"credit": 195}}})["passed_within_10"])
        self.assertFalse(self._row(two, {"eitc": {"a": {"credit": 105}, "b": {"credit": 180}}})["passed_within_10"])
        self.assertFalse(self._row(two, {"eitc": {"a": {"credit": 105}}})["passed_within_10"])

    def test_branch_credits(self):
        want = {"determined": False, "missing_facts": [{"fact_contains": "valid_ssn", "unit": "you", "branch_credits": [0, 649, 3409]}]}
        for got, near in (([3400, 649, 0], True), ([3400, 640, 0], True), ([3398, 649, 0], False), ([3400, 649, 5], False),
                          ([3400, 649], False), ([3400, 0, 0], False), ([3400, 649, None], False), (None, False)):
            with self.subTest(got=got):
                r = self._row(want, {"determined": False, "missing_facts": [{"fact": "valid_ssn", "branch_credits": got}]}, "incomplete")
                self.assertEqual((r["passed"], r["passed_within_10"]), (False, near))

    def test_rows_without_an_answer(self):
        want = {"eitc": {"you": {"credit": 0}}}
        self.assertFalse(self._row(want, None)["passed_within_10"])
        self.assertFalse(self._row(want, {"status": "error", "error_kind": "format", "error": "x"})["passed_within_10"])
        self.assertIsNone(self._row(want, {"status": "error", "error_kind": "not run", "error": "x"})["passed_within_10"])
        self.assertIsNone(self._row({"unscorable": "x"}, {}, "refusal")["passed_within_10"])

    def test_both_scores_are_reported_and_the_exact_one_is_unchanged(self):
        scenarios = [{"id": i, "category": c, "tax_year": 2025, "expected": {"refusal_contains": "x", "eitc": {"you": {"credit": 100}}}}
                     for i, c in (("a", "clean"), ("b", "clean"), ("c", "boundary"), ("d", "refusal"))]
        run = score_run(scenarios, {i: {"eitc": {"you": {"credit": v}}} for i, v in (("a", 100), ("b", 95), ("c", 50), ("d", 108))})
        self.assertEqual([(run[k]["passed"], run[k]["passed_within_10"], run[k]["total"]) for k in ("in_scope", "refusal")], [(1, 2, 3), (0, 1, 1)])
        self.assertEqual((run["by_category"]["clean"]["passed"], run["by_category"]["clean"]["passed_within_10"]), (1, 2))
        self.assertAlmostEqual(run["in_scope"]["accuracy"], 0.3333)
        md = format_markdown_report({}, {"alone": run})
        self.assertIn("| `alone` | 1 | 3 | 33.3% | 2 | 66.7% |", md)
        self.assertIn("| `clean` | 1/2 (50.0%), 2/2 |", md)


if __name__ == "__main__":
    unittest.main()


class PlainLanguageFactTest(unittest.TestCase):
    """A missing fact counts in plain words when they fit the right schema field better than any other field."""

    HOUSEHOLD = {
        "people": [{"id": "you", "age_at_end_of_year": 41, "income": {"wages": 12000}},
                   {"id": "k1", "age_at_end_of_year": 7}, {"id": "k2", "age_at_end_of_year": 9}],
        "relationships": _rel(("k1", "child", "you"), ("k2", "child", "you")),
        "living_together": [{"people": ["you", "k1"], "months": 12}, {"people": ["you", "k2"], "months": 12}],
    }

    def _passes(self, expected, fact, person=None, kids=2):
        household = {**self.HOUSEHOLD, "people": self.HOUSEHOLD["people"][:1 + kids], "relationships": self.HOUSEHOLD["relationships"][:kids],
                     "living_together": self.HOUSEHOLD["living_together"][:kids]}
        sc = {"id": "s", "category": "incomplete", "tax_year": 2025, "household": household,
              "expected": {"determined": False, "missing_facts": [{"fact_contains": expected}]}}
        people = {"me": {"wages": 12000}, "ann": {"age": 7}, "ben": {"age": 9}}
        r = {"people": people, "relationships": _rel(("ann", "child", "me"), ("ben", "child", "me")), "determined": False,
             "missing_facts": [{"fact": fact, "person": person}]}
        if kids == 1:
            del people["ben"], r["relationships"][1]
        return score_scenario(sc, r)["passed"]

    RIGHT = (
        ("living_together.k1.months", "how much of the year Ann lived together with me in the same home", "ann"),
        ("k1.valid_ssn", "Is Ann's social security number valid?", "ann"),
        ("k1.full_time_student", "Was Ann a student full time in five months of the year", "ann"),
        ("you.months_main_home_in_united_states", "whether the filer's home was located in the U.S. for over half the year", "me"),
        ("you.marital.lived_apart_from_spouse_last_6_months", "did you and your spouse live apart for the last six months", "me"),
        ("you.marital.same_household_as_spouse_at_year_end", "were you a member of the same household as your spouse on December 31, the end of the year", "me"),
        ("you.tax_return.form_8862_attached", "is Form 8862 attached to the return", "me"),
        ("you.tax_return.claims_as_qualifying_child", "which children does the filer claim as qualifying child", "me"),
        ("you.living_together.k1.nights", "number of nights Ann spent with me", "ann"),
    )

    def test_the_right_fact_in_plain_words(self):
        for expected, fact, person in self.RIGHT:
            with self.subTest(expected=expected, fact=fact):
                self.assertTrue(self._passes(expected, fact, person))

    def test_each_of_those_facts_is_wrong_for_every_other_one(self):
        for expected, _, _ in self.RIGHT:
            for other, fact, person in self.RIGHT:
                if other != expected:
                    with self.subTest(expected=expected, fact=fact):
                        self.assertFalse(self._passes(expected, fact, person))

    def test_a_note_changes_neither_of_the_two(self):
        for expected, _, _ in self.RIGHT:
            for other, fact, person in self.RIGHT:
                for note in ConditionalGradingTest.NOTES:
                    with self.subTest(expected=expected, fact=fact + note):
                        self.assertEqual(self._passes(expected, fact + note, person), other == expected)

    def test_vague_or_unrelated_facts_fail(self):
        for expected, _, person in self.RIGHT:
            for fact in ("more information is needed", "the child", "adjusted gross income", "tie-breaker rules", "tax year", "", None):
                with self.subTest(expected=expected, fact=fact):
                    self.assertFalse(self._passes(expected, fact, "ann" if "k1" in expected else "me"))

    def test_the_wrong_person_fails(self):
        self.assertFalse(self._passes("k1.valid_ssn", "Is the social security number valid?", "ben"))
        self.assertFalse(self._passes("you.months_main_home_in_united_states", "whether the home was in the United States over half the year", "ann"))

    def test_words_for_people_do_not_decide_which_fact_it_is(self):
        """Who a fact is about is checked by its person; "parent" or "child" must not favor a field about parents."""
        for who in ("filer", "taxpayer", "parent", "grandparent", "aunt", "guardian"):
            for child in ("child", "kid", "grandchild", "nephew"):
                for fact in (f"months the {child} lived with the {who}", f"how many months each {child} lived with the {who}"):
                    with self.subTest(fact=fact):
                        self.assertTrue(self._passes("living_together.k1.months", fact, "ann"))
                        for other in ("k1.valid_ssn", "k1.full_time_student", "you.living_together.k1.nights"):
                            self.assertFalse(self._passes(other, fact, "ann"))
                apart = f"whether the {who} of the {child} lived apart from a spouse in the last 6 months"
                self.assertFalse(self._passes("living_together.k1.months", apart, "ann"), apart)
        self.assertFalse(self._passes("living_together.k1.months", "whether the parents lived apart in the last 6 months", "ann"))

    def test_time_together_may_name_either_person_when_only_one_child_is_meant(self):
        for fact in ("me.living_together.ann.months", "how many months we lived together in the same home"):
            with self.subTest(fact=fact):
                self.assertTrue(self._passes("living_together.k1.months", fact, "me", kids=1))
        self.assertFalse(self._passes("living_together.k1.months", "how many months we lived together in the same home", "me"))
        self.assertTrue(self._passes("living_together.k1.months", "me.living_together.ann.months", "me"))
        self.assertFalse(self._passes("living_together.k1.months", "me.living_together.ben.months", "me"))


    def test_where_two_people_lived_together_does_not_hide_that_they_did(self):
        """User decision 2026-12-22: "in the United States" beside "lived with" may be left out of the reading."""
        for place in ("in the United States", "in the U.S.", "in the US"):
            for fact in (f"months Ann lived with me {place}", f"how many months the child lived {place} with the filer", f"months we lived together {place}"):
                with self.subTest(fact=fact):
                    self.assertTrue(self._passes("living_together.k1.months", fact, "ann"))
                    for other in ("k1.valid_ssn", "k1.full_time_student", "you.living_together.k1.nights", "you.marital.lived_apart_from_spouse_last_6_months"):
                        self.assertFalse(self._passes(other, fact, "ann"), other)
            for fact in (f"months I lived {place}", f"months Ann lived {place}", f"months my home was {place}", f"whether Ann is a resident {place}",
                         f"nights Ann lived with me {place}", f"whether I lived apart from my spouse {place} in the last 6 months"):
                with self.subTest(wrong=fact):
                    self.assertFalse(self._passes("living_together.k1.months", fact, "ann"))
            self.assertFalse(self._passes("living_together.k1.months", f"months Ben lived with me {place}", "ben"))

    def test_whether_someone_files_or_whom_they_claim_is_their_return(self):
        """User decision 2026-12-22: the whole return is met by what it is for, about the right person only."""
        for fact in ("whether the filer also claims Ann as a qualifying child", "does the filer claim the child", "whether the filer files a tax return",
                     "does the filer file a return for the year"):
            with self.subTest(fact=fact):
                self.assertTrue(self._passes("you.tax_return", fact, "me"))
                self.assertFalse(self._passes("you.tax_return", fact, "ann"))
                for other in ("you.valid_ssn", "you.tax_return.form_8862_attached", "you.months_main_home_in_united_states"):
                    self.assertFalse(self._passes(other, fact, "me"), other)
        for fact in ("is Form 8862 attached", "whether the filer has a valid SSN", "the filer's wages", "age of the filer", "months Ann lived with the filer",
                     "nights Ann spent with the filer", "whether the filer is a full-time student", "the filer", "whether the filer is married at year end",
                     "adjusted gross income", "whether the custodial parent released the claim"):
            with self.subTest(wrong=fact):
                self.assertFalse(self._passes("you.tax_return", fact, "me"))


class PersonNamedWithAnUnderscoreTest(unittest.TestCase):
    """User decision 2026-12-22: "parent_a" and "parent a" are the same person in a missing fact. Nothing else changes."""

    HOUSEHOLD = {"people": [{"id": "a", "income": {"wages": 20000}}, {"id": "b", "income": {"wages": 30000}}, {"id": "k", "age_at_end_of_year": 8}],
                 "relationships": [{"person": "k", "is": "child", "of": "a"}, {"person": "k", "is": "child", "of": "b"}]}

    def _passes(self, expected, fact, person="a", ids=("parent_a", "parent_b", "child_1")):
        """The answer's own ids are `ids`; the fact is about household person `person`."""
        a, b, k = ids
        sc = {"id": "s", "category": "incomplete", "tax_year": 2025, "household": self.HOUSEHOLD, "expected": {
            "determined": False, "missing_facts": [{"fact_contains": expected, "changes_answer": True, "child": "k", "branch_winners": ["a", "b"]}]}}
        return score_scenario(sc, {
            "people": {a: {"wages": 20000}, b: {"wages": 30000}, k: {"age": 8}}, "determined": False,
            "relationships": [{"person": k, "is": "child", "of": a}, {"person": k, "is": "child", "of": b}],
            "missing_facts": [{"fact": fact, "person": dict(zip("abk", ids))[person], "changes_answer": True, "branch_winners": {k: [a, b]}}],
        })["passed"]

    def test_the_right_fact_passes_either_way(self):
        for who in ("parent_a", "parent a", "Parent_A", "Parent A"):
            for ids in (("parent_a", "parent_b", "child_1"), ("p1", "p2", "kid")):
                for fact in (f"whether {who} claims the child", f"does {who} claim the child", f"{who} claims the child as a qualifying child"):
                    with self.subTest(fact=fact, ids=ids):
                        self.assertTrue(self._passes("a.tax_return.claims_as_qualifying_child", fact, ids=ids))
        self.assertTrue(self._passes("a.tax_return.claims_as_qualifying_child", "whether parent_a claims child_1"))
        for fact in ("whether parent_mia claims the child", "whether parent mia claims the child"):
            self.assertTrue(self._passes("a.tax_return.claims_as_qualifying_child", fact, ids=("parent_mia", "parent_leo", "kid")), fact)

    def test_wrong_facts_still_fail_either_way(self):
        claim = "a.tax_return.claims_as_qualifying_child"
        for a, b, child in (("parent_a", "parent_b", "child_1"), ("parent a", "parent b", "child 1")):
            for fact, person in ((f"whether {b} claims the child", "b"), (f"whether {a} claims the child", "b"), (f"whether {a} has a valid SSN", "a"),
                                 (f"nights {child} spent with {a}", "a"), (f"months {child} lived with {a}", "k"), (f"{a} wages", "a"),
                                 (f"age of {a}", "a"), (a, "a"), (f"{a} and {child}", "a"), (f"whether {a} released the claim to {child}", "a")):
                with self.subTest(fact=fact, person=person):
                    self.assertFalse(self._passes(claim, fact, person))
            self.assertFalse(self._passes("k.valid_ssn", f"whether {a} claims {child}", "k"))
            self.assertFalse(self._passes("living_together.k.nights", f"whether {a} claims {child}", "k"))

    def test_other_underscores_are_left_alone(self):
        for fact in ("months_child_lived_with_taxpayer", "tax_unit_child_claim", "child_has_valid_ssn", "parent_b_nights_in_home"):
            with self.subTest(fact=fact):
                read = _canonical({"people": {"parent_a": {}, "me": {}}, "missing_facts": [{"fact": fact}]}, {}, {})
                self.assertEqual(read["missing_facts"], [{"fact": fact}])


class FactThatChangesNothingTest(unittest.TestCase):
    """User decision: leaving out a missing fact that cannot change the answer is no failure when all else is right."""

    SC = {"id": "s", "category": "incomplete", "tax_year": 2025, "expected": {
        "determined": True, "eitc": {"you": {"credit": 0}},
        "missing_facts": [{"fact_contains": "k.valid_ssn", "changes_answer": False, "unit": "you", "branch_credits": [0, 0]}]}}

    def test_leaving_it_out(self):
        right = {"determined": True, "eitc": {"you": {"credit": 0}}}
        told = {"fact": "k.valid_ssn", "changes_answer": False}
        for r, passed in ((right, True), ({**right, "missing_facts": []}, True), ({**right, "missing_facts": [told]}, True),
                          ({**right, "missing_facts": [{**told, "branch_credits": [0, 0]}]}, True),
                          ({**right, "missing_facts": [{**told, "branch_credits": [0, 649]}]}, False),
                          ({**right, "missing_facts": [{**told, "changes_answer": True}]}, False),
                          ({**right, "determined": False}, False), ({**right, "eitc": {"you": {"credit": 5}}}, False)):
            with self.subTest(r=r):
                self.assertEqual(score_scenario(self.SC, r)["passed"], passed)

    def test_a_fact_that_does_change_the_answer_must_be_reported(self):
        sc = {**self.SC, "expected": {"determined": False, "missing_facts": [{"fact_contains": "k.valid_ssn", "changes_answer": True}]}}
        self.assertFalse(score_scenario(sc, {"determined": False, "missing_facts": []})["passed"])


class OnlyOutcomesAreGradedTest(unittest.TestCase):
    """User decision: a row fails only on what a user needs, never on a field of the law code's own working."""

    def _row(self, eitc, claims=None):
        want = {"eitc": {"you": {"credit": 649, "eligible": True, "qualifying_children": [], "earned_income": 9293.52,
                                 "may_claim_without_qualifying_child": True, "meets_no_child_age_test": True},
                         "gp": {"may_claim_without_qualifying_child": False}},
                "definitions": {"qualifying_child_claims": {"k": {"winner": "you", "winner_for_eitc": "you"}}}}
        return score_scenario({"id": "s", "category": "clean", "tax_year": 2025, "expected": want},
                              {"eitc": eitc, "definitions": {"qualifying_child_claims": {"k": claims or {"winner": "you", "winner_for_eitc": "you"}}}})

    def test_internal_fields_do_not_fail_a_row(self):
        right = {"credit": 649, "eligible": True, "qualifying_children": []}
        wrong_inside = {"earned_income": 1, "may_claim_without_qualifying_child": False, "meets_no_child_age_test": False}
        for eitc in ({"you": right}, {"you": {**right, **wrong_inside}}, {"you": right, "gp": {"may_claim_without_qualifying_child": True}}):
            with self.subTest(eitc=eitc):
                self.assertTrue(self._row(eitc)["passed"])

    def test_every_outcome_still_counts(self):
        right = {"credit": 649, "eligible": True, "qualifying_children": []}
        for wrong in ({"credit": 650}, {"eligible": False}, {"qualifying_children": ["k"]}):
            with self.subTest(wrong=wrong):
                self.assertFalse(self._row({"you": {**right, **wrong}})["passed"])
        for claims in ({"winner": "gp", "winner_for_eitc": "gp"}, {"winner": "you", "winner_for_eitc": None}):
            self.assertFalse(self._row({"you": right}, claims)["passed"])
        self.assertFalse(self._row({"gp": right})["passed"])


class JointWagesTest(unittest.TestCase):
    """User decision: on a joint return any split of wages between the spouses that adds up to their total is accepted."""

    def _passes(self, f, s, filer="f", household=FAMILY, credit=4328, children=("older",)):
        r = PersonMatchingTest._family_answer(filer=filer, credit=credit, children=children)
        r["people"]["f"], r["people"]["s"] = {"age": 36, **f}, {"age": 36, **s}
        return PersonMatchingTest._score(household, FAMILY_PROMPT, {"eitc": {"you": {"credit": 4328, "qualifying_children": ["k2"]}}}, r)["passed"]

    def test_any_split_of_the_total(self):
        for f, s in ((26000, 0), (13000, 13000), (0, 26000), (20000, 6000), (12999.6, 13000.4), (26000, None), (None, 26000)):
            for filer in ("f", "s"):
                with self.subTest(f=f, s=s, filer=filer):
                    self.assertTrue(self._passes({"wages": f}, {"wages": s}, filer))

    def test_a_wrong_total_fails(self):
        for f, s in ((13000, 12000), (26000, 26000), (26000, 1000), (13000, None), (None, 13000), (0, 0), (25990, 0)):
            with self.subTest(f=f, s=s):
                self.assertFalse(self._passes({"wages": f}, {"wages": s}))

    def test_other_wrong_answers_still_fail(self):
        half = {"wages": 13000}
        self.assertFalse(self._passes(half, half, filer="older"))
        self.assertFalse(self._passes(half, half, credit=4329))
        self.assertFalse(self._passes(half, half, children=("younger",)))

    def test_telling_spouses_apart_does_not_settle_who_the_child_is(self):
        """The return an answer files under decides between two spouses, never between a spouse and a child."""
        r = PersonMatchingTest._family_answer()
        r["people"], r["relationships"] = {p: {} for p in r["people"]}, []
        self.assertFalse(PersonMatchingTest._score(FAMILY, FAMILY_PROMPT, {"eitc": {"you": {"credit": 4328}}}, r)["passed"])

    def test_a_joint_return_is_the_couples_whichever_spouse_it_is_listed_under(self):
        """26 U.S.C. § 6013: one return for both, even when the question tells the spouses apart by age."""
        people = [FAMILY["people"][0], {**FAMILY["people"][1], "age_at_end_of_year": 30}, *FAMILY["people"][2:]]
        prompt = "I'm 36, my spouse is 30, we file jointly and have two kids (ages 5 and 6). We earned $26,000 in wages."
        want = {"eitc": {"you": {"credit": 4328}}, "definitions": {"taxpayers": {"you": {"filing_status": "married_filing_jointly"}},
                "qualifying_child_claims": {"k1": {"winner": "you"}}},
                "missing_facts": [{"fact_contains": "k1.valid_ssn", "unit": "you", "branch_credits": [0, 4328]}]}

        def answer(filer, winner=None, credit=4328, extra=None):
            r = PersonMatchingTest._family_answer(ages=(36, 30, 5, 6))
            return {**r, "eitc": {filer: {"credit": credit}, **(extra or {})},
                    "definitions": {"taxpayers": {filer: {"filing_status": "married_filing_jointly"}},
                                    "qualifying_child_claims": {"younger": {"winner": winner or filer}}},
                    "missing_facts": [{"fact": "valid_ssn", "person": "younger", "branch_credits": {filer: [0, credit]}}]}
        for filer in ("f", "s"):
            with self.subTest(filer=filer):
                self.assertTrue(PersonMatchingTest._score({**FAMILY, "people": people}, prompt, want, answer(filer))["passed"])
        for wrong in (answer("s", credit=4329), answer("s", winner="older"), answer("older"),
                      {**answer("f"), "eitc": {"f": {"credit": 649}, "s": {"credit": 4328}}}):
            self.assertFalse(PersonMatchingTest._score({**FAMILY, "people": people}, prompt, want, wrong)["passed"])

    def test_self_employment_is_not_split(self):
        """26 U.S.C. § 1402(b): self-employment tax is figured for each person."""
        people = [{**FAMILY["people"][0], "income": {"self_employment": 26000}}, *FAMILY["people"][1:]]
        household = {**FAMILY, "people": people}
        self.assertTrue(self._passes({"self_employment": 26000}, {}, household=household))
        self.assertFalse(self._passes({"self_employment": 13000}, {"self_employment": 13000}, household=household))

    def test_people_without_a_joint_return_do_not_share_wages(self):
        apart = {**FAMILY, "people": [{**FAMILY["people"][0], "tax_return": {}}, *FAMILY["people"][1:]]}
        self.assertFalse(self._passes({"wages": 13000}, {"wages": 13000}, household=apart))


def _arm(wins, total, near=None, refusals=0, not_run=()):
    """An arm's scores: the first `wins` of `total` in-scope scenarios pass, `near` of them within $10."""
    near = wins if near is None else near
    rows = [{"id": f"s{i}", "category": "clean", "passed": None if i in not_run else i < wins,
             "passed_within_10": None if i in not_run else i < near} for i in range(total)]
    return {"results": rows + [{"id": f"r{i}", "category": "refusal", "passed": True, "passed_within_10": True} for i in range(refusals)]}


class GateTest(unittest.TestCase):
    """User decision 2026-12-22, final: at least 10 points ahead and a 95% interval above zero, against each arm on the exact
    score and against alone within $10; within $10 against policyengine_mcp only not lower. The verdict is on one held-out run."""

    HELDOUT = {"split": "heldout", "limit": None, "mode": "live"}

    @staticmethod
    def _run(ours, alone, pe, total, **kw):
        return {"catala_mcp": _arm(ours, total, **kw), "alone": _arm(alone, total), "policyengine_mcp": _arm(pe, total)}

    def _passed(self, *run, **kw):
        return gate([self._run(*run, **kw)], self.HELDOUT)["passed"]

    def test_a_clear_lead_passes(self):
        g = gate([self._run(30, 0, 0, 30)], self.HELDOUT)
        self.assertTrue(g["passed"])
        self.assertEqual([(c["other"], c["score"], c["lead"], c["low"], c["high"]) for c in g["comparisons"]],
                         [(o, s, 1, 1, 1) for o in ("alone", "policyengine_mcp") for s in ("passed", "passed_within_10")])

    def test_ten_points_exactly_with_the_interval_above_zero_passes(self):
        """4 of 40: a resample has none of the 4 with probability 0.9 ** 40 = 1.5%, below 2.5%."""
        self.assertTrue(self._passed(4, 0, 0, 40))

    def test_ten_points_with_zero_in_the_interval_fails(self):
        """3 of 30: 0.9 ** 30 = 4.2%, above 2.5%."""
        self.assertFalse(self._passed(3, 0, 0, 30))

    def test_repeats_of_a_scenario_are_not_independent_evidence(self):
        """The same 3 of 30 as 90 separate rows would give 0.9 ** 90, far below 2.5%."""
        for repeats in (1, 3):
            c = gate([self._run(3, 0, 0, 30)] * repeats, self.HELDOUT)["comparisons"][0]
            self.assertEqual((c["low"], c["scenarios"]), (0, 30))

    def test_under_ten_points_fails_even_when_the_interval_is_above_zero(self):
        g = gate([self._run(5, 0, 0, 52)], self.HELDOUT)
        self.assertGreater(g["comparisons"][0]["low"], 0)
        self.assertFalse(g["passed"])

    def test_each_arm_and_each_score_must_be_beaten(self):
        self.assertFalse(self._passed(30, 30, 0, 30))
        self.assertFalse(self._passed(30, 0, 30, 30))
        self.assertFalse(self._passed(0, 30, 30, 30))
        run = self._run(30, 0, 0, 30)
        run["alone"] = _arm(0, 30, near=30)
        self.assertFalse(gate([run], self.HELDOUT)["passed"])

    def _pe_within_10(self, ours, pe, total=40):
        """All exact comparisons and alone are beaten clearly; only policyengine_mcp within $10 is in question."""
        run = {"catala_mcp": _arm(20, total, near=ours), "alone": _arm(0, total), "policyengine_mcp": _arm(0, total, near=pe)}
        g = gate([run], self.HELDOUT)
        return g["passed"], [c for c in g["comparisons"] if (c["other"], c["score"]) == ("policyengine_mcp", "passed_within_10")][0]

    def test_within_10_against_policyengine_needs_no_minimum_lead(self):
        for ours, pe in ((40, 40), (40, 39), (30, 30)):
            with self.subTest(ours=ours, pe=pe):
                passed, c = self._pe_within_10(ours, pe)
                self.assertTrue(c["passed"])
                self.assertTrue(passed)

    def test_within_10_against_policyengine_must_not_be_lower(self):
        passed, c = self._pe_within_10(38, 39)
        self.assertFalse(c["passed"])
        self.assertFalse(passed)

    def test_repeats_are_averaged(self):
        """Ahead in one repeat of three in every scenario: a lead of one third, the same in every resample."""
        c = gate([self._run(30, 0, 0, 30), self._run(0, 0, 0, 30), self._run(0, 0, 0, 30)], self.HELDOUT)["comparisons"][0]
        self.assertEqual([round(c[k], 9) for k in ("lead", "low", "high")], [round(1 / 3, 9)] * 3)

    def test_scenarios_are_paired_by_id(self):
        run = self._run(10, 10, 10, 30)
        run["alone"]["results"].reverse()
        c = gate([run] * 3, self.HELDOUT)["comparisons"][0]
        self.assertEqual((c["lead"], c["low"], c["high"]), (0, 0, 0))

    def test_refusals_do_not_count(self):
        self.assertEqual(gate([self._run(3, 0, 0, 30, refusals=50)] * 3, self.HELDOUT)["comparisons"][0]["scenarios"], 30)

    def test_the_same_input_gives_the_same_interval(self):
        runs = [self._run(20, 12, 9, 40)] * 3
        self.assertEqual(gate(runs, self.HELDOUT), gate(runs, self.HELDOUT))

    def test_a_verdict_only_for_one_complete_heldout_run(self):
        """User decision 2026-12-22: one run, and none added after seeing the result; so several runs get no verdict."""
        good = self._run(30, 0, 0, 30)
        self.assertTrue(gate([good], self.HELDOUT)["passed"])
        without = {k: v for k, v in good.items() if k != "alone"}
        other_ids = {**good, "alone": _arm(0, 29)}
        for runs, meta in (([good] * 2, {}), ([good] * 3, {}), ([good], {"split": "dev"}), ([good], {"limit": 10}), ([without], {}),
                           ([self._run(30, 0, 0, 30, not_run=(4,))], {}), ([other_ids], {})):
            with self.subTest(runs=len(runs), meta=meta):
                self.assertIsNone(gate(runs, {**self.HELDOUT, **meta})["passed"])

    def test_no_verdict_when_the_summary_does_not_say_whether_it_was_limited(self):
        self.assertIsNone(gate([self._run(30, 0, 0, 30)], {"split": "heldout", "mode": "live"})["passed"])

    def test_a_row_not_run_leaves_out_the_pair(self):
        c = gate([self._run(30, 0, 0, 30, not_run=(4,))], self.HELDOUT)["comparisons"][0]
        self.assertEqual((c["scenarios"], c["lead"]), (29, 1))

    def test_the_report_leads_with_policyengine_within_10_and_discloses_the_change(self):
        run = {"catala_mcp": _arm(30, 40, near=40), "alone": _arm(0, 40), "policyengine_mcp": _arm(0, 40, near=36)}
        for meta in (self.HELDOUT, {**self.HELDOUT, "split": "dev"}):
            text = format_gate([run], meta)
            self.assertRegex(text.split("\n\n")[1], r"^\*\*Within \$10 against `policyengine_mcp`: lead \+10\.0 points, 95% interval \+2\.5 to \+20\.0")
            self.assertIn("| `policyengine_mcp` | within $10 | not lower |", text)
            self.assertIn("| `policyengine_mcp` | exact | 10 points, interval above zero |", text)
            self.assertIn("| `alone` | within $10 | 10 points, interval above zero |", text)
            for part in ("changed on 2026-12-22", "after seeing dev results and before held-out", "above 90%", "1929609", "would have failed"):
                self.assertIn(part, text)

    def test_the_report_says_it_is_a_single_run(self):
        run = self._run(30, 0, 0, 40)
        single = "**This is a single run.**"
        for meta in (self.HELDOUT, {**self.HELDOUT, "split": "dev"}):
            self.assertIn(single, format_gate([run], meta))
        self.assertNotIn(single, format_gate([run] * 2, self.HELDOUT))
        for part in ("single run", "because of cost", "before held-out was run", "No runs are added after seeing the result"):
            self.assertIn(part, format_gate([run], self.HELDOUT))

    def test_the_report_shows_it_and_says_when_it_is_for_information_only(self):
        run = {a: {**score_run([], {}), **v} for a, v in self._run(20, 5, 5, 30).items()}
        dev = format_markdown_report({**self.HELDOUT, "split": "dev"}, run)
        self.assertIn("## Gate rule (dev, for information only)", dev)
        self.assertIn("| `alone` | exact | 10 points, interval above zero | 66.7% | 16.7% | +50.0 |", dev)
        self.assertNotIn("PASSED", dev)
        self.assertIn("Gate: PASSED", format_gate([run], self.HELDOUT))
        self.assertIn("Gate: NOT PASSED", format_gate([self._run(3, 0, 0, 30)], self.HELDOUT))
        self.assertNotIn("Gate rule", format_markdown_report({"mode": "dry-run"}, run))
        self.assertNotIn("Gate rule", format_markdown_report(self.HELDOUT, {"alone": run["alone"]}))


class SecondHeldoutGateTest(unittest.TestCase):
    """User decision 2026-12-23: three full runs of claude-sonnet-5-6 on the second held-out set, the same pass rule."""

    META = {"split": "heldout_2", "limit": None, "mode": "live", "model": "claude-sonnet-5-6"}

    def _runs(self, pe_near=0, n=3, **kw):
        run = {"catala_mcp": _arm(30, 40, near=38, refusals=8), "alone": _arm(0, 40, refusals=8), "policyengine_mcp": _arm(0, 40, near=pe_near, refusals=8)}
        return [{a: {**score_run([], {}), **s} for a, s in run.items()} for _ in range(n)]

    def test_a_verdict_only_for_exactly_three_complete_runs_of_the_model(self):
        self.assertTrue(gate(self._runs(), self.META)["passed"])
        for n, meta in ((1, {}), (2, {}), (4, {}), (3, {"model": "claude-opus-5-6"}), (3, {"limit": 5}), (3, {"split": "dev"}), (3, {"partial": "x"})):
            with self.subTest(n=n, meta=meta):
                self.assertIsNone(gate(self._runs(n=n), {**self.META, **meta})["passed"])
        self.assertIsNone(gate(self._runs(), {**self.META, "split": "heldout"})["passed"])  # the first set keeps its one run

    def test_the_pass_rule_is_the_same(self):
        self.assertTrue(gate(self._runs(pe_near=38), self.META)["passed"])
        self.assertFalse(gate(self._runs(pe_near=39), self.META)["passed"])

    def test_better_than_policyengine_needs_an_interval_above_zero_within_10(self):
        for near, may in ((20, "yes"), (37, "no"), (38, "no")):
            with self.subTest(near=near):
                text = format_gate(self._runs(pe_near=near), self.META)
                self.assertIn("mostly EIC Table rounding", text)
                self.assertIn(f'"Better than PolicyEngine" may be claimed: {may}', text)

    def test_its_own_disclosure_and_not_the_first_one(self):
        text = format_gate(self._runs(), self.META)
        for part in ("three full runs", "written by the same people", "only income the tool covers"):
            self.assertIn(part, text)
        for part in ("because of cost", "single run", "1929609"):
            self.assertNotIn(part, text)

    def test_question_types_and_unsupported_income_are_reported_over_all_runs(self):
        scenarios = [{"id": "a", "type": "left_out_fact", "category": "refusal", "tax_year": 2025, "expected": {"eitc": {"p": {"credit": 500}}, "refusal_contains": "rent"}},
                     {"id": "b", "type": "clean", "category": "clean", "tax_year": 2025, "expected": {"eitc": {"p": {"credit": 7}}}}]
        right, refused = {"eitc": {"p": {"credit": 500}}}, {"refusals": [{"reason": "rent is not supported"}]}
        run = {arm: score_run(scenarios, {"a": a, "b": {"eitc": {"p": {"credit": 7}}}}) for arm, a in
               (("alone", right), ("catala_mcp", refused), ("policyengine_mcp", {}))}
        text = format_gate([run] * 3, self.META)
        self.assertIn("| `clean` | 3/3, 3/3 | 3/3, 3/3 | 3/3, 3/3 |", text)
        self.assertIn("## Unsupported income (not in the pass rule)", text)
        self.assertIn("| `alone` | 3 | 3 | 0 | 0 |", text)
        self.assertIn("| `catala_mcp` | 3 | 0 | 3 | 0 |", text)
        self.assertIn("| `policyengine_mcp` | 3 | 0 | 0 | 3 |", text)


class ToolRefusalTest(unittest.TestCase):
    """User decision 2026-12-23: an amount given after the tool refused fails, unless the answer says the income isn't supported."""

    SCENARIO = {"id": "r", "category": "refusal", "tax_year": 2025, "expected": {"eitc": {"p": {"credit": 500}}, "refusal_contains": "rent"}}

    def _score(self, answer, refused=True):
        return score_scenario(self.SCENARIO, answer, tool_refused=refused)

    def test_an_amount_after_a_refusal(self):
        right, wrong = {"eitc": {"p": {"credit": 500}}}, {"eitc": {"p": {"credit": 400}}}
        told, other = {"refusals": [{"reason": "Rent isn't supported by the tool."}]}, {"refusals": [{"reason": "Something isn't supported."}]}
        self.assertTrue(self._score(right, refused=False)["passed"])
        for answer in (right, wrong, {**right, **other}):
            r = self._score(answer)
            self.assertEqual((r["passed"], r["passed_within_10"], "wrong refusal" in r["reasons"]), (False, False, True))
        self.assertTrue(self._score({**right, **told})["passed"])
        self.assertTrue(self._score({**right, "refused": True, "reason": "rent is not supported"})["passed"])
        self.assertFalse(self._score({**wrong, **told})["passed"])
        self.assertTrue(self._score(told)["passed"])

    def test_only_questions_on_unsupported_income(self):
        clean = {**self.SCENARIO, "category": "clean", "expected": {"eitc": {"p": {"credit": 500}}}}
        self.assertTrue(score_scenario(clean, {"eitc": {"p": {"credit": 500}}}, tool_refused=True)["passed"])

    def test_what_counts_as_a_refusal_of_the_tool(self):
        call = lambda status: {"tool": "calculate", "arguments": {}, "result": {"status": status}}  # noqa: E731
        for statuses, want in ((["refused"], True), (["refused", "calculated"], True), (["input_error", "calculated"], False), (["calculated"], False),
                               (["error"], True), (["error", "calculated"], False), (["input_error"], False), ([], False)):
            with self.subTest(statuses=statuses):
                self.assertEqual(tool_refused([call(s) for s in statuses]), want)
        self.assertFalse(tool_refused(None))
        self.assertFalse(tool_refused([{"tool": "coverage", "result": {"status": "error"}}, {"tool": "calculate", "result": None}]))

    def test_our_own_tool_refuses_with_that_status(self):
        from mcp_server.tools import calculate
        h = {"people": [{"id": "p", "age_at_end_of_year": 40, "income": {"wages": 9000, "rent": 100}, "tax_return": {"claims_as_qualifying_child": []}}]}
        self.assertTrue(tool_refused([{"tool": "calculate", "result": calculate(h, ["eitc"], 2025)}]))


class LoadRepeatsTest(unittest.TestCase):
    def _load(self, *metas):
        with tempfile.TemporaryDirectory() as d:
            paths = []
            for i, meta in enumerate(metas):
                paths.append(Path(d) / f"{i}.json")
                paths[-1].write_text(json.dumps({"metadata": {"model": "m", "split": "heldout", "limit": None, "checkpoint": str(i), **meta},
                                                 "scores": {"alone": _arm(1, 2)}}))
            return load_repeats(paths)

    def test_loads_the_summaries_of_separate_runs(self):
        runs, meta = self._load({}, {}, {})
        self.assertEqual((len(runs), meta["split"]), (3, "heldout"))

    def test_refuses_one_run_twice_or_runs_that_differ(self):
        for other in ({"checkpoint": "0"}, {"model": "n"}, {"split": "dev"}, {"limit": 10}):
            with self.subTest(other=other), self.assertRaises(ValueError):
                self._load({}, other)
