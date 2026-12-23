"""End-to-end MCP SDK integration check over stdio using .venv-mcp/.

Run with:

    .venv-mcp/bin/python -m tests.tools.mcp_integration_check

The PolicyEngine comparison server is checked too when .venv-policyengine/ exists.

Not named test_*.py so system python3 -m unittest does not require the mcp SDK.
"""

import asyncio
import json
import os
import sys

from mcp.client import Client
from mcp.client.stdio import StdioServerParameters

from eval.pe_mcp_server import SITUATION_SCHEMA
from laws import RULES_VERSION
from mcp_server.schema import HOUSEHOLD_SCHEMA

PE_PYTHON = ".venv-policyengine/bin/python"


def _payload(result):
    assert not result.is_error, f"Tool returned error: {result}"
    if getattr(result, "structured_content", None):
        return result.structured_content
    text = result.content[0].text
    return json.loads(text)


async def _run() -> None:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_server.server"],
    )
    async with Client(params) as client:
        listed = await client.list_tools()
        names = {t.name for t in listed.tools}
        assert names == {"coverage", "required_facts", "calculate"}, f"Unexpected tools: {names}"

        sent = next(t for t in listed.tools if t.name == "calculate").input_schema
        assert sent["properties"]["household"] == HOUSEHOLD_SCHEMA, sent
        assert sent["required"] == ["household", "programs", "period"], sent

        cov = _payload(await client.call_tool("coverage", {}))
        assert cov["rules_version"] == RULES_VERSION, cov
        assert "eitc" in cov["programs"] and "definitions" in cov["programs"], cov
        assert "not legal or tax advice" in cov["notice"].lower(), cov

        rf = _payload(await client.call_tool("required_facts", {"program": "eitc", "period": 2025}))
        assert rf["refusals"] == [], rf
        assert any(f["fact"] == "people[].valid_ssn" for f in rf["facts"]), rf

        calc = _payload(await client.call_tool("calculate", {
            "household": {
                "people": [
                    {
                        "id": "you",
                        "age_at_end_of_year": 30,
                        "income": {"wages": 10000},
                        "tax_return": {"claims_as_qualifying_child": ["kid"]},
                    },
                    {"id": "kid", "age_at_end_of_year": 5},
                ],
                "relationships": [{"person": "kid", "is": "child", "of": "you"}],
                "living_together": [{"people": ["you", "kid"], "months": 12}],
                "homes": [{"members": ["you", "kid"], "upkeep_paid_by": {"you": 10000}}],
            },
            "programs": ["definitions", "eitc"],
            "period": 2025,
        }))
        assert calc["refusals"] == [], calc
        assert calc["programs"]["eitc"]["units"]["you"]["credit"] == 3409, calc
        assert calc["programs"]["definitions"]["taxpayers"]["you"]["filing_status"] == "head_of_household", calc
        assert "not legal or tax advice" in calc["notice"].lower(), calc

        # Missing fact branching over real stdio MCP call
        branch = _payload(await client.call_tool("calculate", {
            "household": {
                "people": [
                    {
                        "id": "you",
                        "age_at_end_of_year": 30,
                        "income": {"wages": 10000},
                        "tax_return": {"claims_as_qualifying_child": ["kid"]},
                    },
                    {"id": "kid", "age_at_end_of_year": 5, "valid_ssn": None},
                ],
                "relationships": [{"person": "kid", "is": "child", "of": "you"}],
                "living_together": [{"people": ["you", "kid"], "months": 12}],
                "homes": [{"members": ["you", "kid"], "upkeep_paid_by": {"you": 10000}}],
            },
            "programs": ["eitc"],
            "period": 2025,
        }))
        assert branch["determined"] is False, branch
        entry = next(m for m in branch["missing_facts"] if m["fact"] == "kid.valid_ssn")
        assert entry["changes_answer"] is True, entry

        # Refusal over real stdio MCP call
        ref = _payload(await client.call_tool("calculate", {
            "household": {
                "people": [
                    {"id": "you", "age_at_end_of_year": 30, "income": {"rental_income": 5000}},
                ],
            },
            "programs": ["eitc"],
            "period": 2025,
        }))
        assert ref["refusals"], ref
        assert "rental_income" in ref["refusals"][0]["reason"], ref

        # Malformed input reaches the tool, so the caller gets paths and examples, not a framework error
        for bad in ({"people": [{"id": "p", "age_at_end_of_year": "x"}], "relationships": [{"is": "child"}]}, "text", None):
            err = _payload(await client.call_tool("calculate", {"household": bad, "programs": ["eitc"], "period": 2025}))
            assert err["status"] == "input_error" and err["refusals"][0]["path"].startswith("household"), err

        for args in ({"household": {}, "programs": ["eitc"]}, {}):
            err = _payload(await client.call_tool("calculate", args))
            assert err["status"] == "input_error" and any(e.get("path") == "period" for e in err["refusals"]), err

    if not os.path.exists(PE_PYTHON):
        print(f"MCP stdio integration check: OK for our server; PolicyEngine server skipped, no {PE_PYTHON}")
        return
    pe_params = StdioServerParameters(command=PE_PYTHON, args=["-m", "eval.pe_mcp_server"])
    async with Client(pe_params) as client:
        (tool,) = (await client.list_tools()).tools
        assert tool.input_schema["required"] == ["situation", "year"], tool
        assert tool.input_schema["properties"]["situation"] == SITUATION_SCHEMA, tool
        err = _payload(await client.call_tool("calculate", {"situation": {"people": [{"id": "p", "age": 30}]}}))
        assert err["status"] == "input_error" and any(e.get("path") == "year" for e in err["refusals"]), err

    print("MCP stdio integration check: OK (list_tools, coverage, required_facts, calculate, branching, refusal)")


if __name__ == "__main__":
    asyncio.run(_run())
