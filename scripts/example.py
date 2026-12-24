"""Ask the calculator the README's example question, without an AI app: python3 -m scripts.example"""

from mcp_server.tools import calculate

QUESTION = ("I'm 30, single, with a valid SSN. I lived in the US all of 2025, have no children, nobody can claim me, and earned "
            "$7,500 in wages. What is my earned income credit for 2025?")
HOUSEHOLD = {"people": [{
    "id": "you", "age_at_end_of_year": 30, "valid_ssn": True, "months_main_home_in_united_states": 12,
    "income": {"wages": 7500}, "tax_return": {"claims_as_qualifying_child": []},
}]}

if __name__ == "__main__":
    result = calculate(household=HOUSEHOLD, programs=["eitc"], period=2025)
    print(f"Question: {QUESTION}")
    print(f"Credit: ${result['programs']['eitc']['units']['you']['credit']}")
    print(f"Law: {'; '.join(result['citations'])}")
    print(f"Rules version: {result['rules_version']}")
