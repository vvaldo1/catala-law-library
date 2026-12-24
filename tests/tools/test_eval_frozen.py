"""eval/FROZEN.md must record the current SHA-256 of the scorer, the system prompts, both MCP servers' tool docstrings and the held-out scenario files."""

import ast
import hashlib
import json
import re
import unittest
from pathlib import Path

from eval import pe_mcp_server, run_eval
from laws import RULES_VERSION
from mcp_server import schema

ROOT = Path(__file__).resolve().parents[2]
SERVERS = ("mcp_server/server.py", "eval/pe_mcp_server.py")
UNPUBLISHED = "eval/scenarios/heldout_2/scenarios.json"  # stays out of git until its three runs are finished; only its hash is public


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _tool_docstrings(path: Path) -> dict[str, str]:
    """Docstrings of functions decorated with <x>.tool(...), keyed by tool name (read with ast: no mcp import)."""
    out = {}
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.FunctionDef):
            for d in node.decorator_list:
                if isinstance(d, ast.Call) and getattr(d.func, "attr", None) == "tool":
                    name = next((k.value.value for k in d.keywords if k.arg == "name"), node.name)
                    out[name] = ast.get_docstring(node) or ""
    return out


def _files_hash(*folders: str) -> str:
    """One hash over every file of the folders, names included; caches are left out."""
    files = sorted(f for d in folders for f in (ROOT / d).rglob("*") if f.is_file() and "__pycache__" not in f.parts)
    return _sha("".join(f"{f.relative_to(ROOT).as_posix()} {hashlib.sha256(f.read_bytes()).hexdigest()}\n" for f in files))


def current_hashes() -> dict[str, str]:
    hashes = {"eval/scorer.py": hashlib.sha256((ROOT / "eval" / "scorer.py").read_bytes()).hexdigest()}
    hashes[f"rules {RULES_VERSION} and tool code: laws/, mcp_server/ (every file)"] = _files_hash("laws", "mcp_server")
    for rel in ("eval/pe_mcp_server.py", "eval/run_eval.py", "eval/requirements-pe-mcp.lock"):
        hashes[rel] = hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()
    for arm in run_eval.ARMS:
        hashes[f"system prompt ({arm})"] = _sha(run_eval.build_system_prompt(arm))
    for rel in SERVERS:
        for name, doc in sorted(_tool_docstrings(ROOT / rel).items()):
            hashes[f"{rel} tool {name} docstring"] = _sha(doc)
    hashes["mcp_server/schema.py calculate input schema"] = _sha(json.dumps(
        [schema.HOUSEHOLD_SCHEMA, schema.PROGRAMS_SCHEMA, schema.PERIOD_SCHEMA, schema.STATE_SCHEMA, schema.UNKNOWN_FACTS_SCHEMA]))
    hashes["eval/pe_mcp_server.py calculate input schema"] = _sha(json.dumps(
        [pe_mcp_server.SITUATION_SCHEMA, pe_mcp_server.YEAR_SCHEMA, pe_mcp_server.VARIABLES_SCHEMA]))
    for f in [f for split in ("heldout", "heldout_2") for f in sorted((ROOT / "eval" / "scenarios" / split).glob("*.json"))]:
        hashes[f.relative_to(ROOT).as_posix()] = hashlib.sha256(f.read_bytes()).hexdigest()
    return hashes


def table_errors(recorded: dict[str, str], current: dict[str, str]) -> list[str]:
    """The inputs whose recorded hash is missing, old or left over. A recorded hash of the unpublished questions needs no file."""
    return sorted(k for k in recorded.keys() | current.keys()
                  if recorded.get(k) != current.get(k) and not (k == UNPUBLISHED and k not in current))


class FrozenTest(unittest.TestCase):
    def test_reads_every_tool_of_both_servers(self):
        self.assertEqual(sorted(_tool_docstrings(ROOT / SERVERS[0])), ["calculate", "coverage", "required_facts"])
        self.assertEqual(sorted(_tool_docstrings(ROOT / SERVERS[1])), ["calculate"])

    def test_frozen_md_matches_current_hashes(self):
        text = (ROOT / "eval" / "FROZEN.md").read_text(encoding="utf-8")
        recorded = dict(re.findall(r"^\| (.+?) \| `([0-9a-f]{64})` \|$", text, re.M))
        current = current_hashes()
        table = "\n".join(f"| {k} | `{v}` |" for k, v in current.items())
        self.assertEqual(table_errors(recorded, current), [], "eval/FROZEN.md is out of date; its table must read:\n" + table)

    def test_the_unpublished_questions_need_a_hash_but_no_file(self):
        base = {"eval/scorer.py": "a"}
        for name, recorded, current, wrong in (
                ("a copy without the file", {**base, UNPUBLISHED: "q"}, base, []),
                ("the file with its hash", {**base, UNPUBLISHED: "q"}, {**base, UNPUBLISHED: "q"}, []),
                ("not written yet", base, base, []),
                ("the file without a hash", base, {**base, UNPUBLISHED: "q"}, [UNPUBLISHED]),
                ("a changed file", {**base, UNPUBLISHED: "q"}, {**base, UNPUBLISHED: "r"}, [UNPUBLISHED]),
                ("another input missing", {**base, "eval/scenarios/heldout/scenarios.json": "h"}, base, ["eval/scenarios/heldout/scenarios.json"]),
                ("another input changed", base, {"eval/scorer.py": "b"}, ["eval/scorer.py"])):
            with self.subTest(name):
                self.assertEqual(table_errors(recorded, current), wrong)

    def test_the_question_folder_stays_out_of_git_until_it_is_published(self):
        ignored = "/eval/scenarios/heldout_2/" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertTrue(ignored or (ROOT / UNPUBLISHED).exists(), "take the folder out of .gitignore only together with publishing the questions")

    def test_no_search_and_no_session_comes_across_the_questions(self):
        """User decision 2026-12-24: searches skip the folder, and the instructions to every AI session say who may open it."""
        self.assertIn("eval/scenarios/heldout_2/", (ROOT / ".ignore").read_text(encoding="utf-8").splitlines())
        for name in ("CLAUDE.md", "GEMINI.md"):
            self.assertIn("No session opens `eval/scenarios/heldout_2/` unless its task is to write, check or run that set.", (ROOT / name).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
