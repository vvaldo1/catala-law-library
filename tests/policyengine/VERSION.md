# PolicyEngine version used for comparison runs

- policyengine-us==2.239.12 (exact pin; latest on PyPI on 2026-12-20)
- policyengine-core==3.49.32 (installed with it)
- Python 3.13.5
- Full dependency freeze: tests/policyengine/requirements.lock

Installed in .venv-policyengine/ (git-ignored), test-only:

    python3 -m venv .venv-policyengine
    .venv-policyengine/bin/python -m pip install -r tests/policyengine/requirements.lock

PolicyEngine is AGPL-3.0. It is used only by tests in tests/policyengine/ and
is never imported in laws/ or mcp_server/ (enforced by
tests/tools/test_no_test_logic_in_shipped_code.py). Every stored comparison
records this version. PolicyEngine is a comparison only; official sources
decide what is correct.
