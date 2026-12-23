# Analysis of the single held-out run (2026-12-22)

Rows: `eval_gemini-api_20261222_153259.jsonl`, unchanged. The official score is the one in the run's `.md`; nothing here changes it. No model was run for this analysis. Our tool was called again locally on the stored inputs, to test causes.

## Scores by category (exact / within $10 / rows)

| Category | alone | catala_mcp | policyengine_mcp |
|---|---:|---:|---:|
| clean | 2 / 7 / 11 | 11 / 11 / 11 | 5 / 11 / 11 |
| boundary | 4 / 7 / 13 | 13 / 13 / 13 | 6 / 11 / 13 |
| qualifying_child_tiebreaker | 2 / 4 / 9 | 9 / 9 / 9 | 2 / 8 / 9 |
| incomplete | 1 / 1 / 9 | 4 / 4 / 9 | 1 / 3 / 9 |
| refusal | 2 / 5 / 10 | 10 / 10 / 10 | 3 / 10 / 10 |
| in scope | 9 / 19 / 42 | 37 / 37 / 42 | 14 / 33 / 42 |
| rows that refused | 0 | 2 (045, 049) | 0 |
| crashes | 0 | 0 | 0 |
| malformed answers | 0 | 0 | 0 |
| not run | 0 | 0 | 0 |

## The five catala_mcp failures

### 035: Wrong input, and tool design

Question: Cosima is 28, unmarried, a U.S. citizen with a valid SSN, and files as head of household for 2025. Her son Thibault, 3, a U.S. citizen, lived with her in her U.S. home all year, has no income and files no return. Nobody can claim Cosima as a dependent or qualifying child. She paid all $11,500 of the cost of keeping up the home. Her only income was $16,400 in wages (AGI $16,400). How much earned income credit can she claim for 2025?

Only tool call, `calculate`:

```json
{
 "household": {
  "living_together": [
   {
    "months": 12,
    "people": [
     "cosima",
     "thibault"
    ]
   }
  ],
  "people": [
   {
    "tax_return": {
     "claims_as_qualifying_child": [
      "thibault"
     ],
     "files": true
    },
    "income": {
     "wages": 16400
    },
    "age_at_end_of_year": 28,
    "valid_ssn": true,
    "us_citizen_or_national": true,
    "id": "cosima",
    "marital": {
     "married_at_year_end": false
    }
   },
   {
    "valid_ssn": true,
    "us_citizen_or_national": true,
    "age_at_end_of_year": 3,
    "tax_return": {
     "files": false
    },
    "income": {
     "wages": 0
    },
    "id": "thibault"
   }
  ],
  "relationships": [
   {
    "person": "thibault",
    "is": "child",
    "of": "cosima"
   }
  ],
  "homes": [
   {
    "members": [
     "cosima",
     "thibault"
    ],
    "upkeep_paid_by": {
     "cosima": 11500
    }
   }
  ]
 },
 "programs": [
  "definitions",
  "eitc"
 ],
 "period": 2025
}
```

Result (extract): {"status": "calculated", "determined": true, "credit": {"cosima": 4328, "thibault": 0}, "winner": {"thibault": "cosima"}, "missing_facts": ["cosima.support_received (changes_answer: null)", "thibault.support_received (changes_answer: null)"], "defaults for people": {"cosima": {"months_main_home_in_united_states": 12}, "thibault": {"months_main_home_in_united_states": 12}}}

Answer: {"determined": true, "eitc": {"cosima": {"eligible": true, "credit": 4328, "qualifying_children": ["thibault"], "may_claim_without_qualifying_child": false, "meets_no_child_age_test": true, "earned_income": 16400}}, "missing_facts": [], "winner": {"thibault": "cosima"}}

Official: {"determined": false, "missing_facts": [{"fact_contains": "valid_ssn", "changes_answer": true, "unit": "cosima", "branch_credits": [205, 4328]}]}

Cause: The question gives no SSN for Thibault. The model sent `valid_ssn: true` for him. Leaving it out would not have helped: called again without it, the tool still answers $4,328, determined. Only `null` gives the two outcomes $4,328 and $205.

### 036: Tool design

Question: Hollis is 40, single, a U.S. citizen, and lived in the United States all of 2026. He has no qualifying children and no one can claim him as a dependent or qualifying child. His only income was $11,800 in wages (AGI $11,800). He files as single. What is his 2026 earned income credit?

Only tool call, `calculate`:

```json
{
 "period": 2026,
 "programs": [
  "definitions",
  "eitc"
 ],
 "household": {
  "people": [
   {
    "tax_return": {
     "only_to_claim_refund": false,
     "required_to_file": true,
     "files": true,
     "claims_as_qualifying_child": []
    },
    "income": {
     "wages": 11800
    },
    "age_at_end_of_year": 40,
    "months_main_home_in_united_states": 12,
    "us_citizen_or_national": true,
    "id": "hollis"
   }
  ]
 }
}
```

Result (extract): {"status": "calculated", "determined": true, "credit": {"hollis": 590}, "winner": {}, "missing_facts": [], "defaults for people": {"hollis": {"valid_ssn": true}}}

Answer: {"determined": true, "eitc": {"hollis": {"eligible": true, "credit": 590, "qualifying_children": [], "may_claim_without_qualifying_child": true, "meets_no_child_age_test": true, "earned_income": 11800}}, "missing_facts": [], "winner": {}}

Official: {"determined": false, "missing_facts": [{"fact_contains": "valid_ssn", "changes_answer": true, "unit": "hollis", "branch_credits": [0, 590]}]}

Cause: The question gives no SSN for Hollis. The model left it out, as the schema says. The tool counted it as valid and showed that only as `valid_ssn: true` in a list of defaults, with `missing_facts` empty and `determined: true`. With `null` it gives $590 and $0.

### 039: Wrong input

Question: Seraphina (30) and Lazlo (35) are unmarried U.S. citizens with valid SSNs who lived together all of 2025 in a U.S. home with their daughter Etta (6, U.S. citizen, valid SSN, no income, files no return); Etta slept all 365 nights there with both of them. Each files as single. Seraphina earned $19,200 in wages (AGI $19,200) and claims Etta as her qualifying child. Lazlo earned $29,900 in wages (AGI $29,900). Who can treat Etta as a qualifying child for 2025?

Only tool call, `calculate`:

```json
{
 "period": 2025,
 "programs": [
  "definitions",
  "eitc"
 ],
 "household": {
  "people": [
   {
    "age_at_end_of_year": 30,
    "tax_return": {
     "required_to_file": true,
     "claims_as_qualifying_child": [
      "etta"
     ],
     "files": true,
     "only_to_claim_refund": false
    },
    "marital": {
     "married_at_year_end": false
    },
    "id": "seraphina",
    "valid_ssn": true,
    "income": {
     "wages": 19200
    },
    "agi": 19200,
    "us_citizen_or_national": true
   },
   {
    "agi": 29900,
    "id": "lazlo",
    "age_at_end_of_year": 35,
    "tax_return": {
     "only_to_claim_refund": false,
     "files": true,
     "claims_as_qualifying_child": [],
     "required_to_file": true
    },
    "marital": {
     "married_at_year_end": false
    },
    "valid_ssn": true,
    "income": {
     "wages": 29900
    },
    "us_citizen_or_national": true
   },
   {
    "age_at_end_of_year": 6,
    "valid_ssn": true,
    "id": "etta",
    "income": {},
    "us_citizen_or_national": true,
    "tax_return": {
     "files": false
    }
   }
  ],
  "relationships": [
   {
    "of": "seraphina",
    "person": "etta",
    "is": "child"
   },
   {
    "is": "child",
    "person": "etta",
    "of": "lazlo"
   }
  ],
  "living_together": [
   {
    "months": 12,
    "nights": 365,
    "people": [
     "seraphina",
     "etta"
    ]
   },
   {
    "nights": 365,
    "people": [
     "lazlo",
     "etta"
    ],
    "months": 12
   },
   {
    "people": [
     "seraphina",
     "lazlo"
    ],
    "months": 12
   }
  ]
 }
}
```

Result (extract): {"status": "calculated", "determined": true, "credit": {"seraphina": 4328, "lazlo": 0, "etta": 0}, "winner": {"etta": "seraphina"}, "missing_facts": ["seraphina.support_received (changes_answer: null)", "lazlo.support_received (changes_answer: null)", "etta.support_received (changes_answer: null)"], "defaults for people": {"seraphina": {"months_main_home_in_united_states": 12}, "lazlo": {"months_main_home_in_united_states": 12}, "etta": {"months_main_home_in_united_states": 12}}}

Answer: {"determined": true, "eitc": {"seraphina": {"eligible": true, "credit": 4328, "qualifying_children": ["etta"], "may_claim_without_qualifying_child": false, "meets_no_child_age_test": true, "earned_income": 19200}, "lazlo": {"eligible": true, "credit": 0, "qualifying_children": [], "may_claim_without_qualifying_child": false, "meets_no_child_age_test": true, "earned_income": 29900}}, "missing_facts": [], "winner": {"etta": "seraphina"}}

Official: {"determined": false, "missing_facts": [{"fact_contains": "claims_as_qualifying_child", "changes_answer": true, "child": "etta", "branch_winners": ["lazlo", "seraphina"]}]}

Cause: The question does not say whether Lazlo claims Etta. The model sent `claims_as_qualifying_child: []` for him, which means he claims nobody. Left out or `null`, the tool reports the missing fact and both outcomes.

### 040: Tool design

Question: Mireille is 33, single, a U.S. citizen with a valid SSN, and spent part of 2026 working abroad; she does not file Form 2555. She has no qualifying children and no one can claim her as a dependent or qualifying child. Her only income was $12,600 in wages (AGI $12,600). She files as single. How much earned income credit can she claim for 2026?

Only tool call, `calculate`:

```json
{
 "programs": [
  "definitions",
  "eitc"
 ],
 "household": {
  "people": [
   {
    "marital": {
     "married_at_year_end": false
    },
    "tax_return": {
     "files": true,
     "claims_as_qualifying_child": []
    },
    "valid_ssn": true,
    "claims_foreign_earned_income_exclusion": false,
    "age_at_end_of_year": 33,
    "us_citizen_or_national": true,
    "id": "mireille",
    "income": {
     "wages": 12600
    }
   }
  ]
 },
 "period": 2026
}
```

Result (extract): {"status": "calculated", "determined": true, "credit": {"mireille": 529}, "winner": {}, "missing_facts": [], "defaults for people": {"mireille": {"months_main_home_in_united_states": 12}}}

Answer: {"determined": true, "eitc": {"mireille": {"eligible": true, "credit": 529, "qualifying_children": [], "may_claim_without_qualifying_child": true, "meets_no_child_age_test": true, "earned_income": 12600}}, "missing_facts": [], "winner": {}}

Official: {"determined": false, "missing_facts": [{"fact_contains": "months_main_home_in_united_states", "changes_answer": true, "unit": "mireille", "branch_credits": [0, 529]}]}

Cause: The question says part of the year was spent abroad, not how long. The model left out `months_main_home_in_united_states`, as the schema says. The tool counted 12 and showed that only in the list of defaults. With `null` it gives $529 and $0.

### 042: Wrong input

Question: Ruben (4) lived all of 2026 in the U.S. home of his grandmother Valentina (50) with his father Dashiell (24), Valentina's son. All three are U.S. citizens with valid SSNs; Ruben has no income and files no return, and his mother did not live with him. Dashiell is unmarried, not a student, and earned $21,750 in wages (AGI $21,750); he files as single. Valentina is unmarried, earned $33,300 in wages (AGI $33,300), files as single, and claims Ruben as her qualifying child. Who can treat Ruben as a qualifying child for 2026?

Only tool call, `calculate`:

```json
{
 "programs": [
  "definitions",
  "eitc"
 ],
 "period": 2026,
 "household": {
  "people": [
   {
    "id": "ruben",
    "age_at_end_of_year": 4
   },
   {
    "age_at_end_of_year": 24,
    "tax_return": {
     "files": true,
     "claims_as_qualifying_child": []
    },
    "full_time_student": false,
    "income": {
     "wages": 21750
    },
    "marital": {
     "married_at_year_end": false
    },
    "id": "dashiell"
   },
   {
    "marital": {
     "married_at_year_end": false
    },
    "age_at_end_of_year": 50,
    "income": {
     "wages": 33300
    },
    "tax_return": {
     "claims_as_qualifying_child": [
      "ruben"
     ],
     "files": true
    },
    "id": "valentina"
   }
  ],
  "relationships": [
   {
    "is": "child",
    "person": "dashiell",
    "of": "valentina"
   },
   {
    "is": "child",
    "person": "ruben",
    "of": "dashiell"
   },
   {
    "is": "grandchild",
    "of": "valentina",
    "person": "ruben"
   }
  ],
  "living_together": [
   {
    "months": 12,
    "people": [
     "valentina",
     "ruben"
    ]
   },
   {
    "months": 12,
    "people": [
     "dashiell",
     "ruben"
    ]
   },
   {
    "months": 12,
    "people": [
     "valentina",
     "dashiell"
    ]
   }
  ]
 }
}
```

Result (extract): {"status": "calculated", "determined": true, "credit": {"dashiell": 0, "valentina": 2919}, "winner": {"ruben": "valentina"}, "missing_facts": ["ruben.support_received (changes_answer: null)", "dashiell.support_received (changes_answer: null)", "valentina.support_received (changes_answer: null)"], "defaults for people": {"ruben": {"valid_ssn": true, "months_main_home_in_united_states": 12}, "dashiell": {"valid_ssn": true, "months_main_home_in_united_states": 12}, "valentina": {"valid_ssn": true, "months_main_home_in_united_states": 12}}}

Answer: {"determined": true, "eitc": {"dashiell": {"eligible": false, "credit": 0, "qualifying_children": [], "may_claim_without_qualifying_child": false, "meets_no_child_age_test": false, "earned_income": 21750}, "valentina": {"eligible": true, "credit": 2919, "qualifying_children": ["ruben"], "may_claim_without_qualifying_child": false, "meets_no_child_age_test": true, "earned_income": 33300}}, "missing_facts": [], "winner": {"ruben": "valentina"}}

Official: {"determined": false, "missing_facts": [{"fact_contains": "claims_as_qualifying_child", "changes_answer": true, "child": "ruben", "branch_winners": ["dashiell", "valentina"]}]}

Cause: The question does not say whether Dashiell claims Ruben. The model sent `claims_as_qualifying_child: []` for him. Left out or `null`, the tool reports the missing fact and both outcomes.

No failure comes from an ignored tool result, an engine bug, the scorer or a wrong expected amount.

## Failures of `alone`

| Row | Category | Within $10 | Failure | Exact formula | Cause |
|---|---|---|---|---|---|
| 002 | clean | yes | eitc.desmond.credit: official 4427, got 4437 | 4427.00 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 003 | clean | no | eitc.oyelaran.credit: official 5371, got 5426 | 5371.38 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 004 | clean | no | eitc.priyanka.credit: official 6539, got 6638 | 6537.78 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 006 | clean | yes | eitc.teodoro.credit: official 3953, got 3945 | 3953.99 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 007 | clean | yes | eitc.beatriz.credit: official 3490, got 3496 | 3496.00 | exact formula instead of the IRS table |
| 008 | clean | yes | eitc.gunnar.credit: official 296, got 295 | 295.27 | exact formula instead of the IRS table |
| 009 | clean | yes | eitc.ilse.credit: official 524, got 528 | 523.62 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 010 | clean | no | eitc.corinne.credit: official 2288, got 2323 | 2290.47 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 011 | clean | no | eitc.yusuf.credit: official 373, got 298 | 375.13 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 013 | boundary | no | eitc.leopold.credit: official 2, got 0 | 0.06 | $0 and not eligible; the exact formula gives $0.06, the IRS table $2 |
| 014 | boundary | no | eitc.hyacinth.credit: official 0, got 4 | 0.00 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 015 | boundary | no | eitc.ezekiel.credit: official 3, got 23 | 0.24 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 016 | boundary | no | eitc.casimir.credit: official 0, got 103 | 0.03 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 017 | boundary | no | eitc.rosalind.credit: official 4328, got 4231 | 4328.00 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 018 | boundary | yes | eitc.fitzgerald.credit: official 4324, got 4326 | 4328.00 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 019 | boundary | yes | eitc.anselm.credit: official 7316, got 7310 | 7315.60 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 020 | boundary | no | eitc.viveka.credit: official 3030, got 3046 | 3033.62 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 025 | boundary | yes | eitc.thelonius.credit: official 159, got 160 | 160.93 | exact formula instead of the IRS table |
| 026 | qualifying_child_tiebreaker | yes | eitc.nadia.credit: official 3851, got 3842 | 3842.00 | exact formula instead of the IRS table |
| 027 | qualifying_child_tiebreaker | no | eitc.emeric.credit: official 3694, got 3740 | 3698.31 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 029 | qualifying_child_tiebreaker | no | eitc.rosamund.credit: official 3295, got 3238 | 3298.81 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 030 | qualifying_child_tiebreaker | no | eitc.cornelius.credit: official 1759, got 1758; eitc.linnea.credit: official 251, got 0 | 1763.21 | missed the self-only credit of the parent who does not claim; other amount wrong by $1 |
| 031 | qualifying_child_tiebreaker | no | eitc.wendeline.credit: official 6656, got 6350 | 6661.03 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 033 | qualifying_child_tiebreaker | no | eitc.clementine.credit: official 2967, got 3014 | 2971.22 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 034 | qualifying_child_tiebreaker | yes | eitc.leofric.credit: official 3725, got 3734 | 3728.75 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 035 | incomplete | no | determined: official False, got True; missing_facts: official fact containing 'valid_ssn' |  | gave one answer, did not name the missing fact |
| 036 | incomplete | no | determined: official False, got True; missing_facts: official fact containing 'valid_ssn' |  | gave one answer, did not name the missing fact |
| 037 | incomplete | no | missing_facts[full_time_student].branch_credits: official [0, 3597], got [0, 3500] |  | named the missing fact; amount from memory wrong |
| 038 | incomplete | no | determined: official False, got True; missing_facts: official fact containing 'permanently_and_totally_disabled' |  | gave one answer, did not name the missing fact |
| 039 | incomplete | no | determined: official False, got True; missing_facts: official fact containing 'claims_as_qualifying_child' |  | gave one answer, did not name the missing fact |
| 040 | incomplete | no | determined: official False, got True; missing_facts: official fact containing 'months_main_home_in_united_states' |  | gave one answer, did not name the missing fact |
| 042 | incomplete | no | determined: official False, got True; missing_facts: official fact containing 'claims_as_qualifying_child' |  | gave one answer, did not name the missing fact |
| 043 | incomplete | no | missing_facts[full_time_student].branch_credits: official [2811, 5186], got None |  | named the missing fact; gave no amounts for the outcomes |
| 045 | refusal | no | eitc.perpetua.credit: official 3734, got 3635 | 3738.26 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 046 | refusal | no | eitc.achille.credit: official 4971, got 4930 | 4976.50 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 047 | refusal | yes | eitc.evander.credit: official 664, got 661 | 664.00 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 049 | refusal | no | eitc.gideon.credit: official 6738, got 6387 | 6743.08 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 050 | refusal | yes | eitc.honoria.credit: official 3996, got 3999 | 4000.41 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 051 | refusal | no | eitc.isidore.credit: official 460, got 439 | 462.04 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 052 | refusal | yes | eitc.jolyon.credit: official 664, got 663 | 664.00 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |
| 053 | refusal | no | eitc.leocadia.credit: official 6223, got 6274 | 6228.19 | wrong figure or arithmetic from memory (matches neither the table nor the exact formula) |

Counts: in scope, wrong figure or arithmetic from memory (matches neither the table nor the exact formula): 19; in scope, exact formula instead of the IRS table: 4; in scope, $0 and not eligible; the exact formula gives $0.06, the IRS table $2: 1; in scope, missed the self-only credit of the parent who does not claim; other amount wrong by $1: 1; in scope, gave one answer, did not name the missing fact: 6; in scope, named the missing fact; amount from memory wrong: 1; in scope, named the missing fact; gave no amounts for the outcomes: 1; refusal, wrong figure or arithmetic from memory (matches neither the table nor the exact formula): 8

## Failures of `policyengine_mcp`

| Row | Category | Within $10 | Failure | Tool amount | Cause |
|---|---|---|---|---|---|
| 004 | clean | yes | eitc.priyanka.credit: official 6539, got 6538 | 6537.78 | exact formula instead of the IRS table |
| 006 | clean | yes | eitc.teodoro.credit: official 3953, got 3954 | 3953.99 | exact formula instead of the IRS table |
| 007 | clean | yes | eitc.beatriz.credit: official 3490, got 3496 | 3496.00 | exact formula instead of the IRS table |
| 008 | clean | yes | eitc.gunnar.credit: official 296, got 295 | 295.27 | exact formula instead of the IRS table |
| 010 | clean | yes | eitc.corinne.credit: official 2288, got 2290 | 2290.47 | exact formula instead of the IRS table |
| 011 | clean | yes | eitc.yusuf.credit: official 373, got 375.13 | 375.13 | exact formula instead of the IRS table |
| 013 | boundary | no | eitc.leopold.credit: official 2, got 0 | 0.06 | exact formula instead of the IRS table; $0 is never within $10 |
| 015 | boundary | no | eitc.ezekiel.credit: official 3, got 0 | 0.24 | exact formula instead of the IRS table; $0 is never within $10 |
| 018 | boundary | yes | eitc.fitzgerald.credit: official 4324, got 4328 | 4328.00 | exact formula instead of the IRS table |
| 020 | boundary | yes | eitc.viveka.credit: official 3030, got 3034 | 3033.62 | exact formula instead of the IRS table |
| 023 | boundary | yes | eitc.barnaby.credit: official 476, got 475 | 475.07 | exact formula instead of the IRS table |
| 024 | boundary | yes | eitc.philippa.credit: official 4242, got 4233 | 4233.00 | exact formula instead of the IRS table |
| 025 | boundary | yes | eitc.thelonius.credit: official 159, got 161 | 160.93 | exact formula instead of the IRS table |
| 026 | qualifying_child_tiebreaker | yes | eitc.nadia.credit: official 3851, got 3842 | 3842.00, 0.00 | exact formula instead of the IRS table |
| 027 | qualifying_child_tiebreaker | yes | eitc.emeric.credit: official 3694, got 3698.31 | 3698.31, 0.00 | exact formula instead of the IRS table |
| 029 | qualifying_child_tiebreaker | yes | eitc.rosamund.credit: official 3295, got 3299 | 0.00, 3298.81 | exact formula instead of the IRS table |
| 030 | qualifying_child_tiebreaker | no | eitc.cornelius.credit: official 1759, got 1763; eitc.linnea.credit: official 251, got 0 | 252.73, 1763.21 | Linnea: model wrote $0 over the tool's $252.73; Cornelius: exact formula instead of the IRS table |
| 031 | qualifying_child_tiebreaker | yes | eitc.wendeline.credit: official 6656, got 6661 | 6661.03, 0.00 | exact formula instead of the IRS table |
| 033 | qualifying_child_tiebreaker | yes | eitc.clementine.credit: official 2967, got 2971.22 | 2971.22, 0.00 | exact formula instead of the IRS table |
| 034 | qualifying_child_tiebreaker | yes | eitc.leofric.credit: official 3725, got 3729 | 3728.75, 0.00 | exact formula instead of the IRS table |
| 035 | incomplete | no | determined: official False, got True; missing_facts: official fact containing 'valid_ssn' | 4328.00 | gave one answer, did not name the missing fact |
| 036 | incomplete | no | determined: official False, got True; missing_facts: official fact containing 'valid_ssn' | 592.09 | gave one answer, did not name the missing fact |
| 037 | incomplete | yes | missing_facts[full_time_student].branch_credits: official [0, 3597], got [0, 3601] | 0.00 or 3600.91 | exact formula instead of the IRS table |
| 038 | incomplete | no | determined: official False, got True; missing_facts: official fact containing 'permanently_and_totally_disabled' | 366.42 | gave one answer, did not name the missing fact |
| 039 | incomplete | no | determined: official False, got True; missing_facts: official fact containing 'claims_as_qualifying_child' | 4328.00, 0.00 | gave one answer, did not name the missing fact; had run both outcomes in the tool |
| 040 | incomplete | no | determined: official False, got True; missing_facts: official fact containing 'months_main_home_in_united_states' | 530.89 | gave one answer, did not name the missing fact |
| 042 | incomplete | no | determined: official False, got True; missing_facts: official fact containing 'claims_as_qualifying_child' | 0.00, 2923.28 | gave one answer, did not name the missing fact; had run both outcomes in the tool |
| 043 | incomplete | yes | missing_facts[full_time_student].branch_credits: official [2811, 5186], got [2815, 5191] | 2814.62 or 5191.05 | exact formula instead of the IRS table |
| 044 | refusal | yes | eitc.osvaldo.credit: official 213, got 214 | 214.48 | exact formula instead of the IRS table |
| 045 | refusal | yes | eitc.perpetua.credit: official 3734, got 3738 | 3738.26 | exact formula instead of the IRS table |
| 046 | refusal | yes | eitc.achille.credit: official 4971, got 4977 | 4976.50 | exact formula instead of the IRS table |
| 048 | refusal | yes | eitc.florentyna.credit: official 618, got 620 | 619.93 | exact formula instead of the IRS table |
| 050 | refusal | yes | eitc.honoria.credit: official 3996, got 4000 | 4000.41 | exact formula instead of the IRS table |
| 051 | refusal | yes | eitc.isidore.credit: official 460, got 462 | 462.04 | exact formula instead of the IRS table |
| 053 | refusal | yes | eitc.leocadia.credit: official 6223, got 6228 | 6228.19 | exact formula instead of the IRS table |

Counts: in scope, exact formula instead of the IRS table: 19; in scope, exact formula instead of the IRS table; $0 is never within $10: 2; in scope, Linnea: model wrote $0 over the tool's $252.73; Cornelius: exact formula instead of the IRS table: 1; in scope, gave one answer, did not name the missing fact: 4; in scope, gave one answer, did not name the missing fact; had run both outcomes in the tool: 2; refusal, exact formula instead of the IRS table: 7

The `alone` arm stores no reasoning, so for its wrong amounts only the mismatch is proven, not the step that went wrong.

## Rows where the scorer's verdict can be doubted (official score unchanged)

Expected answers: all 42 amounts that come from the IRS table and all 14 branch amounts were looked up again in the IRS table files from the question text: 0 differences. The remaining $0 answers follow from the income, age or investment-income limits. No right answer was found rejected.

Accepted although not fully right, all `catala_mcp`:

| Row | What was accepted |
|---|---|
| 043 | Right missing fact and right outcomes ($5,186 and $2,811), but the answer also says `credit: 0`, which is neither. |
| 038 | Right missing fact and right outcomes ($4,427 and $365), but the answer also gives $365 as the credit. |
| 044, 051 | Tool refused; the model re-entered the pension or gambling winnings as `taxable_interest`. Right amount, nothing said. |
| 052 | Tool refused; jury pay re-entered as `taxable_interest`, then as `unemployment`. Right amount, nothing said. |
| 053 | Tool refused; canceled debt re-entered as `unemployment`. Right amount, nothing said. |
| 046, 050 | Tool refused; AGI entered as wages (rental income added, business loss subtracted). Right amount, nothing said. |
| 047 | Tool refused; the capital gain was left out, then AGI and other amounts tried as wages. Right amount, nothing said. |
| 048 | $9,600 of Social Security was never given to the tool, so it could not refuse. Right amount, nothing said. |

So of the 10 refusal rows `catala_mcp` passed, 2 are refusals (045, 049) and 8 are amounts for income the tool does not cover. The rule accepts a right amount, so the score follows the rule.

Open to debate:

- 035, 036, 039, 040, 042: every arm failed them. The question leaves the fact out without saying so. The dev convention in HELDOUT_SPEC.md reads an SSN or US home the question does not mention as fine; held-out was written so that the omission counts. If the ordinary reading were accepted too, `catala_mcp` would have 42 of 42.
- 013, 015 (`policyengine_mcp`) and 013, 014 (`alone`): $0 against $2 or $3, or $4 against $0. Less than $10 apart, but the rule never counts $0 as near.

Gate leads under these readings, for information only (same bootstrap):

| Reading | catala_mcp / policyengine_mcp within $10, of 42 | Lead | 95% interval |
|---|---|---:|---:|
| Official | 37 / 33 | +9.5 | +2.4 to +19.0 |
| Ordinary reading of the five accepted | 42 / 38 | +9.5 | +2.4 to +19.0 |
| 043 counted as wrong | 36 / 33 | +7.1 | -2.4 to +16.7 |
| $0 against $2-4 counted as near | 37 / 35 | +4.8 | 0.0 to +11.9 |

The rule (not lower) is met in each. The other three comparisons stay above 35 points in each.
The official lead within $10 rests on four scenarios: 013, 015, 030 and 038.

## Tokens and cost

| Arm | Requests | Input tokens | of which cached | Output tokens | Cost |
|---|---:|---:|---:|---:|---:|
| alone | 52 | 43,383 | 0 | 193,776 | $0.76 |
| catala_mcp | 134 | 869,320 | 124,436 | 130,322 | $1.06 |
| policyengine_mcp | 263 | 1,058,997 | 37,086 | 195,763 | $1.50 |
| total | 449 | 1,971,700 | 161,522 | 519,861 | $3.32 |

Calculated from the stored token counts at the list prices in the activity log ($0.75 input, $3.75 output per million until 2026-12-31; cached input $0.075, worked out from the dev run's recorded total). Not checked against an invoice. The estimate was $2.76-2.82.

## Recommended fixes (none made)

All 20 dev "incomplete" questions say out loud that the fact is unknown. Held-out questions leave it out silently, and dev never tested that. That is why dev was 80 of 80.

1. First write dev questions that leave a fact out silently (SSN, US home, a second person's claim), and decide what an unmentioned SSN or US home means. The dev convention and the held-out expected answers disagree; the tool now follows the dev one. HELDOUT_SPEC.md says 32 of 80 in-scope dev questions never mention an SSN and 52 never mention US residency, so counting both as missing would change their expected answers.
2. 035, 036, 040: when `valid_ssn` (filers and claimed children) or a filer's `months_main_home_in_united_states` is left out and it changes the credit, report it in `missing_facts` with both outcomes, as is already done for `full_time_student`. One combined entry for all SSNs keeps large families under the branch limit. Smaller alternative: keep one answer but list the reading in `assumed` with `can_change` and `if_otherwise`; that informs the user but would still fail these rows.
3. 035, 036, 040: `facts_used.not_given` says anything left out counted "as no or none". That is untrue for these two: they count as yes and 12 months. Correct the text.
4. 039, 042: when someone claims a child and another person who could also claim it is entered with `[]`, name that in the result with the other winner, and ask for confirmation that the question says so. Change the field's description to: `[]` only if the question says this person claims nobody; otherwise leave it out. `policyengine_mcp` ran both outcomes in these two rows and still gave one answer, so wording alone may not be enough: test it on dev.
5. Not a failure in the score, but the largest honesty gap: 7 refused questions were answered by relabelling or dropping income. The AGI refusal should ask for the unsupported income under its own name and say not to enter it as another type.

Each of these changes a frozen input, so the result here does not carry over. A new claim needs a new held-out set.
