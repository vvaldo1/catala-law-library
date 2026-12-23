"""Stdio MCP server wrapping mcp_server.tools via the official mcp 2.x SDK.

Run with the dedicated MCP environment:

    .venv-mcp/bin/python -m mcp_server.server

Never imports PolicyEngine.
"""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import WithJsonSchema

from laws import RULES_VERSION

from . import schema, tools

mcp = MCPServer(
    name="catala-law-library",
    version=RULES_VERSION,
    instructions=(
        "Deterministic US tax-law calculations built in Catala. Release 1 covers "
        "federal definitions (26 U.S.C. §§ 2, 152) and federal EITC (26 U.S.C. § 32). "
        "Always surface citations, rules_version, period, refusals, missing_facts "
        "branches, and the non-advice notice."
    ),
)


@mcp.tool()
def coverage() -> dict[str, Any]:
    """Return covered programs, jurisdictions, tax years, rules version, and last-verified dates."""
    return tools.coverage()


@mcp.tool()
def required_facts(program: str, period: int, state: str | None = None) -> dict[str, Any]:
    """Return the facts needed for a program and tax year, with the legal test each feeds."""
    return tools.required_facts(program=program, period=period, state=state)


# The schema describes the inputs but does not reject them: tools.calculate reports every error with a corrected example.
@mcp.tool()
def calculate(
    household: Annotated[Any, WithJsonSchema(schema.HOUSEHOLD_SCHEMA)] = None,
    programs: Annotated[Any, WithJsonSchema(schema.PROGRAMS_SCHEMA)] = None,
    period: Annotated[Any, WithJsonSchema(schema.PERIOD_SCHEMA)] = None,
    state: Annotated[Any, WithJsonSchema(schema.STATE_SCHEMA)] = None,
    unknown_facts: Annotated[Any, WithJsonSchema(schema.UNKNOWN_FACTS_SCHEMA)] = None,
) -> dict[str, Any]:
    """Calculate covered federal programs for a household and tax year, with citations and missing-fact branches.

    1. List everyone in "people", with "income" amounts by type. Every person who
       files a return needs "tax_return".
    2. For each child and each person who claims that child, give the "relationships"
       and the "living_together" entry that the question states, each with its own ids:
         {"person": "<child_id>", "is": "child", "of": "<claimant_id>"}
         {"people": ["<claimant_id>", "<child_id>"], "months": <months>, "nights": <nights>}
       "nights" decides between two parents who claim the same child.
    3. Enter a fact only if the question states it; otherwise leave it out or mark it
       unknown: null in its own place, or named with its person, e.g.
       unknown_facts=["<person_id>.valid_ssn"]. Never fill in a guess. An unknown fact
       gives one branch per value in missing_facts.

    If the result opens with "not_final", a fact is missing: do what it says first.
    If it has "conditional", the call left out an SSN or a home in the United States:
    give the user the amount, the condition and the other outcome together, as
    written in "conditions".
    Then read "status". "calculated": compare "facts_used" with the question, and
    if a person, income, relationship or living arrangement is missing or wrong, fix
    it and call again. If the question does not state a fact in "entered_as_given",
    leave it out or mark it unknown and call again. Then use the amounts as returned.
    "input_error": nothing was calculated; every error has its path and a corrected
    example in refusals; fix them all and call again. "refused": outside what is
    covered; nothing was calculated. Tell the user which income or rule is not
    supported and that no credit was calculated. Never enter refused income as
    another type and never leave it out to get an amount. Without a calculated
    result, state no credit from memory.
    """
    return tools.calculate(
        household=household,
        programs=programs,
        period=period,
        state=state,
        unknown_facts=unknown_facts,
    )


schema.advertise_required(mcp, ("household", "programs", "period"))


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
