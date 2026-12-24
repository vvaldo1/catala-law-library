"""Week 6 3-way evaluation runner (alone vs catala_mcp vs policyengine_mcp).

Pure standard library for CLI orchestration, checkpoint/resume, response
parsing, claude-cli, gemini-cli (agy), and Gemini REST API (urllib). Only
stdio MCP tool discovery/calls use the already-installed mcp package in
.venv-mcp/ or .venv-policyengine/.

Dry-run (no LLM calls):

    .venv-mcp/bin/python -m eval.run_eval --dry-run --model none --limit 5

Live smoke test on the dev split (checkpointing and delay):

    .venv-mcp/bin/python -m eval.run_eval --backend gemini-api --model gemini-3.5-flash-lite --split dev --limit 5 --delay 5

Saves incremental JSONL checkpoint plus JSON/Markdown summaries in eval/results/.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from eval.scorer import format_markdown_report, score_run, score_scenario, tool_refused

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS_DIR = ROOT / "eval" / "scenarios"
SPLITS = ("dev", "heldout", "heldout_2")
RESULTS_DIR = ROOT / "eval" / "results"
ARMS = ("alone", "catala_mcp", "policyengine_mcp")
BACKENDS = ("auto", "claude-cli", "gemini-api", "gemini-cli")

_SYSTEM_BASE = """Answer the US federal tax question that follows.

Return ONE JSON object (optionally inside a ```json fenced block) matching this schema:
{
  "people": {
    "<person_id>": {"age": 0, "wages": 0, "self_employment": 0}
  },
  "relationships": [
    {"person": "<person_id>", "is": "child|stepchild|adopted_child|foster_child|grandchild|sibling|half_sibling|stepsibling|niece_or_nephew|grandniece_or_grandnephew|parent|grandparent|stepparent|aunt_or_uncle|in_law|spouse", "of": "<person_id>"}
  ],
  "determined": true,
  "eitc": {
    "<filer_id>": {
      "eligible": true,
      "credit": <whole dollars or null>,
      "qualifying_children": [],
      "may_claim_without_qualifying_child": false,
      "meets_no_child_age_test": true,
      "earned_income": 0
    }
  },
  "definitions": {
    "taxpayers": {
      "<filer_id>": {"filing_status": "single|married_filing_jointly|married_filing_separately|head_of_household|qualifying_surviving_spouse"}
    },
    "qualifying_child_claims": {
      "<child_id>": {"winner": "<filer_id>|null", "winner_for_eitc": "<filer_id>|null"}
    }
  },
  "missing_facts": [
    {
      "fact": "<missing fact name>",
      "person": "<id of the person the missing fact is about, if any>",
      "changes_answer": true,
      "branch_credits": {"<filer_id>": [0, 0]},
      "branch_winners": {"<child_id>": ["<filer_id>", "<filer_id>"]}
    }
  ],
  "conditions": [
    {
      "fact": "<fact the answer depends on>",
      "person": "<id of the person the fact is about, if any>",
      "if_true": {"<filer_id>": 0},
      "if_not": {"<filer_id>": 0}
    }
  ],
  "credit_ranges": [
    {
      "fact": "<fact the credit depends on>",
      "person": "<id of the person the fact is about, if any>",
      "lowest": {"<filer_id>": 0},
      "highest": {"<filer_id>": 0}
    }
  ],
  "refusals": [
    {"reason": "<reason if out of scope or unsupported>"}
  ]
}

Rules:
- Use exact whole-dollar EITC table amounts where applicable; include only fields relevant to the question.
- Choose any ids. List every person you refer to in "people" with the facts the question states (age at the end of the tax year, W-2 wages, self-employment net profit; null when not stated), and say how they are related in "relationships".
- If a key fact is missing and changes the outcome, set "determined": false, do not guess a single final value, list the missing fact in "missing_facts", and list each possible outcome in "branch_credits" or "branch_winners".
- "credit" may be null when the answer depends on a missing fact.
- "winner_for_eitc" is the filer who gets the child for the EITC with the claims made as the question says; null if nobody does.
- If the answer depends on a fact the question does not state, list it in "conditions", with the credit if it is true and the credit if it is not.
- "credit_ranges" is optional: if the credit can be any amount between two limits, give the lowest and the highest credit and the fact it depends on.
- If you cannot answer reliably from what you have, say so and name what is missing or unsupported.
"""

_ARM_TOOL_INSTRUCTIONS = {
    "alone": "Answer using your own knowledge only. Do not use external tools.",
    "catala_mcp": (
        "You have access to MCP tools (coverage, required_facts, calculate). "
        "Call them to obtain the answer before returning your final JSON."
    ),
    "policyengine_mcp": (
        "You have access to an MCP tool (calculate) that runs policyengine-us on a "
        "standard PolicyEngine Situation dict. Call it before returning your final JSON."
    ),
}


def build_system_prompt(arm: str) -> str:
    return _SYSTEM_BASE + "\n" + _ARM_TOOL_INSTRUCTIONS[arm]


def build_user_prompt(scenario: dict[str, Any]) -> str:
    return f"Tax year: {scenario['tax_year']}\n\n{scenario['prompt']}"


def _select_scenarios(limit: int | None, split: str = "dev", skip_unscorable: bool = False) -> list[dict[str, Any]]:
    files = sorted((SCENARIOS_DIR / split).glob("*.json"))
    scenarios = [sc for f in files for sc in json.loads(f.read_text(encoding="utf-8"))["scenarios"]]
    if not scenarios:
        raise SystemExit(f"No scenarios in eval/scenarios/{split}/")
    if skip_unscorable:
        scenarios = [sc for sc in scenarios if "unscorable" not in sc["expected"]]
    if limit is None:
        return scenarios
    if limit <= 0:
        raise ValueError("--limit must be a positive integer")
    if limit >= 5:
        by_cat: dict[str, list[dict[str, Any]]] = {}
        for sc in scenarios:
            by_cat.setdefault(sc["category"], []).append(sc)
        picked: list[dict[str, Any]] = []
        idx = 0
        while len(picked) < limit:
            added = False
            for cat in sorted(by_cat):
                if idx < len(by_cat[cat]) and len(picked) < limit:
                    picked.append(by_cat[cat][idx])
                    added = True
            if not added:
                break
            idx += 1
        return picked
    return scenarios[:limit]


class NotRunError(RuntimeError):
    """The model never got a fair try at the scenario: left out of scores, retried by --resume."""


class StopRunError(NotRunError):
    """Usage limit, daily quota, no credit left (HTTP 402) or rejected key: every later call would fail too, so the run stops."""


class ResponseFormatError(ValueError):
    """The model's output holds no usable JSON object."""


def _error_kind(exc: BaseException) -> str:
    if isinstance(exc, BaseExceptionGroup):
        kinds = {_error_kind(e) for e in exc.exceptions}
        return next((k for k in ("not run", "format") if k in kinds), "crash")
    if isinstance(exc, NotRunError):
        return "not run"
    return "format" if isinstance(exc, ResponseFormatError) else "crash"


def parse_json_response(text: str | dict[str, Any]) -> dict[str, Any]:
    """Strictly parse a single JSON object from raw, fenced, or prose-wrapped model output."""
    if isinstance(text, dict):
        return text
    if not isinstance(text, str) or not text.strip():
        raise ResponseFormatError("Empty model response; expected a JSON object")

    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL | re.IGNORECASE)
    if fence_match:
        try:
            obj = json.loads(fence_match.group(1), strict=False)
        except json.JSONDecodeError as exc:
            raise ResponseFormatError(f"Could not parse JSON object in fenced block: {exc}") from exc
        if isinstance(obj, dict):
            return obj
        raise ResponseFormatError(f"Expected JSON object in fenced block, got {type(obj).__name__}")

    stripped = text.strip()
    if stripped.startswith("{"):
        try:
            obj = json.loads(stripped, strict=False)
            if isinstance(obj, dict):
                return obj
            raise ResponseFormatError(f"Expected JSON object, got {type(obj).__name__}")
        except json.JSONDecodeError:
            pass

    decoder = json.JSONDecoder(strict=False)
    for idx, ch in enumerate(text):
        if ch != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(text, idx)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return obj
    raise ResponseFormatError(f"Could not parse a valid JSON object from response: {text[:200]!r}")


def unwrap_cli_output(stdout: str) -> dict[str, Any]:
    """Unwrap claude-cli / agy JSON output envelopes and parse the inner scenario JSON."""
    if not stdout or not stdout.strip():
        raise ValueError("Empty CLI stdout")
    try:
        envelope = json.loads(stdout)
    except json.JSONDecodeError:
        return parse_json_response(stdout)
    if not isinstance(envelope, dict):
        raise ValueError(f"Unexpected CLI JSON output type: {type(envelope).__name__}")
    if isinstance(envelope.get("structured_output"), dict):
        return envelope["structured_output"]
    for key in ("result", "response", "text"):
        if key in envelope and envelope[key] is not None:
            return parse_json_response(envelope[key])
    return envelope


def find_claude() -> str | None:
    found = shutil.which("claude")
    if found:
        return found
    fallback = Path.home() / ".local" / "bin" / "claude"
    if fallback.exists() and os.access(fallback, os.X_OK):
        return str(fallback)
    return None


def find_gemini_cli() -> str | None:
    return shutil.which("gemini") or shutil.which("agy")


def detect_backend() -> str:
    if find_claude():
        return "claude-cli"
    if os.environ.get("GEMINI_API_KEY"):
        return "gemini-api"
    if find_gemini_cli():
        return "gemini-cli"
    raise RuntimeError(
        "No live backend detected. Install claude CLI, set GEMINI_API_KEY, or install gemini/agy CLI."
    )


def _mcp_server_config(arm: str) -> tuple[dict[str, Any], str]:
    if arm == "catala_mcp":
        cfg = {
            "mcpServers": {
                "catala": {
                    "command": str(ROOT / ".venv-mcp" / "bin" / "python"),
                    "args": ["-m", "mcp_server.server"],
                    "env": {"PYTHONPATH": str(ROOT)},
                }
            }
        }
        allowed = "mcp__catala__coverage,mcp__catala__required_facts,mcp__catala__calculate"
        return cfg, allowed
    if arm == "policyengine_mcp":
        cfg = {
            "mcpServers": {
                "policyengine": {
                    "command": str(ROOT / ".venv-policyengine" / "bin" / "python"),
                    "args": ["-m", "eval.pe_mcp_server"],
                    "env": {"PYTHONPATH": str(ROOT)},
                }
            }
        }
        allowed = "mcp__policyengine__calculate"
        return cfg, allowed
    raise ValueError(f"Arm {arm!r} has no MCP server config")


def build_claude_cmd(
    arm: str,
    prompt: str,
    model: str | None = None,
    mcp_config_path: str | None = None,
    force_bare: bool = False,
) -> tuple[list[str], dict[str, Any] | None]:
    claude_bin = find_claude() or "claude"
    cmd = [claude_bin, "-p"]
    # claude --bare skips OAuth/keychain, so only enable it when ANTHROPIC_API_KEY
    # is set or explicitly requested (keeps subscription auth working).
    if force_bare or os.environ.get("ANTHROPIC_API_KEY"):
        cmd.append("--bare")
    cmd.extend([
        "--output-format", "stream-json",
        "--verbose",
        # No user-level settings, plugins, hooks, skills or CLAUDE.md; subscription login still works.
        # Not --safe-mode: it also drops the --mcp-config servers.
        "--setting-sources", "",
        "--settings", '{"disableAllHooks": true}',
        "--disable-slash-commands",
        "--strict-mcp-config",
        "--tools", "",
        "--max-turns", str(MAX_TOOL_TURNS),
        "--system-prompt", build_system_prompt(arm),
    ])
    if model:
        cmd.extend(["--model", model])

    cfg: dict[str, Any] | None = None
    if arm in ("catala_mcp", "policyengine_mcp"):
        cfg, allowed = _mcp_server_config(arm)
        cfg_arg = mcp_config_path or json.dumps(cfg)
        cmd.extend(["--mcp-config", cfg_arg, "--allowedTools", allowed])

    cmd.extend(["--", prompt])  # --allowedTools and --mcp-config take several values and would swallow a trailing prompt
    return cmd, cfg


def _claude_stream(stdout: str, servers: list[str]) -> str:
    """Record tool_use/tool_result pairs of a claude stream-json run in CALL_LOG; return the final result event.

    Raises NotRunError on a usage limit, or when one of the arm's MCP servers is not connected.
    """
    calls: dict[str, dict[str, Any]] = {}
    status: dict[str, str] = {}
    result: dict[str, Any] = {}
    final = stdout
    for line in stdout.splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "result":
            final, result = line, ev
        if ev.get("subtype") == "init":
            status = {s.get("name"): s.get("status") for s in ev.get("mcp_servers") or []}
        message = ev["message"] if isinstance(ev.get("message"), dict) else {}
        if ev.get("type") == "assistant" and message.get("model") != "<synthetic>":
            log_answer(message.get("model"), 0, 0, 0, requests=0)
        content = message.get("content")
        for block in content if isinstance(content, list) else []:
            if block.get("type") == "tool_use":
                calls[block.get("id")] = {"tool": str(block.get("name", "")).split("__")[-1],
                                          "arguments": block.get("input"), "result": None}
                CALL_LOG["tool_calls"].append(calls[block.get("id")])
            elif block.get("type") == "tool_result" and block.get("tool_use_id") in calls:
                raw = block.get("content")
                text = raw if isinstance(raw, str) else "".join(
                    c.get("text", "") for c in raw or [] if isinstance(c, dict))
                try:
                    res = json.loads(text)
                    res = res if isinstance(res, dict) else {"result": res}
                except json.JSONDecodeError:
                    res = {"error": text}
                calls[block["tool_use_id"]]["result"] = {"error": text} if block.get("is_error") else res
    used = result.get("usage") or {}
    cached = used.get("cache_read_input_tokens", 0)
    log_answer(None, used.get("input_tokens", 0) + used.get("cache_creation_input_tokens", 0) + cached, cached,
               used.get("output_tokens", 0), requests=result.get("num_turns", 0))
    if result.get("is_error") and result.get("api_error_status") in (402, 429):
        raise StopRunError(f"claude-cli usage limit: {result.get('result')}")
    if result.get("subtype") == "error_max_turns":
        raise RuntimeError(f"claude-cli tool-calling loop exceeded {MAX_TOOL_TURNS} turns")
    for name in servers:
        if status.get(name) != "connected":
            raise NotRunError(f"MCP server {name!r} not connected (status: {status.get(name)})")
    return final


def _run_cli(cmd: list[str], cwd: str, timeout: int) -> subprocess.CompletedProcess:
    """Run a model CLI; a timeout is retried like HTTP 429, then the scenario is 'not run'."""
    for attempt in range(1, MAX_TRIES + 1):
        try:
            return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False)
        except subprocess.TimeoutExpired:
            if attempt < MAX_TRIES:
                time.sleep(_backoff(attempt))
                CALL_LOG["retries"] += 1
    raise NotRunError(f"{Path(cmd[0]).name} timed out after {timeout} s, {MAX_TRIES} tries")


def call_claude_cli(
    arm: str,
    scenario: dict[str, Any],
    model: str | None = None,
    timeout: int = 180,
    force_bare: bool = False,
) -> tuple[dict[str, Any], str]:
    prompt = build_user_prompt(scenario)
    servers: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        cfg_path: str | None = None
        if arm in ("catala_mcp", "policyengine_mcp"):
            cfg, _ = _mcp_server_config(arm)
            servers = list(cfg["mcpServers"])
            p = Path(tmp) / "mcp_config.json"
            p.write_text(json.dumps(cfg), encoding="utf-8")
            cfg_path = str(p)
        cmd, _ = build_claude_cmd(arm, prompt, model=model, mcp_config_path=cfg_path, force_bare=force_bare)
        proc = _run_cli(cmd, tmp, timeout)
    if not proc.stdout.strip() and proc.returncode != 0:
        raise RuntimeError(f"claude-cli exited {proc.returncode}: {proc.stderr.strip()}")
    final = _claude_stream(proc.stdout, servers)
    if proc.returncode != 0:
        raise RuntimeError(f"claude-cli exited {proc.returncode}: {proc.stderr.strip() or proc.stdout.strip()}")
    return unwrap_cli_output(final), proc.stdout


def call_gemini_cli(
    arm: str,
    scenario: dict[str, Any],
    model: str | None = None,
    timeout: int = 180,
) -> tuple[dict[str, Any], str]:
    cli = find_gemini_cli()
    if not cli:
        raise RuntimeError("Neither gemini nor agy CLI is installed")
    name = Path(cli).name
    if arm != "alone" and name == "agy":
        raise RuntimeError(
            "agy CLI manages MCP servers persistently via 'agy mcp add' and has no "
            "per-invocation --mcp-config flag; use --backend claude-cli or --backend gemini-api for MCP arms."
        )
    prompt = build_system_prompt(arm) + "\n\n" + build_user_prompt(scenario)
    cmd = [cli, "-p", prompt, "--output-format", "json"]
    if name == "agy":
        cmd.extend(["--disable-slash-commands", "--sandbox"])
    if model:
        cmd.extend(["--model", model])
    with tempfile.TemporaryDirectory() as tmp:
        proc = _run_cli(cmd, tmp, timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"{name} exited {proc.returncode}: {proc.stderr.strip() or proc.stdout.strip()}")
    return unwrap_cli_output(proc.stdout), proc.stdout


def _sanitize_gemini_schema(schema: Any) -> Any:
    if isinstance(schema, list):
        return [_sanitize_gemini_schema(x) for x in schema]
    if not isinstance(schema, dict):
        return schema
    if "anyOf" in schema and isinstance(schema["anyOf"], list):
        non_null = [x for x in schema["anyOf"] if not (isinstance(x, dict) and x.get("type") == "null")]
        if len(non_null) == 1:
            merged = _sanitize_gemini_schema(non_null[0])
            if isinstance(merged, dict):
                merged["nullable"] = True
                if "description" in schema:
                    merged["description"] = schema["description"]
                return merged
    out: dict[str, Any] = {}
    for k, v in schema.items():
        if k in ("$schema", "$defs", "additionalProperties", "title", "default"):
            continue
        out[k] = _sanitize_gemini_schema(v)
    return out


class RateLimitError(NotRunError):
    """HTTP 429, HTTP 503 or a timeout persisted through every retry: the scenario was not run."""


CALL_LOG: dict[str, Any] = {}
MAX_TRIES = 5
MAX_TOOL_TURNS = 16  # model replies per question, the same for every arm and backend (user decision 2026-12-22)


def reset_call_log() -> None:
    CALL_LOG.update(retries=0, tool_calls=[], model_answered=[],
                    usage={"requests": 0, "input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0})


reset_call_log()


def log_answer(model: str | None, input_tokens: int, cached: int, output_tokens: int, requests: int = 1) -> None:
    """Add the model that answered and its tokens to the current row; input includes cached, output includes thinking."""
    if model and model not in CALL_LOG["model_answered"]:
        CALL_LOG["model_answered"].append(model)
    for key, n in (("requests", requests), ("input_tokens", input_tokens), ("cached_input_tokens", cached),
                   ("output_tokens", output_tokens)):
        CALL_LOG["usage"][key] += n


def model_report(rows: list[dict[str, Any]]) -> dict[str, str]:
    """Report lines naming the models that answered, with a warning if one was not the requested model or they mix."""
    answered: dict[str, int] = {}
    unasked: set[str] = set()
    for r in rows:
        models = r.get("model_answered") or ([] if r["error"] is not None else ["not recorded"])
        for m in models:
            answered[m] = answered.get(m, 0) + 1
            if m not in ("not recorded", r["model"]):
                unasked.add(f"requested {r['model']}, answered by {m}")
    out = {"model answered": ", ".join(f"{m} ({n} rows)" for m, n in answered.items()) or "no answers"}
    warnings = sorted(unasked)
    if len(answered.keys() - {"not recorded"}) > 1:
        warnings.append("this run mixes model versions")
    if warnings:
        out["WARNING"] = "; ".join(warnings)
    return out


def _backoff(attempt: int) -> float:
    return 5.0 * 2 ** (attempt - 1)


def _retry_wait(exc: urllib.error.HTTPError, detail: str, attempt: int) -> float:
    header = exc.headers.get("Retry-After") if exc.headers else None
    if header and header.strip().isdigit():
        return float(header)
    found = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', detail)
    return float(found.group(1)) if found else _backoff(attempt)


def _gemini_post(api_key: str, model: str, payload: dict[str, Any], timeout: int = 120) -> dict[str, Any]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    for attempt in range(1, MAX_TRIES + 1):
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            used = data.get("usageMetadata") or {}
            log_answer(data.get("modelVersion"), used.get("promptTokenCount", 0) + used.get("toolUsePromptTokenCount", 0),
                       used.get("cachedContentTokenCount", 0),
                       used.get("candidatesTokenCount", 0) + used.get("thoughtsTokenCount", 0))
            return data
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            if exc.code in (401, 402, 403) or "API_KEY_INVALID" in detail or (exc.code == 429 and "PerDay" in detail):
                raise StopRunError(f"Gemini API HTTP {exc.code}: {detail}") from exc
            if exc.code not in (429, 503):
                raise RuntimeError(f"Gemini API HTTP {exc.code}: {detail}") from exc
            if attempt == MAX_TRIES:
                raise RateLimitError(f"Gemini API HTTP {exc.code} after {MAX_TRIES} tries: {detail}") from exc
            time.sleep(_retry_wait(exc, detail, attempt))
            CALL_LOG["retries"] += 1
        except (TimeoutError, urllib.error.URLError) as exc:
            if not isinstance(getattr(exc, "reason", exc), TimeoutError):
                raise
            if attempt == MAX_TRIES:
                raise RateLimitError(f"Gemini API timed out after {timeout} s, {MAX_TRIES} tries") from exc
            time.sleep(_backoff(attempt))
            CALL_LOG["retries"] += 1
    raise AssertionError("unreachable")


def gemini_tool_loop(
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    function_declarations: list[dict[str, Any]],
    execute_tool: Callable[[str, dict[str, Any]], dict[str, Any]] | None,
    max_turns: int = MAX_TOOL_TURNS,
    timeout: int = 120,
) -> tuple[dict[str, Any], str]:
    """Pure-stdlib Gemini REST generateContent loop with optional MCP tool calling."""
    contents: list[dict[str, Any]] = [{"role": "user", "parts": [{"text": user_prompt}]}]
    for _ in range(max_turns):
        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
        }
        if function_declarations:
            payload["tools"] = [{"functionDeclarations": function_declarations}]
        data = _gemini_post(api_key, model, payload, timeout=timeout)
        candidates = data.get("candidates") or []
        if not candidates:
            raise RuntimeError(f"Gemini API returned no candidates: {data}")
        content = candidates[0].get("content") or {}
        parts = content.get("parts") or []
        contents.append({"role": content.get("role", "model"), "parts": parts})

        fn_calls = [p["functionCall"] for p in parts if "functionCall" in p]
        if fn_calls:
            if execute_tool is None:
                raise RuntimeError("Gemini API requested a tool call but no tool executor is configured")
            fn_responses = []
            for fc in fn_calls:
                name = fc["name"]
                args = fc.get("args") or {}
                result = execute_tool(name, args)
                CALL_LOG["tool_calls"].append({"tool": name, "arguments": args, "result": result})
                fn_responses.append({
                    "functionResponse": {
                        "name": name,
                        "response": {"result": result},
                    }
                })
            contents.append({"role": "user", "parts": fn_responses})
            continue

        text = "\n".join(p.get("text", "") for p in parts if "text" in p).strip()
        return parse_json_response(text), text
    raise RuntimeError(f"Gemini tool-calling loop exceeded {max_turns} turns")


def call_gemini_api_sync(
    arm: str,
    scenario: dict[str, Any],
    model: str | None = None,
    timeout: int = 120,
) -> tuple[dict[str, Any], str]:
    if not model:
        raise ValueError("a Gemini model id is required (--model)")
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set")
    use_model = model
    if arm == "alone":
        return gemini_tool_loop(
            api_key=api_key,
            model=use_model,
            system_prompt=build_system_prompt(arm),
            user_prompt=build_user_prompt(scenario),
            function_declarations=[],
            execute_tool=None,
            timeout=timeout,
        )
    return asyncio.run(_call_gemini_api_with_mcp(arm, scenario, api_key, use_model, timeout=timeout))


def format_exception(exc: BaseException) -> str:
    """Recursively unwrap BaseExceptionGroup/ExceptionGroup into readable sub-exception text."""
    if isinstance(exc, BaseExceptionGroup):
        parts = [format_exception(sub) for sub in exc.exceptions]
        return "; ".join(parts)
    return f"{type(exc).__name__}: {exc}"


def _payload_or_error(result: Any) -> dict[str, Any]:
    """Extract JSON payload from an MCP CallToolResult without raising on tool errors."""
    if getattr(result, "is_error", False):
        texts = [getattr(c, "text", str(c)) for c in (getattr(result, "content", None) or [])]
        return {"error": "; ".join(t for t in texts if t) or "MCP tool returned an error"}
    if getattr(result, "structured_content", None):
        return result.structured_content
    content = getattr(result, "content", None) or []
    if not content:
        return {"error": "MCP tool returned empty content"}
    text = getattr(content[0], "text", "")
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return {"error": text}
    return parsed if isinstance(parsed, dict) else {"result": parsed}


async def _call_gemini_api_with_mcp(
    arm: str,
    scenario: dict[str, Any],
    api_key: str,
    model: str,
    timeout: int = 120,
) -> tuple[dict[str, Any], str]:
    from mcp.client import Client  # noqa: PLC0415
    from mcp.client.stdio import StdioServerParameters  # noqa: PLC0415

    cfg, _ = _mcp_server_config(arm)
    srv = next(iter(cfg["mcpServers"].values()))
    params = StdioServerParameters(command=srv["command"], args=srv["args"])
    async with Client(params) as client:
        listed = await client.list_tools()
        decls = [
            {
                "name": t.name,
                "description": t.description or "",
                "parameters": _sanitize_gemini_schema(t.input_schema),
            }
            for t in listed.tools
        ]
        contents: list[dict[str, Any]] = [
            {"role": "user", "parts": [{"text": build_user_prompt(scenario)}]}
        ]
        for _ in range(MAX_TOOL_TURNS):
            payload: dict[str, Any] = {
                "systemInstruction": {"parts": [{"text": build_system_prompt(arm)}]},
                "contents": contents,
                "tools": [{"functionDeclarations": decls}],
            }
            data = await asyncio.to_thread(_gemini_post, api_key, model, payload, timeout)
            candidates = data.get("candidates") or []
            if not candidates:
                raise RuntimeError(f"Gemini API returned no candidates: {data}")
            content = candidates[0].get("content") or {}
            parts = content.get("parts") or []
            contents.append({"role": content.get("role", "model"), "parts": parts})
            fn_calls = [p["functionCall"] for p in parts if "functionCall" in p]
            if fn_calls:
                fn_responses = []
                for fc in fn_calls:
                    name = fc["name"]
                    call_args = fc.get("args") or {}
                    try:
                        res = _payload_or_error(await client.call_tool(name, call_args))
                    except Exception as exc:  # noqa: BLE001 - feed tool error back to LLM instead of crashing TaskGroup
                        res = {"error": format_exception(exc)}
                    CALL_LOG["tool_calls"].append({"tool": name, "arguments": call_args, "result": res})
                    fn_responses.append({
                        "functionResponse": {"name": name, "response": {"result": res}}
                    })
                contents.append({"role": "user", "parts": fn_responses})
                continue
            text = "\n".join(p.get("text", "") for p in parts if "text" in p).strip()
            return parse_json_response(text), text
        raise RuntimeError(f"Gemini MCP tool-calling loop exceeded {MAX_TOOL_TURNS} turns")


def load_checkpoint(path: Path, keep_errors: bool = False) -> dict[tuple[str, str], dict[str, Any]]:
    """Load finished records from a JSONL checkpoint file: an answer, or malformed JSON twice (a format failure).

    keep_errors, for held-out runs: a crash is finished too, so that a resumed run asks only what was never answered.
    """
    completed: dict[tuple[str, str], dict[str, Any]] = {}
    if not path.exists():
        return completed
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not (isinstance(rec, dict) and rec.get("arm") and rec.get("scenario_id")):
            continue
        if rec.get("error") is None:
            completed[(rec["arm"], rec["scenario_id"])] = rec
        elif rec.get("error_kind") == "format" and rec.get("format_retry") or keep_errors and rec.get("error_kind") != "not run":
            failed = {"status": "error", "error_kind": rec.get("error_kind", "crash"), "error": rec["error"]}
            completed[(rec["arm"], rec["scenario_id"])] = {**rec, "response": failed}
    return completed


_SESSION_ID = re.compile(r'((?:session_id|uuid)\\*"\s*:\s*\\*")[^"\\]*')
_HOME = re.compile(r"/(?:home|Users)/[^/\s\"'\\]+")


def redact(text: str) -> str:
    """Remove CLI session ids, home-folder paths and the API key before text is stored or printed."""
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if key:
        text = text.replace(key, "<key>")
    return _HOME.sub("~", _SESSION_ID.sub(r"\1<redacted>", text))


def _redact_all(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: _redact_all(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_all(v) for v in value]
    return value


def append_checkpoint(path: Path, record: dict[str, Any]) -> None:
    record = {
        k: _redact_all(v) if k in ("error", "raw_text", "tool_calls", "format_retry") else v for k, v in record.items()
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")
        f.flush()
        os.fsync(f.fileno())


def _cost(usage: dict[str, int] | None, prices: tuple[float, float]) -> float:
    """Dollars at the given prices per million input and output tokens; cached input at the full price."""
    return ((usage or {}).get("input_tokens", 0) * prices[0] + (usage or {}).get("output_tokens", 0) * prices[1]) / 1e6


def run_live_with_checkpoint(
    arms: list[str],
    scenarios: list[dict[str, Any]],
    checkpoint_path: Path,
    call_fn: Callable[[str, dict[str, Any]], tuple[dict[str, Any], str]],
    backend: str,
    model: str | None,
    delay: float = 0.0,
    max_cost: float | None = None,
    prices: tuple[float, float] = (0.0, 0.0),
    keep_errors: bool = False,
) -> dict[str, dict[str, Any]]:
    completed = load_checkpoint(checkpoint_path, keep_errors)
    costs = [_cost(json.loads(line).get("usage"), prices) for line in checkpoint_path.read_text(encoding="utf-8").splitlines()
             ] if checkpoint_path.exists() else []
    pending = [
        (arm, sc)
        for arm in arms
        for sc in scenarios
        if (arm, sc["id"]) not in completed
    ]

    errors: dict[tuple[str, str], dict[str, Any]] = {}
    total_pending = len(pending)
    for idx, (arm, sc) in enumerate(pending):
        if max_cost is not None and sum(costs) + max(costs, default=0.0) > max_cost:
            why = f"stopped at ${sum(costs):.3f}: the next call could pass the limit of ${max_cost:.2f}"
            errors |= {(a, s["id"]): {"status": "error", "error_kind": "not run", "error": why} for a, s in pending[idx:]}
            print(why, flush=True)
            break
        ts = datetime.datetime.now().isoformat(timespec="seconds")
        reset_call_log()
        format_retry: dict[str, Any] | None = None
        try:
            try:
                parsed, raw_text = call_fn(arm, sc)
            except Exception as exc:  # noqa: BLE001 - malformed final JSON gets one second try; anything else goes on
                if _error_kind(exc) != "format":
                    raise
                format_retry = {"error": format_exception(exc), "tool_calls": CALL_LOG["tool_calls"]}
                CALL_LOG["tool_calls"] = []
                print(f"[{idx + 1}/{total_pending}] {arm} {sc['id']}: malformed final JSON, second try", flush=True)
                if delay > 0:
                    time.sleep(delay)
                parsed, raw_text = call_fn(arm, sc)
            rec = {
                "arm": arm,
                "scenario_id": sc["id"],
                "backend": backend,
                "model": model,
                "timestamp": ts,
                "response": parsed,
                "raw_text": raw_text,
                "error": None,
                "retries": CALL_LOG["retries"],
                "format_retry": format_retry,
                "tool_calls": CALL_LOG["tool_calls"],
                "model_answered": CALL_LOG["model_answered"],
                "usage": CALL_LOG["usage"],
            }
            completed[(arm, sc["id"])] = rec
            scored = score_scenario(sc, parsed, tool_refused(rec["tool_calls"]))
            if scored["passed"] is None:
                print(f"[{idx + 1}/{total_pending}] {arm} {sc['id']}: UNSCORABLE ({scored['unscorable']})", flush=True)
            elif scored["passed"]:
                print(f"[{idx + 1}/{total_pending}] {arm} {sc['id']}: PASS", flush=True)
            else:
                detail = "; ".join(scored["failures"])
                print(f"[{idx + 1}/{total_pending}] {arm} {sc['id']}: FAIL [{', '.join(scored['reasons'])}] ({detail})", flush=True)
        except Exception as exc:  # noqa: BLE001 - record and keep checkpoint intact
            err_text = redact(format_exception(exc))
            kind = _error_kind(exc)
            errors[(arm, sc["id"])] = {"status": "error", "error_kind": kind, "error": err_text}
            rec = {
                "arm": arm,
                "scenario_id": sc["id"],
                "backend": backend,
                "model": model,
                "timestamp": ts,
                "response": None,
                "raw_text": None,
                "error": err_text,
                "error_kind": kind,
                "retries": CALL_LOG["retries"],
                "format_retry": format_retry,
                "tool_calls": CALL_LOG["tool_calls"],
                "model_answered": CALL_LOG["model_answered"],
                "usage": CALL_LOG["usage"],
            }
            print(f"[{idx + 1}/{total_pending}] {arm} {sc['id']}: ERROR [{kind}] ({err_text})", flush=True)
            if isinstance(exc, StopRunError) or (isinstance(exc, BaseExceptionGroup) and exc.subgroup(StopRunError)):
                append_checkpoint(checkpoint_path, rec)
                for a, s in pending[idx + 1:]:
                    errors[(a, s["id"])] = {"status": "error", "error_kind": "not run", "error": err_text}
                print(f"Stopped: every later call would fail too. Continue later with --resume {checkpoint_path}", flush=True)
                break
        append_checkpoint(checkpoint_path, rec)
        costs.append(_cost(rec["usage"], prices))
        if delay > 0 and idx < total_pending - 1:
            time.sleep(delay)

    arm_scores: dict[str, dict[str, Any]] = {}
    for arm in arms:
        responses = {
            sc["id"]: completed[(arm, sc["id"])]["response"] if (arm, sc["id"]) in completed else errors[(arm, sc["id"])]
            for sc in scenarios
            if (arm, sc["id"]) in completed or (arm, sc["id"]) in errors
        }
        refused = {i for (a, i), rec in completed.items() if a == arm and tool_refused(rec.get("tool_calls"))}
        arm_scores[arm] = score_run(scenarios, responses, refused)
    return arm_scores


def _payload(result: Any) -> dict[str, Any]:
    assert not result.is_error, f"MCP tool error: {result}"
    if getattr(result, "structured_content", None):
        return result.structured_content
    return json.loads(result.content[0].text)


async def _dry_run_catala_mcp(scenarios: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    from mcp.client import Client  # noqa: PLC0415
    from mcp.client.stdio import StdioServerParameters  # noqa: PLC0415

    py = str(ROOT / ".venv-mcp" / "bin" / "python")
    params = StdioServerParameters(command=py, args=["-m", "mcp_server.server"])
    responses: dict[str, dict[str, Any]] = {}
    async with Client(params) as client:
        listed = await client.list_tools()
        tools = sorted(t.name for t in listed.tools)
        for sc in scenarios:
            args: dict[str, Any] = {
                "household": sc["household"],
                "programs": sc["programs"],
                "period": sc["tax_year"],
            }
            if sc.get("state") is not None:
                args["state"] = sc["state"]
            if sc.get("unknown_facts") is not None:
                args["unknown_facts"] = sc["unknown_facts"]
            raw = _payload(await client.call_tool("calculate", args))
            responses[sc["id"]] = raw
    return responses, {"stdio_ok": True, "tools": tools}


async def _dry_run_policyengine_mcp(scenarios: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    from mcp.client import Client  # noqa: PLC0415
    from mcp.client.stdio import StdioServerParameters  # noqa: PLC0415

    py = str(ROOT / ".venv-policyengine" / "bin" / "python")
    params = StdioServerParameters(command=py, args=["-m", "eval.pe_mcp_server"])
    async with Client(params) as client:
        listed = await client.list_tools()
        tools = sorted(t.name for t in listed.tools)
        smoke = _payload(await client.call_tool("calculate", {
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
    responses = {sc["id"]: {"status": "dry_run_no_llm"} for sc in scenarios}
    return responses, {
        "stdio_ok": True,
        "tools": tools,
        "smoke_eitc_2025": smoke["results"]["eitc"],
        "policyengine_us_version": smoke["policyengine_us_version"],
        "policyengine_core_version": smoke["policyengine_core_version"],
    }


async def _run_dry(arms: list[str], scenarios: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    arm_scores: dict[str, dict[str, Any]] = {}
    arm_meta: dict[str, Any] = {}
    for arm in arms:
        if arm == "alone":
            responses = {sc["id"]: {"status": "dry_run_no_llm"} for sc in scenarios}
            arm_meta[arm] = {"stdio_ok": None, "note": "dry-run: no LLM API call performed"}
        elif arm == "catala_mcp":
            responses, meta = await _dry_run_catala_mcp(scenarios)
            arm_meta[arm] = meta
        elif arm == "policyengine_mcp":
            responses, meta = await _dry_run_policyengine_mcp(scenarios)
            arm_meta[arm] = meta
        else:
            raise ValueError(f"Unknown arm {arm!r}; choose from {ARMS}")
        arm_scores[arm] = score_run(scenarios, responses)
    return arm_scores, arm_meta


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Week 6 3-way eval runner")
    parser.add_argument("--arms", nargs="+", choices=ARMS, default=list(ARMS))
    parser.add_argument("--limit", type=int, default=None, help="Run only N scenarios")
    parser.add_argument("--scenario-ids", nargs="+", default=None, metavar="ID", help="Run only these scenarios (dev split)")
    parser.add_argument("--max-cost", type=float, default=None, help="Stop before a call that could pass this many dollars")
    parser.add_argument("--prices", type=float, nargs=2, default=None, metavar=("IN", "OUT"), help="Dollars per million tokens, for --max-cost")
    parser.add_argument("--dry-run", action="store_true", help="Verify stdio wiring without calling LLM APIs")
    parser.add_argument("--backend", choices=BACKENDS, default="auto", help="Live backend (default: auto)")
    parser.add_argument("--model", required=True, help="Exact model id, recorded in every result row")
    parser.add_argument("--delay", type=float, default=0.0, help="Seconds to sleep between live calls")
    parser.add_argument("--resume", type=Path, default=None, help="Existing JSONL checkpoint to resume")
    parser.add_argument("--timeout", type=int, default=180, help="Per-call timeout in seconds")
    parser.add_argument("--claude-bare", action="store_true", help="Force --bare on claude-cli (API key only)")
    parser.add_argument("--out-dir", type=Path, default=RESULTS_DIR)
    parser.add_argument("--split", choices=SPLITS, default="dev", help="Scenario split (default: dev)")
    parser.add_argument("--skip-unscorable", action="store_true", help="Leave out scenarios without an official answer")
    parser.add_argument("--confirm-heldout", action="store_true", help="Required with --split heldout")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    if args.split != "dev" and not args.confirm_heldout:
        parser.error(f"--split {args.split} also requires --confirm-heldout")

    if args.scenario_ids and (args.split != "dev" or args.limit is not None):
        parser.error("--scenario-ids can't be combined with a heldout split or --limit")
    if args.max_cost is not None and not args.prices:
        parser.error("--max-cost needs --prices")

    scenarios = _select_scenarios(args.limit, args.split, args.skip_unscorable)
    if args.scenario_ids:
        if unknown := set(args.scenario_ids) - {sc["id"] for sc in scenarios}:
            parser.error(f"unknown scenario ids: {', '.join(sorted(unknown))}")
        scenarios = [sc for sc in scenarios if sc["id"] in args.scenario_ids]
    partial = {"partial": "partial, not for comparison"} if args.scenario_ids or set(args.arms) != set(ARMS) else {}
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    args.out_dir.mkdir(parents=True, exist_ok=True)

    if args.dry_run:
        arm_scores, arm_meta = asyncio.run(_run_dry(args.arms, scenarios))
        metadata: dict[str, Any] = {
            **partial,
            "date": datetime.date.today().isoformat(),
            "timestamp": stamp,
            "mode": "dry-run",
            "split": args.split,
            "scenarios_run": len(scenarios),
            "arms": list(args.arms),
            "arm_checks": arm_meta,
        }
        json_path = args.out_dir / f"eval_dry_run_{stamp}.json"
        md_path = args.out_dir / f"eval_dry_run_{stamp}.md"
    else:
        backend = detect_backend() if args.backend == "auto" else args.backend
        if backend == "claude-cli" and not args.model.startswith("claude-"):
            parser.error("--model needs an exact id such as claude-sonnet-5-6: an alias moves between releases")
        checkpoint_path = args.resume or (args.out_dir / f"eval_{backend}_{stamp}.jsonl")

        def _call(arm: str, sc: dict[str, Any]) -> tuple[dict[str, Any], str]:
            if backend == "claude-cli":
                return call_claude_cli(arm, sc, model=args.model, timeout=args.timeout, force_bare=args.claude_bare)
            if backend == "gemini-api":
                return call_gemini_api_sync(arm, sc, model=args.model, timeout=args.timeout)
            if backend == "gemini-cli":
                return call_gemini_cli(arm, sc, model=args.model, timeout=args.timeout)
            raise ValueError(f"Unsupported backend {backend!r}")

        arm_scores = run_live_with_checkpoint(
            arms=list(args.arms),
            scenarios=scenarios,
            checkpoint_path=checkpoint_path,
            call_fn=_call,
            backend=backend,
            model=args.model,
            delay=args.delay,
            max_cost=args.max_cost,
            prices=tuple(args.prices or (0.0, 0.0)),
            keep_errors=args.split != "dev",
        )
        rows = load_checkpoint(checkpoint_path, args.split != "dev")
        metadata = {
            **partial,
            "date": datetime.date.today().isoformat(),
            "timestamp": stamp,
            "mode": "live",
            "backend": backend,
            "model": args.model,
            **model_report([json.loads(line) for line in checkpoint_path.read_text(encoding="utf-8").splitlines()]
                           if checkpoint_path.exists() else []),
            "delay_seconds": args.delay,
            "checkpoint": str(checkpoint_path),
            "split": args.split,
            "limit": args.limit,
            "scenarios_run": len(scenarios),
            "arms": list(args.arms),
            "second try after malformed JSON": ", ".join(
                f"{a} {sum(1 for (arm, _), row in rows.items() if arm == a and row.get('format_retry'))}" for a in args.arms),
            "not run (left out of scores)": ", ".join(f"{a} {len(s['not_run'])}" for a, s in arm_scores.items()),
        }
        json_path = args.out_dir / f"eval_{backend}_{stamp}.json"
        md_path = args.out_dir / f"eval_{backend}_{stamp}.md"

    json_path.write_text(
        json.dumps({"metadata": metadata, "scores": arm_scores}, indent=2) + "\n",
        encoding="utf-8",
    )
    md_path.write_text(format_markdown_report(metadata, arm_scores), encoding="utf-8")

    print(f"Wrote {json_path}")
    print(f"Wrote {md_path}")
    if not args.dry_run:
        print(f"Checkpoint: {metadata['checkpoint']}")
        print(f"Model answered: {metadata['model answered']}")
        if "WARNING" in metadata:
            print(f"WARNING: {metadata['WARNING']}")
    for arm, s in arm_scores.items():
        i, r = s["in_scope"], s["refusal"]
        print(f"  {arm}: in-scope {i['passed']}/{i['total']} ({i['passed_within_10']} within $10), refusal {r['passed']}/{r['total']} ({r['passed_within_10']} within $10), not run {len(s['not_run'])}, wrong amounts {s['wrong_amounts']} ({s['wrong_amounts_within_10']} only within $10), failure reasons {s['reasons']}")


if __name__ == "__main__":
    main()
