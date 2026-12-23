"""calculate never fills in a fact silently: a gap that can change the answer is missing, the rest is stated.

Every household here is constructed.
"""

import json
import unittest

from mcp_server.tools import calculate

BOTH = ["definitions", "eitc"]


def _home(kid=None, filer=None, living=({"people": ["ann", "bo"], "months": 12},), related=True, more=(), **ret):
    """Ann, single with wages, claims Bo."""
    h = {"people": [
        {"id": "ann", "age_at_end_of_year": 45, "income": {"wages": 15000},
         "tax_return": {"claims_as_qualifying_child": ["bo"], **ret}, **(filer or {})},
        {"id": "bo", "age_at_end_of_year": 8, **(kid or {})}, *more],
        "living_together": [dict(t) for t in living]}
    if related:
        h["relationships"] = [{"person": "bo", "is": "child", "of": "ann"}]
    return h


def _credits(entry, unit="ann"):
    return {b["result"]["eitc"]["units"][unit]["credit"] for b in entry["branches"]}


def _missing(r):
    """The missing facts other than support amounts, which are listed on every answer that depends on support."""
    return [m for m in r["missing_facts"] if not m["fact"].endswith(".support_received")]


def _credit(h, unit="ann", year=2025):
    return calculate(h, BOTH, year)["programs"]["eitc"]["units"][unit]["credit"]


class GapTest(unittest.TestCase):
    def _gap(self, h, *facts, programs=BOTH):
        """The one missing_facts entry naming every fact, on an undetermined answer."""
        r = calculate(h, programs, 2025)
        self.assertEqual((r["status"], r["determined"]), ("calculated", False), r["refusals"])
        found = [m for m in r["missing_facts"] if m["changes_answer"] and all(f in m["fact"] for f in facts)]
        self.assertEqual(len(found), 1, [m["fact"] for m in r["missing_facts"]])
        return r, found[0]

    def test_child_with_no_living_together_entry(self):
        """26 U.S.C. § 152(c)(1)(B): same principal place of abode for more than one-half of the year."""
        r, m = self._gap(_home(living=()), "ann.living_together.bo.months")
        self.assertIn("152(c)(1)(B)", m["legal_test"])
        self.assertEqual(_credits(m), {_credit(_home()), _credit(_home(living=[{"people": ["ann", "bo"], "months": 6}]))})
        self.assertIsNone(r["programs"]["eitc"]["units"]["ann"]["credit"])
        self.assertIn("example", m["how_to_supply"])

    def test_related_child_that_nobody_claims_and_has_no_living_entry(self):
        """26 U.S.C. § 152(c)(1)(B): the dropped entry matters whether or not the claim was also dropped."""
        h = _home(living=())
        del h["people"][0]["tax_return"]["claims_as_qualifying_child"]
        self._gap(h, "ann.living_together.bo.months")

    def test_claimed_child_with_no_relationship(self):
        """26 U.S.C. § 152(c)(2): the child must bear one of the listed relationships."""
        _, m = self._gap(_home(related=False), "bo.relationship.ann")
        self.assertIn("152(c)(2)", m["legal_test"])
        self.assertEqual(len(_credits(m)), 2)

    def test_relationship_and_home_both_absent_are_branched_together(self):
        """26 U.S.C. § 152(c)(1)(A)-(B): both tests must be met, so neither gap shows an effect alone."""
        _, m = self._gap(_home(related=False, living=()), "bo.relationship.ann", "ann.living_together.bo.months")
        self.assertIn(_credit(_home()), _credits(m))

    def test_two_children_without_homes_include_the_two_child_credit(self):
        """26 U.S.C. § 32(b): the credit depends on how many qualifying children there are."""
        def two(living):
            h = _home(living=living, more=[{"id": "cy", "age_at_end_of_year": 6}])
            h["people"][0]["tax_return"]["claims_as_qualifying_child"] = ["bo", "cy"]
            h["relationships"].append({"person": "cy", "is": "child", "of": "ann"})
            return h
        _, m = self._gap(two(()), "ann.living_together.bo.months", "ann.living_together.cy.months")
        full = _credit(two([{"people": ["ann", c], "months": 12} for c in ("bo", "cy")]))
        self.assertIn(full, _credits(m))
        self.assertIn(_credit(_home()), _credits(m))

    def test_unclaimed_child_living_with_the_filer_without_a_relationship(self):
        """26 U.S.C. § 152(c)(2): a child who lives with the filer may be theirs even when the claim is not given."""
        self._gap(_home(related=False, claims_as_qualifying_child=[]), "bo.relationship.ann")

    def test_joint_spouse_time_with_two_children_is_branched_together(self):
        """26 U.S.C. § 32(b), § 152(c)(1)(B): either spouse's time counts, for each child."""
        married = {"married_at_year_end": True}
        h = _home(joint_with="di", claims_as_qualifying_child=["bo", "cy"], filer={"marital": {**married, "spouse": "di"}},
                  living=[{"people": ["ann", c], "months": 4} for c in ("bo", "cy")],
                  more=[{"id": "cy", "age_at_end_of_year": 6},
                        {"id": "di", "age_at_end_of_year": 44, "income": {}, "marital": {**married, "spouse": "ann"}}])
        h["relationships"].append({"person": "cy", "is": "child", "of": "ann"})
        _, m = self._gap(h, "di.living_together.bo.months", "di.living_together.cy.months")
        for t in h["living_together"]:
            t["months"] = 12
        self.assertEqual(max(_credits(m)), _credit(h))

    def test_student_status_of_a_claimed_child_aged_19_to_23(self):
        """26 U.S.C. § 152(c)(3)(A)(ii): a student under 24 meets the age test."""
        _, m = self._gap(_home({"age_at_end_of_year": 20}), "bo.full_time_student")
        self.assertIn("152(c)(3)", m["legal_test"])
        self.assertEqual(len(_credits(m)), 2)

    def test_student_status_of_an_unclaimed_child_living_with_the_filer(self):
        """26 U.S.C. § 152(c)(3)(A)(ii): the claim list may be what was left out."""
        self._gap(_home({"age_at_end_of_year": 20}, claims_as_qualifying_child=[]), "bo.full_time_student")

    def test_disability_of_a_claimed_child_aged_24_or_more(self):
        """26 U.S.C. § 152(c)(3)(B): no age limit for the permanently and totally disabled."""
        r, m = self._gap(_home({"age_at_end_of_year": 24}), "bo.permanently_and_totally_disabled")
        self.assertNotIn("full_time_student", m["fact"])
        self.assertNotIn("full_time_student", json.dumps(r["missing_facts"]))

    def test_stated_student_status_is_not_missing(self):
        """26 U.S.C. § 152(c)(3)(A)(ii)."""
        r = calculate(_home({"age_at_end_of_year": 20, "full_time_student": True}), BOTH, 2025)
        self.assertTrue(r["determined"])

    def test_newborn_with_few_months_and_no_word_on_time_alive(self):
        """Pub. 501 (2025), p. 13: a child born in the year counts as living with you all year if with you all its life."""
        h = _home({"age_at_end_of_year": 0}, living=[{"people": ["ann", "bo"], "months": 3}])
        _, m = self._gap(h, "ann.living_together.bo.all_of_time_alive")
        self.assertEqual(len(_credits(m)), 2)

    def test_married_filing_separately_without_word_on_living_apart(self):
        """26 U.S.C. § 32(d)(2)(B)(iii)(I): living apart for the last 6 months lets a separated spouse claim."""
        h = _home(filer={"marital": {"married_at_year_end": True}})
        _, m = self._gap(h, "ann.marital.lived_apart_from_spouse_last_6_months")
        self.assertEqual(len(_credits(m)), 2)

    def test_separation_agreement_unstated_when_not_living_apart(self):
        """26 U.S.C. § 32(d)(2)(B)(iii)(II): a written agreement and separate households at year end also qualify."""
        h = _home(filer={"marital": {"married_at_year_end": True, "lived_apart_from_spouse_last_6_months": False}})
        self._gap(h, "ann.marital.written_separation_agreement")

    def test_widowed_without_word_on_a_joint_return_that_year(self):
        """26 U.S.C. § 2(a)(2)(B): a surviving spouse could have filed jointly for the year of death."""
        h = _home(filer={"marital": {"spouse_died_on": "2024-05-01"}})
        h["homes"] = [{"members": ["ann", "bo"], "upkeep_paid_by": {"ann": 9000}}]
        _, m = self._gap(h, "ann.marital.could_file_jointly_in_year_spouse_died")
        got = {b["result"]["definitions"]["taxpayers"]["ann"]["filing_status"] for b in m["branches"]}
        self.assertEqual(got, {"qualifying_surviving_spouse", "head_of_household"})

    def test_return_with_no_income_entry(self):
        """26 U.S.C. § 32(a)(1), (c)(2): the credit is a percentage of earned income, so none given is not zero."""
        h = _home()
        del h["people"][0]["income"]
        r = calculate(h, BOTH, 2025)
        m = next(m for m in r["missing_facts"] if m["fact"] == "ann.income")
        self.assertEqual((r["determined"], m["changes_answer"], m["branches"]), (False, True, []))
        self.assertIsNone(r["programs"]["eitc"]["units"]["ann"]["credit"])
        h["people"][0]["income"] = {}
        self.assertTrue(calculate(h, BOTH, 2025)["determined"])

    def test_a_gap_that_cannot_change_the_answer_is_stated_instead(self):
        """26 U.S.C. § 152(c)(3)(A): at 30, not disabled, the age test fails wherever the person lived."""
        h = _home({"age_at_end_of_year": 30, "permanently_and_totally_disabled": False}, living=())
        r = calculate(h, ["eitc"], 2025)
        self.assertTrue(r["determined"])
        self.assertIn("ann.living_together.bo.months", json.dumps(r["assumed"]))

    def test_an_unknown_fact_is_combined_with_a_gap(self):
        """26 U.S.C. § 32(c)(3)(D): the child's SSN decides only once the child lives with the filer."""
        _, m = self._gap(_home({"valid_ssn": None}, living=()), "bo.valid_ssn", "ann.living_together.bo.months")
        self.assertEqual(len(_credits(m)), 2)

    def test_too_many_outcomes_lists_the_facts_only(self):
        """User decision: list the missing facts instead of returning a huge result."""
        kids = [f"k{i}" for i in range(6)]
        h = {"people": [{"id": "ann", "age_at_end_of_year": 45, "income": {"wages": 15000},
                         "tax_return": {"claims_as_qualifying_child": kids}},
                        *({"id": k, "age_at_end_of_year": 5} for k in kids)],
             "relationships": [{"person": k, "is": "child", "of": "ann"} for k in kids]}
        r = calculate(h, BOTH, 2025)
        self.assertFalse(r["determined"])
        gaps = [m for m in r["missing_facts"] if m["changes_answer"]]
        self.assertEqual({m["fact"] for m in gaps}, {f"ann.living_together.{k}.months" for k in kids})
        self.assertTrue(all(m["branches"] == [] and "too many" in m["note"].lower() for m in gaps))
        self.assertIsNone(r["programs"]["eitc"]["units"]["ann"]["credit"])
        self.assertLess(len(json.dumps(r)), 20000)


def _two_claimants(ann_wages, **claims):
    """Bo lives all year with Cy (parent) and Ann (grandparent); claims holds what each return says, if anything."""
    def person(pid, age, wages):
        ret = {"files": True, **({"claims_as_qualifying_child": claims[pid]} if pid in claims else {})}
        return {"id": pid, "age_at_end_of_year": age, "income": {"wages": wages}, "tax_return": ret}
    return {"people": [person("ann", 60, ann_wages), person("cy", 33, 15000), {"id": "bo", "age_at_end_of_year": 8}],
            "relationships": [{"person": "bo", "is": "grandchild", "of": "ann"}, {"person": "bo", "is": "child", "of": "cy"},
                              {"person": "cy", "is": "child", "of": "ann"}],
            "living_together": [{"people": [p, "bo"], "months": 12} for p in ("ann", "cy")]}


class TogetherTest(unittest.TestCase):
    """Facts that are unknown at the same time are tried together as well as one at a time."""

    def _joint(self, r, *facts):
        first = r["missing_facts"][0]
        self.assertEqual(set(first["fact"].split(" and ")), set(facts))
        self.assertTrue(first["changes_answer"])
        self.assertFalse(r["determined"])
        return first

    def _outcomes(self, m, ann_wages):
        """Winners per branch, after checking each branch against the same claims stated outright."""
        for b in m["branches"]:
            says = {"ann": [], "cy": [], **{k.split(".")[0]: v for k, v in b["assumption"].items()}}
            stated = calculate(_two_claimants(ann_wages, **says), BOTH, 2025)["programs"]["eitc"]["units"]
            self.assertEqual({u: v["credit"] for u, v in b["result"]["eitc"]["units"].items()},
                             {u: v["credit"] for u, v in stated.items()})
        return {b["result"]["definitions"]["qualifying_child_claims"]["bo"]["winner"] for b in m["branches"]}

    def test_two_unknown_claims_that_both_matter(self):
        """26 U.S.C. § 152(c)(4)(A), (C): the parent wins if they claim; otherwise the relative with more AGI than the parent."""
        facts = [f"{p}.tax_return.claims_as_qualifying_child" for p in ("ann", "cy")]
        r = calculate(_two_claimants(40000), BOTH, 2025)
        self.assertEqual(self._outcomes(self._joint(r, *facts), 40000), {"cy", "ann", None})
        self.assertEqual([m["changes_answer"] for m in r["missing_facts"] if m["fact"] in facts], [True, True])
        self.assertIsNone(r["programs"]["eitc"]["units"]["cy"]["credit"])

    def test_two_unknown_claims_of_which_one_matters(self):
        """26 U.S.C. § 152(c)(4)(C): a relative with less AGI than the parent never wins, so only the parent's claim decides."""
        r = calculate(_two_claimants(9000), BOTH, 2025)
        said = {m["fact"].split(".")[0]: m for m in _missing(r)}
        self.assertEqual({k: m["changes_answer"] for k, m in said.items()}, {"cy": True, "ann": False})
        self.assertEqual(self._outcomes(said["cy"], 9000), {"cy", None})
        self.assertNotIn("ann.", r["not_final"])

    def _kids(self, n):
        h = _home({"valid_ssn": None}, living=())
        kids = [f"k{i}" for i in range(n)]
        h["people"] = [h["people"][0], *({"id": k, "age_at_end_of_year": 5, "valid_ssn": None} for k in kids)]
        h["people"][0]["tax_return"]["claims_as_qualifying_child"] = kids
        h["relationships"] = [{"person": k, "is": "child", "of": "ann"} for k in kids]
        h["living_together"] = [{"people": ["ann", k], "months": 12} for k in kids]
        return h

    def test_two_unknown_numbers_include_the_case_where_neither_is_valid(self):
        """26 U.S.C. § 32(c)(3)(D)(i), (m): two, one or no child counted."""
        m = self._joint(calculate(self._kids(2), BOTH, 2025), "k0.valid_ssn", "k1.valid_ssn")
        want = set()
        for a, b in ((True, True), (True, False), (False, False)):
            h = self._kids(2)
            h["people"][1]["valid_ssn"], h["people"][2]["valid_ssn"] = a, b
            want.add(_credit(h))
        self.assertEqual((_credits(m), len(want)), (want, 3))

    def test_too_many_combinations_give_no_answer(self):
        """26 U.S.C. § 32(b)(1): with eight children, no single number changes the credit, but together they do."""
        r = calculate(self._kids(8), BOTH, 2025)
        m = self._joint(r, *(f"k{i}.valid_ssn" for i in range(8)))
        self.assertEqual(m["branches"], [])
        self.assertIn("too many", m["note"].lower())
        self.assertIsNone(r["programs"]["eitc"]["units"]["ann"]["credit"])

    def test_a_fact_that_never_matters_is_not_combined(self):
        r = calculate(_home({"valid_ssn": None, "full_time_student": None}), BOTH, 2025)
        self.assertFalse(any(" and " in m["fact"] for m in r["missing_facts"]))
        self.assertEqual({m["fact"]: m["changes_answer"] for m in _missing(r)},
                         {"bo.valid_ssn": True, "bo.full_time_student": False})

    def test_a_branch_names_the_fact_it_still_needs(self):
        """26 U.S.C. § 152(c)(4)(B)(i): once both parents claim, the nights decide."""
        h = _parents()
        del h["people"][0]["tax_return"]["claims_as_qualifying_child"]
        m = next(m for m in calculate(h, BOTH, 2025)["missing_facts"] if m["fact"] == "ann.tax_return.claims_as_qualifying_child")
        both, only_cy = m["branches"]
        self.assertIn("ann.living_together.bo.nights", both["still_missing"])
        self.assertNotIn("still_missing", only_cy)


def _parents(blocks=None, **nights):
    """Ann and Cy, unmarried parents, both claim Bo; nights per parent in living_together, blocks in custody."""
    h = {"people": [{"id": p, "age_at_end_of_year": 40, "income": {"wages": w}, "tax_return": {"claims_as_qualifying_child": ["bo"]}}
                    for p, w in (("ann", 18000), ("cy", 26000))] + [
                        {"id": "bo", "age_at_end_of_year": 9, "support_received": [{"provider": "ann", "amount": 4000}, {"provider": "cy", "amount": 4000}]}],
         "relationships": [{"person": "bo", "is": "child", "of": p} for p in ("ann", "cy")],
         "living_together": [{"people": [p, "bo"], "months": 8, **({"nights": nights[p]} if p in nights else {})} for p in ("ann", "cy")]}
    if blocks is not None:
        h["custody"] = [{"child": "bo", "parents": ["ann", "cy"], "nights": blocks}]
    return h


class CustodyNightsTest(unittest.TestCase):
    """26 U.S.C. § 152(c)(4)(B)(i): nights stated only under custody decide the tie like nights in living_together."""

    BLOCKS = [{"nights": 190, "with_parent": "ann"}, {"nights": 100, "at_home_of": "cy"}, {"nights": 75, "with_parent": "cy"}]

    def _winner(self, r):
        self.assertEqual(r["status"], "calculated", r["refusals"])
        return r["programs"]["definitions"]["qualifying_child_claims"]["bo"]["winner"]

    def test_nights_only_under_custody(self):
        r = calculate(_parents(self.BLOCKS), BOTH, 2025)
        self.assertEqual((self._winner(r), r["determined"], _missing(r)), ("ann", True, []))
        self.assertEqual(self._winner(calculate(_parents(ann=190, cy=175), BOTH, 2025)), "ann")
        self.assertIn("ann and bo: 8 months, 190 nights", r["facts_used"]["living_together"])
        self.assertIn("custody", next(a for a in r["assumed"] if a.get("fact") == "cy.living_together.bo.nights")["read_as"])

    def test_one_parent_in_each_place(self):
        r = calculate(_parents(self.BLOCKS[:1], cy=200), BOTH, 2025)
        self.assertEqual((self._winner(r), r["determined"]), ("cy", True))

    def test_marked_unknown_claim_still_uses_custody_nights(self):
        h = _parents(self.BLOCKS)
        r = calculate(h, BOTH, 2025, unknown_facts=["ann.tax_return.claims_as_qualifying_child"])
        winners = {b["result"]["definitions"]["qualifying_child_claims"]["bo"]["winner"] for b in _missing(r)[0]["branches"]}
        self.assertEqual(winners, {"ann", "cy"})

    def test_conflict_is_reported_and_nothing_is_calculated(self):
        r = calculate(_parents(self.BLOCKS, ann=150, cy=160), BOTH, 2025)
        self.assertEqual((r["status"], r["programs"]), ("input_error", {}))
        errors = [e for e in r["refusals"] if "path" in e]
        self.assertEqual([e["path"] for e in errors], ["household.living_together[0].nights", "household.living_together[1].nights"])
        for e, numbers in zip(errors, (("150", "190"), ("160", "175"))):
            self.assertTrue(all(n in e["reason"] for n in (*numbers, "custody[0]")), e["reason"])
        self.assertEqual(self._winner(calculate(_parents(self.BLOCKS, ann=190, cy=175), BOTH, 2025)), "ann")

    def test_a_parent_custody_does_not_name_stays_missing(self):
        r = calculate(_parents(self.BLOCKS[:1]), BOTH, 2025)
        self.assertFalse(r["determined"])
        self.assertEqual([m["fact"] for m in _missing(r)], ["cy.living_together.bo.nights"])

    def test_nights_marked_unknown_stay_unknown(self):
        """A number under custody does not answer a fact the caller marked unknown; the result says it was not used."""
        null = _parents(self.BLOCKS, ann=190)
        null["living_together"][1]["nights"] = None
        fact = "cy.living_together.bo.nights"
        for h, unknown in ((null, None), (_parents(self.BLOCKS), [fact]), (_parents(self.BLOCKS, ann=190, cy=175), [fact])):
            r = calculate(h, BOTH, 2025, unknown_facts=unknown)
            with self.subTest(unknown=unknown, nights=h["living_together"][1].get("nights")):
                self.assertFalse(r["determined"])
                self.assertEqual([m["fact"] for m in _missing(r)], [fact])
                self.assertIn("not used", next(a for a in r["assumed"] if a.get("fact") == fact)["read_as"])

    def test_nights_after_emancipation_are_not_carried_over(self):
        """26 CFR § 1.152-4(d)(1): those nights are not credited, so custody does not say how long the child lived there."""
        blocks = [*self.BLOCKS[:2], {"nights": 75, "with_parent": "cy", "after_emancipation": True}]
        self.assertFalse(calculate(_parents(blocks), BOTH, 2025)["determined"])


class MissingFirstTest(unittest.TestCase):
    def test_the_missing_fact_opens_the_result(self):
        r = calculate(_home({"valid_ssn": None}), BOTH, 2025)
        self.assertEqual(list(r)[:2], ["not_final", "missing_facts"])
        for part in ("not final", "bo.valid_ssn", "call calculate again", "outcome"):
            self.assertIn(part, r["not_final"])

    def test_only_facts_that_change_the_answer_are_named(self):
        r = calculate(_home({"valid_ssn": None, "full_time_student": None}), BOTH, 2025)
        self.assertNotIn("full_time_student", r["not_final"])

    def test_a_final_answer_or_an_error_has_no_such_line(self):
        high = _home({"valid_ssn": None})
        high["people"][0]["income"] = {"wages": 90000}
        for h in (_home(), high, _home(filer={"income": {"wagez": 1}})):
            self.assertNotIn("not_final", calculate(h, BOTH, 2025))


def _with_ed(ed=None, related="niece_or_nephew", months=12, kin="niece_or_nephew"):
    """Ann claims Bo; Ed, 70, is listed without a return."""
    h = _home(more=[{"id": "ed", "age_at_end_of_year": 70, "income": {"wages": 30000}, **(ed or {})}],
              living=[{"people": ["ann", "bo"], "months": 12}, {"people": ["ed", "bo"], "months": months}])
    h["relationships"] = [{"person": "bo", "is": kin, "of": "ann"}] + ([{"person": "bo", "is": related, "of": "ed"}] if related else [])
    return h


class AskedInsteadOfAssumedTest(unittest.TestCase):
    """User decision 2026-12-22: three omissions are missing facts, not stated readings, when they can change the answer."""

    _gap = GapTest._gap

    def _final(self, h, fact):
        r = calculate(h, BOTH, 2025)
        self.assertTrue(r["determined"], r["missing_facts"])
        self.assertNotIn(fact, [m["fact"] for m in r["missing_facts"]])
        return r

    def test_spouse_listed_but_marital_status_missing(self):
        """26 U.S.C. § 7703(a), § 32(d)(1), (2)(B): married and filing alone, the credit turns on living apart."""
        di = {"id": "di", "age_at_end_of_year": 44, "income": {}}
        by_marital = _home(filer={"marital": {"spouse": "di"}}, more=[di])
        by_other = _home(more=[{**di, "marital": {"spouse": "ann"}}])
        by_relation = [_home(more=[di]) for _ in range(2)]
        by_relation[0]["relationships"].append({"person": "di", "is": "spouse", "of": "ann"})
        by_relation[1]["relationships"].append({"person": "ann", "is": "spouse", "of": "di"})
        for h in (by_marital, by_other, *by_relation):
            with self.subTest(h=h["relationships"], marital=h["people"][0].get("marital")):
                _, m = self._gap(h, "ann.marital.married_at_year_end")
                self.assertEqual(_credits(m), {0, _credit(_home())})
                statuses = {b["result"]["definitions"]["taxpayers"]["ann"]["filing_status"] for b in m["branches"]}
                self.assertEqual(statuses, {"single", "married_filing_separately"})
        by_marital["people"][0]["marital"]["married_at_year_end"] = False
        self._final(by_marital, "ann.marital.married_at_year_end")

    def test_marriage_stated_on_the_spouse_only_is_not_asked_again(self):
        """26 U.S.C. § 7703(a), § 32(d)(2)(B): a marriage, and living apart, are the same fact for both spouses."""
        for apart, credit in ((True, _credit(_home())), (False, 0)):
            marital = {"married_at_year_end": True, "spouse": "ann", "lived_apart_from_spouse_last_6_months": apart,
                       "written_separation_agreement": False}
            r = self._final(_home(more=[{"id": "di", "age_at_end_of_year": 44, "income": {}, "marital": marital}]),
                            "ann.marital.married_at_year_end")
            self.assertEqual(r["programs"]["eitc"]["units"]["ann"]["credit"], credit)
            self.assertIn("as stated for di", next(a for a in r["assumed"] if a.get("fact") == "ann.marital")["read_as"])

    def test_joint_spouse_without_income(self):
        """26 U.S.C. § 32(a): a joint return counts both spouses' earned income, so one spouse's is not the whole answer."""
        def joint(ann, di):
            h = _home(joint_with="di", more=[{"id": "di", "age_at_end_of_year": 44, **di}])
            h["people"][0].pop("income")
            h["people"][0].update(ann)
            return h
        paid = {"income": {"wages": 15000}}
        for h, fact in ((joint(paid, {}), "di.income"), (joint({}, paid), "ann.income")):
            r, m = self._gap(h, fact)
            self.assertIsNone(r["programs"]["eitc"]["units"]["ann"]["credit"])
            for part in ("combined wages", '"income": {}', "self-employment", "who earned it"):
                self.assertIn(part, m["note"])
        self._final(joint(paid, {"income": {}}), "di.income")
        self._final(joint({"income": {"wages": 90000}}, {}), "di.income")  # § 32(b)(2): already over the limit

    def test_adult_in_the_home_who_could_claim_the_child(self):
        """26 U.S.C. § 152(c)(4)(B)(ii): between two relatives who are not parents, a return by the one with more AGI wins."""
        _, m = self._gap(_with_ed(), "ed.tax_return")
        winners = {b["result"]["definitions"]["qualifying_child_claims"].get("bo", {}).get("winner") for b in m["branches"]}
        self.assertTrue({"ann", "ed"} <= winners, winners)
        self._final(_with_ed({"tax_return": {"files": False, "claims_as_qualifying_child": []}}), "ed.tax_return")

    def test_adult_who_could_not_claim_the_child_is_not_asked_about(self):
        """26 U.S.C. § 152(c)(1)(A)-(B), (c)(4)(A): not related, not in the home, or behind a parent who claims."""
        for h in (_with_ed(related=None), _with_ed(months=5), _with_ed(related="grandchild", kin="child"),
                  _with_ed({"age_at_end_of_year": 15}, related="sibling")):
            self._final(h, "ed.tax_return")

    def test_adult_without_income_is_tried_with_less_and_more(self):
        """26 U.S.C. § 152(c)(4)(B)(ii): the higher adjusted gross income decides, so a missing income is not zero."""
        h = _with_ed()
        del h["people"][-1]["income"]
        _, m = self._gap(h, "ed.tax_return")
        self.assertTrue(any("ed.income" in b["assumption"] for b in m["branches"]))
        winners = {b["result"]["definitions"]["qualifying_child_claims"].get("bo", {}).get("winner") for b in m["branches"]}
        self.assertTrue({"ann", "ed"} <= winners, winners)


class StatedReadingTest(unittest.TestCase):
    def _read(self, h, fact, programs=BOTH):
        r = calculate(h, programs, 2025)
        self.assertTrue(r["determined"], r["missing_facts"])
        return next(a for a in r["assumed"] if a.get("fact") == fact)

    def test_marital_status_not_given(self):
        """26 U.S.C. § 7703(a), § 32(d): marriage decides the status and, filed separately, the credit."""
        a = self._read(_home(), "ann.marital")
        self.assertEqual(a["read_as"], "not married, not widowed")
        self.assertEqual(a["can_change"], ["credit", "filing_status"])

    def test_home_upkeep_not_given(self):
        """26 U.S.C. § 2(b)(1): head of household needs over half the cost of the home."""
        a = self._read(_home(), "ann.homes")
        self.assertEqual(a["can_change"], ["filing_status"])
        self.assertEqual(a["if_otherwise"]["filing_status"], {"ann": "head_of_household"})

    def test_upkeep_is_not_mentioned_when_it_cannot_matter(self):
        """26 U.S.C. § 2(b)(1): no qualifying person, no head of household."""
        r = calculate({"people": [{"id": "ann", "age_at_end_of_year": 45, "income": {"wages": 9000},
                                   "tax_return": {"claims_as_qualifying_child": []}}]}, BOTH, 2025)
        self.assertNotIn("ann.homes", [a.get("fact") for a in r["assumed"]])

    def test_joint_return_without_marital_facts_is_read_as_married(self):
        """26 U.S.C. § 6013(a): only a husband and wife may make a joint return."""
        h = _home(joint_with="di", more=[{"id": "di", "age_at_end_of_year": 44, "income": {}}])
        a = self._read(h, "ann.marital")
        self.assertEqual(a["read_as"], "married to di, because they file jointly")
        self.assertEqual(calculate(h, BOTH, 2025)["programs"]["definitions"]["taxpayers"]["ann"]["filing_status"],
                         "married_filing_jointly")

    def test_ssn_and_residency_are_stated_as_met(self):
        """26 U.S.C. § 32(m), § 32(c)(1)(A)(ii)(I): read as met when unstated, by the user's decision."""
        defaults = {a["person"]: a["defaults"] for a in calculate(_home(), BOTH, 2025)["assumed"] if "defaults" in a and "person" in a}
        for who in ("ann", "bo"):
            self.assertTrue(defaults[who]["valid_ssn"] and defaults[who]["us_resident"])
        self.assertEqual(defaults["ann"]["months_main_home_in_united_states"], 12)


class FactsUsedTest(unittest.TestCase):
    def test_summary_of_what_was_counted(self):
        h = _home(filer={"income": {"wages": 15000, "dividends": 20}})
        f = calculate(h, BOTH, 2025)["facts_used"]
        self.assertEqual(f["people"][0], {"id": "ann", "age_at_end_of_year": 45, "income": {"wages": 15000, "dividends": 20},
                                          "files_return": True, "claims_as_qualifying_child": ["bo"]})
        self.assertEqual(f["people"][1], {"id": "bo", "age_at_end_of_year": 8, "income": "none given", "files_return": False})
        self.assertEqual(f["relationships"], ["bo is child of ann"])
        self.assertEqual(f["living_together"], ["ann and bo: 12 months"])
        self.assertIn("Compare", f["check"])
        self.assertIn("call calculate again", f["check"])

    def test_empty_parts_say_none_given(self):
        h = {"people": [{"id": "ann", "age_at_end_of_year": 45, "income": {"wages": 9000}, "tax_return": {}}]}
        f = calculate(h, BOTH, 2025)["facts_used"]
        self.assertEqual((f["relationships"], f["living_together"]), ("none given", "none given"))
        self.assertEqual(f["people"][0]["claims_as_qualifying_child"], "not given")

    def test_unknown_facts_show_as_unknown(self):
        h = _home(living=[{"people": ["ann", "bo"], "months": None}])
        self.assertEqual(calculate(h, BOTH, 2025)["facts_used"]["living_together"], ["ann and bo: months unknown"])


class MissingArgumentTest(unittest.TestCase):
    def test_every_missing_argument_is_named_at_once(self):
        r = calculate()
        self.assertEqual(r["status"], "input_error")
        self.assertEqual([e["path"] for e in r["refusals"][:-1]], ["household", "programs", "period"])
        for e in r["refusals"][:-1]:
            self.assertIn("required argument is missing", e["reason"])
            self.assertIn("example", e)
        self.assertIn("No credit was calculated", r["refusals"][-1]["reason"])

    def test_missing_period_beside_household_errors(self):
        h = _home()
        h["people"][1]["age_at_end_of_year"] = "x"
        paths = [e.get("path") for e in calculate(h, BOTH)["refusals"]]
        self.assertIn("period", paths)
        self.assertIn("household.people[1].age_at_end_of_year", paths)

    def test_argument_put_inside_the_household(self):
        r = calculate({**_home(), "period": 2025}, BOTH)
        reason = next(e["reason"] for e in r["refusals"] if e.get("path") == "household.period")
        self.assertIn("separate argument, beside household", reason)


if __name__ == "__main__":
    unittest.main()
