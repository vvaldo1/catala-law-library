"""Stdio MCP integration check for eval/pe_mcp_server.py.

Run with:

    .venv-policyengine/bin/python -m eval.pe_mcp_integration_check
"""

import asyncio
import json
import sys

from mcp.client import Client
from mcp.client.stdio import StdioServerParameters


def _payload(result):
    assert not result.is_error, f"Tool returned error: {result}"
    if getattr(result, "structured_content", None):
        return result.structured_content
    return json.loads(result.content[0].text)


async def _run() -> None:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "eval.pe_mcp_server"],
    )
    async with Client(params) as client:
        listed = await client.list_tools()
        names = {t.name for t in listed.tools}
        assert names == {"calculate"}, f"Unexpected tools: {names}"

        out = _payload(await client.call_tool("calculate", {
            "situation": {
                "people": {
                    "you": {"age": {2025: 30}, "employment_income": {2025: 10000}},
                    "kid": {"age": {2025: 5}},
                },
                "tax_units": {"tu": {"members": ["you", "kid"]}},
                "families": {"f": {"members": ["you", "kid"]}},
                "marital_units": {"m1": {"members": ["you"]}, "m2": {"members": ["kid"]}},
                "households": {"h": {"members": ["you", "kid"], "state_name": {2025: "TX"}}},
            },
            "year": 2025,
        }))
        assert out["policyengine_us_version"] == "2.239.12", out
        assert out["policyengine_core_version"] == "3.49.32", out
        assert out["results"]["eitc"] == [3400.0], out
        assert out["results"]["filing_status"] == ["HEAD_OF_HOUSEHOLD"], out

    print("PolicyEngine MCP stdio integration check: OK (list_tools, calculate)")


if __name__ == "__main__":
    asyncio.run(_run())
