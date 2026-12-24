"""Unit tests for eval/run_eval.py live backends, parser, and checkpoint/resume.

All subprocess and HTTP calls are mocked; no live APIs or CLIs are invoked.
"""

import io
import asyncio
import json
import subprocess
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from eval import run_eval


class ResponseParserTest(unittest.TestCase):
    def test_parses_raw_fenced_and_prose_json(self):
        want = {"determined": True, "eitc": {"you": {"credit": 3409}}}
        raw = json.dumps(want)
        fenced = f"Here is the answer:\n```json\n{raw}\n```\nDone."
        prose = f"Based on the table, {raw} is exact."
        self.assertEqual(run_eval.parse_json_response(raw), want)
        self.assertEqual(run_eval.parse_json_response(fenced), want)
        self.assertEqual(run_eval.parse_json_response(prose), want)

    def test_unwraps_claude_cli_envelope(self):
        inner = {"determined": True, "eitc": {"you": {"credit": 649}}}
        env_text = json.dumps({"type": "result", "result": f"```json\n{json.dumps(inner)}\n```"})
        env_struct = json.dumps({"type": "result", "structured_output": inner})
        self.assertEqual(run_eval.unwrap_cli_output(env_text), inner)
        self.assertEqual(run_eval.unwrap_cli_output(env_struct), inner)

    def test_rejects_invalid_or_empty_output(self):
        for bad in ("", "no json here", "{broken", "[1, 2, 3]"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    run_eval.parse_json_response(bad)

    def test_parses_raw_control_characters_in_json_strings(self):
        raw = '{"refusals": [{"reason": "line 1\nline\t2"}]}'
        want = {"refusals": [{"reason": "line 1\nline\t2"}]}
        for label, text in (
            ("raw", raw),
            ("fenced", f"Here:\n```json\n{raw}\n```"),
            ("prose", f"Answer: {raw} done."),
        ):
            with self.subTest(label=label):
                self.assertEqual(run_eval.parse_json_response(text), want)

    def test_invalid_fenced_json_raises_response_format_error(self):
        for text in (
            '```json\n{"a": 1\n"b": 2}\n```',
            "```json\n{broken}\n```",
            '```json\n{"a": "unterminated\n```',
        ):
            with self.subTest(text=text):
                with self.assertRaises(run_eval.ResponseFormatError):
                    run_eval.parse_json_response(text)


class ClaudeCliBuilderTest(unittest.TestCase):
    def test_alone_vs_mcp_args_and_bare_flag(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            cmd_alone, cfg = run_eval.build_claude_cmd("alone", "prompt", model=None)
            self.assertIsNone(cfg)
            self.assertNotIn("--mcp-config", cmd_alone)
            self.assertNotIn("--bare", cmd_alone)
            self.assertIn("--strict-mcp-config", cmd_alone)
            self.assertIn("--tools", cmd_alone)
            idx = cmd_alone.index("--tools")
            self.assertEqual(cmd_alone[idx + 1], "")

        with mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "sk-test"}, clear=True):
            cmd_bare, _ = run_eval.build_claude_cmd("alone", "prompt", model="sonnet")
            self.assertIn("--bare", cmd_bare)
            self.assertIn("--model", cmd_bare)
            self.assertEqual(cmd_bare[cmd_bare.index("--model") + 1], "sonnet")

        cmd_cat, cfg_cat = run_eval.build_claude_cmd("catala_mcp", "prompt", model=None)
        self.assertIsNotNone(cfg_cat)
        self.assertIn("mcp_server.server", cfg_cat["mcpServers"]["catala"]["args"])
        self.assertIn(".venv-mcp/bin/python", cfg_cat["mcpServers"]["catala"]["command"])
        self.assertIn("--mcp-config", cmd_cat)
        self.assertIn("--allowedTools", cmd_cat)
        self.assertIn("mcp__catala__calculate", cmd_cat[cmd_cat.index("--allowedTools") + 1])

        cmd_pe, cfg_pe = run_eval.build_claude_cmd("policyengine_mcp", "prompt", model=None)
        self.assertIsNotNone(cfg_pe)
        self.assertIn("eval.pe_mcp_server", cfg_pe["mcpServers"]["policyengine"]["args"])
        self.assertIn(".venv-policyengine/bin/python", cfg_pe["mcpServers"]["policyengine"]["command"])
        self.assertIn("mcp__policyengine__calculate", cmd_pe[cmd_pe.index("--allowedTools") + 1])

    def test_prompt_follows_double_dash_so_variadic_flags_cannot_take_it(self):
        for arm in run_eval.ARMS:
            with self.subTest(arm=arm):
                cmd, _ = run_eval.build_claude_cmd(arm, "Tax year: 2025 question", model=None)
                self.assertEqual(cmd[-2:], ["--", "Tax year: 2025 question"])

    def test_mcp_servers_can_import_the_repo_from_any_folder(self):
        for arm in ("catala_mcp", "policyengine_mcp"):
            with self.subTest(arm=arm):
                cfg, _ = run_eval._mcp_server_config(arm)
                (server,) = cfg["mcpServers"].values()
                self.assertEqual(server["env"], {"PYTHONPATH": str(run_eval.ROOT)})

    def test_every_arm_is_isolated_from_user_level_configuration(self):
        for arm in run_eval.ARMS:
            with self.subTest(arm=arm), mock.patch.dict("os.environ", {}, clear=True):
                cmd, _ = run_eval.build_claude_cmd(arm, "prompt", model="sonnet")
                self.assertEqual(cmd[cmd.index("--setting-sources") + 1], "")
                self.assertEqual(json.loads(cmd[cmd.index("--settings") + 1]), {"disableAllHooks": True})
                self.assertIn("--disable-slash-commands", cmd)
                self.assertIn("--strict-mcp-config", cmd)
                self.assertNotIn("--safe-mode", cmd)  # drops --mcp-config servers
                self.assertNotIn("--bare", cmd)  # drops subscription login

    def test_mocked_claude_cli_call_returns_parsed_json(self):
        expected = {"determined": True, "eitc": {"you": {"eligible": True, "credit": 3409}}}
        fake_stdout = json.dumps({"type": "result", "result": json.dumps(expected)})
        sc = {"id": "c1", "tax_year": 2025, "category": "clean", "prompt": "Test question?"}
        with mock.patch("eval.run_eval.subprocess.run") as mock_run:
            mock_run.return_value = mock.Mock(returncode=0, stdout=fake_stdout, stderr="")
            parsed, raw_text = run_eval.call_claude_cli("alone", sc, model=None, timeout=30)
        self.assertEqual(parsed, expected)
        self.assertEqual(raw_text, fake_stdout)
        mock_run.assert_called_once()

    def test_claude_cli_uses_stream_json_and_records_tool_calls(self):
        answer = {"determined": True, "eitc": {"you": {"credit": 3409}}}
        args = {"household": {"people": [{"id": "you"}]}, "programs": ["eitc"], "period": 2025}
        tool_out = {"determined": True, "programs": {"eitc": {"units": {"you": {"credit": 3409}}}}}
        events = [
            {"type": "system", "subtype": "init", "session_id": "s",
             "mcp_servers": [{"name": "catala", "status": "connected", "source": "dynamic"}]},
            {"type": "assistant", "message": {"content": [
                {"type": "text", "text": "Calling the tool."},
                {"type": "tool_use", "id": "tu1", "name": "mcp__catala__calculate", "input": args},
                {"type": "tool_use", "id": "tu2", "name": "mcp__catala__coverage", "input": {}},
            ]}},
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "tu1", "content": [{"type": "text", "text": json.dumps(tool_out)}]},
                {"type": "tool_result", "tool_use_id": "tu2", "content": "server not reachable", "is_error": True},
            ]}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": json.dumps(answer)}]}},
            {"type": "result", "subtype": "success", "result": json.dumps(answer)},
        ]
        stdout = "\n".join(json.dumps(e) for e in events) + "\n"
        sc = {"id": "c1", "tax_year": 2025, "category": "clean", "prompt": "Test question?"}
        run_eval.CALL_LOG["tool_calls"] = []
        with mock.patch("eval.run_eval.subprocess.run") as mock_run:
            mock_run.return_value = mock.Mock(returncode=0, stdout=stdout, stderr="")
            parsed, _ = run_eval.call_claude_cli("catala_mcp", sc, model=None, timeout=30)
        cmd = mock_run.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--output-format") + 1], "stream-json")
        self.assertIn("--verbose", cmd)
        self.assertEqual(parsed, answer)
        self.assertEqual(run_eval.CALL_LOG["tool_calls"], [
            {"tool": "calculate", "arguments": args, "result": tool_out},
            {"tool": "coverage", "arguments": {}, "result": {"error": "server not reachable"}},
        ])


def _claude_events(*servers, result):
    init = {"type": "system", "subtype": "init", "mcp_servers": [{"name": n, "status": s} for n, s in servers]}
    return "\n".join(json.dumps(e) for e in (init, {"type": "result", "subtype": "success", **result})) + "\n"


ANSWER = {"result": json.dumps({"eitc": {"you": {"credit": 100}}})}
# Fields of the result event claude 2.1.353 printed in eval_claude-cli_20261221_070705.jsonl
USAGE_LIMIT = {
    "is_error": True, "terminal_reason": "api_error", "api_error_status": 429, "api_error": "usage_limit_reached",
    "result": "You've hit your 5-hour limit \u00b7 resets 10am (America/Los_Angeles)",
}


class ClaudeCliNotRunTest(unittest.TestCase):
    SCENARIOS = [
        {"id": f"s{i}", "category": "clean", "tax_year": 2025, "expected": {"eitc": {"you": {"credit": 100}}}, "prompt": "p"}
        for i in (1, 2, 3)
    ]

    def _run(self, ckpt, arms, outputs, scenarios=None, **kw):
        procs = [mock.Mock(returncode=rc, stdout=out, stderr="") for rc, out in outputs]
        with mock.patch("eval.run_eval.subprocess.run", side_effect=procs) as run, mock.patch("builtins.print"):
            scores = run_eval.run_live_with_checkpoint(
                arms=arms, scenarios=scenarios or self.SCENARIOS, checkpoint_path=ckpt,
                call_fn=lambda a, sc: run_eval.call_claude_cli(a, sc, model="sonnet"),
                backend="claude-cli", model="sonnet", **kw,
            )
        rows = [json.loads(line) for line in ckpt.read_text(encoding="utf-8").splitlines()]
        return scores, rows, run.call_count

    def test_unconnected_mcp_server_is_not_run_and_never_scored(self):
        for label, servers in (
            ("failed", [("catala", "failed")]),
            ("pending", [("catala", "pending")]),
            ("missing", []),
        ):
            with self.subTest(label=label), tempfile.TemporaryDirectory() as tmp:
                scores, rows, _ = self._run(
                    Path(tmp) / "run.jsonl", ["catala_mcp"], [(0, _claude_events(*servers, result=ANSWER))],
                    scenarios=self.SCENARIOS[:1],
                )
                self.assertEqual(rows[0]["error_kind"], "not run")
                self.assertIn("catala", rows[0]["error"])
                self.assertIsNone(rows[0]["response"])
                self.assertEqual((scores["catala_mcp"]["total"], scores["catala_mcp"]["not_run"]), (0, ["s1"]))

    def test_unconnected_server_does_not_stop_the_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            scores, rows, calls = self._run(Path(tmp) / "run.jsonl", ["catala_mcp"], [
                (0, _claude_events(("catala", "failed"), result=ANSWER)),
                (0, _claude_events(("catala", "connected"), result=ANSWER)),
                (0, _claude_events(("catala", "connected"), result=ANSWER)),
            ])
        self.assertEqual(calls, 3)
        self.assertEqual((scores["catala_mcp"]["passed"], scores["catala_mcp"]["total"]), (2, 2))

    def test_usage_limit_stops_the_run_and_resume_finishes_it(self):
        ok = (0, _claude_events(result=ANSWER))
        ok_mcp = (0, _claude_events(("catala", "connected"), result=ANSWER))
        with tempfile.TemporaryDirectory() as tmp:
            ckpt = Path(tmp) / "run.jsonl"
            scores, rows, calls = self._run(
                ckpt, ["alone", "catala_mcp"], [ok, (1, _claude_events(result=USAGE_LIMIT))])
            self.assertEqual(calls, 2)
            self.assertEqual([(r["scenario_id"], r.get("error_kind")) for r in rows], [("s1", None), ("s2", "not run")])
            self.assertIn("5-hour limit", rows[1]["error"])
            self.assertEqual((scores["alone"]["passed"], scores["alone"]["total"]), (1, 1))
            self.assertEqual(scores["alone"]["not_run"], ["s2", "s3"])
            self.assertEqual(scores["catala_mcp"]["total"], 0)
            self.assertEqual(scores["catala_mcp"]["not_run"], ["s1", "s2", "s3"])

            scores, rows, calls = self._run(ckpt, ["alone", "catala_mcp"], [ok, ok, ok_mcp, ok_mcp, ok_mcp])
        self.assertEqual(calls, 5)
        for arm in ("alone", "catala_mcp"):
            self.assertEqual((scores[arm]["passed"], scores[arm]["total"], scores[arm]["not_run"]), (3, 3, []))

    def test_a_heldout_run_resumed_after_a_usage_limit_asks_no_failed_question_again(self):
        """User decision 2026-12-23: resumed, not restarted, and no reruns: a crash stays a failed row."""
        ok, crash = (0, _claude_events(result=ANSWER)), (0, _claude_events(result={"subtype": "error_max_turns", "is_error": True}))
        with tempfile.TemporaryDirectory() as tmp:
            for keep, calls_after in ((False, 2), (True, 1)):
                ckpt = Path(tmp) / f"{keep}.jsonl"
                self._run(ckpt, ["alone"], [ok, crash, (1, _claude_events(result=USAGE_LIMIT))], keep_errors=keep)
                scores, _, calls = self._run(ckpt, ["alone"], [ok, ok], keep_errors=keep)
                with self.subTest(keep=keep):
                    self.assertEqual((calls, scores["alone"]["passed"], scores["alone"]["total"]), (calls_after, 3 - keep, 3))
                    self.assertEqual(scores["alone"]["reasons"], {"crash": 1} if keep else {})

    def test_the_scorer_is_told_when_the_tool_refused(self):
        sc = [{"id": "s1", "category": "refusal", "tax_year": 2025, "prompt": "p", "expected": {"eitc": {"you": {"credit": 100}}, "refusal_contains": "rent"}}]
        for status, passed in (("calculated", 1), ("refused", 0)):
            def call(arm, _sc):
                run_eval.CALL_LOG["tool_calls"].append({"tool": "calculate", "arguments": {}, "result": {"status": status}})  # noqa: B023
                return {"eitc": {"you": {"credit": 100}}}, "{}"
            with self.subTest(status=status), tempfile.TemporaryDirectory() as tmp, mock.patch("builtins.print"):
                for _ in ("live", "read back"):
                    scores = run_eval.run_live_with_checkpoint(["alone"], sc, Path(tmp) / "r.jsonl", call, "b", "m")
                    self.assertEqual(scores["alone"]["passed"], passed)

    def test_usage_limit_wins_over_an_unconnected_server_and_a_zero_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, rows, calls = self._run(
                Path(tmp) / "run.jsonl", ["catala_mcp"], [(0, _claude_events(("catala", "failed"), result=USAGE_LIMIT))])
        self.assertEqual(calls, 1)
        self.assertIn("5-hour limit", rows[0]["error"])

    def test_cli_timeouts_retry_then_record_not_run_in_every_arm(self):
        slow = subprocess.TimeoutExpired(["claude", "SECRET PROMPT"], 180)
        backends = {"claude": run_eval.call_claude_cli, "gemini": run_eval.call_gemini_cli}
        for name, call in backends.items():
            for arm in run_eval.ARMS:
                with self.subTest(backend=name, arm=arm), \
                        mock.patch("eval.run_eval.find_gemini_cli", return_value="/x/gemini"), \
                        mock.patch("eval.run_eval.subprocess.run", side_effect=slow) as run, \
                        mock.patch("eval.run_eval.time.sleep") as sleep:
                    run_eval.CALL_LOG["retries"] = 0
                    with self.assertRaises(run_eval.NotRunError) as caught:
                        call(arm, self.SCENARIOS[0], model="m")
                    self.assertNotIn("SECRET PROMPT", str(caught.exception))
                    self.assertEqual(run.call_count, 5)
                    self.assertEqual([c.args[0] for c in sleep.call_args_list], [5.0, 10.0, 20.0, 40.0])
                    self.assertEqual(run_eval.CALL_LOG["retries"], 4)

    def test_cli_answer_after_a_timeout_is_scored(self):
        ok = mock.Mock(returncode=0, stdout=_claude_events(result=ANSWER), stderr="")
        with mock.patch("eval.run_eval.subprocess.run", side_effect=[subprocess.TimeoutExpired("claude", 180), ok]), \
                mock.patch("eval.run_eval.time.sleep"):
            parsed, _ = run_eval.call_claude_cli("alone", self.SCENARIOS[0], model="m")
        self.assertEqual(parsed, json.loads(ANSWER["result"]))

    def test_http_402_stops_the_run(self):
        bad = {"is_error": True, "api_error_status": 402, "result": "API Error: 402"}
        with tempfile.TemporaryDirectory() as tmp:
            scores, _, calls = self._run(Path(tmp) / "run.jsonl", ["alone"], [(1, _claude_events(result=bad))])
        self.assertEqual((calls, scores["alone"]["not_run"]), (1, ["s1", "s2", "s3"]))

    def test_other_cli_errors_stay_crashes_and_do_not_stop_the_run(self):
        bad = {"is_error": True, "api_error_status": 400, "result": "API Error: 400"}
        with tempfile.TemporaryDirectory() as tmp:
            scores, rows, calls = self._run(
                Path(tmp) / "run.jsonl", ["alone"], [(1, _claude_events(result=bad))] * 3)
        self.assertEqual(calls, 3)
        self.assertEqual(scores["alone"]["reasons"], {"crash": 3})


class GeminiApiClientTest(unittest.TestCase):
    def _fake_http_response(self, body: dict):
        data = json.dumps(body).encode("utf-8")
        resp = io.BytesIO(data)
        resp.__enter__ = lambda s: s
        resp.__exit__ = lambda s, *a: False
        return resp

    def test_single_turn_alone_call(self):
        expected = {"determined": True, "eitc": {"you": {"credit": 384}}}
        body = {
            "candidates": [{
                "content": {
                    "role": "model",
                    "parts": [{"text": f"```json\n{json.dumps(expected)}\n```"}],
                }
            }]
        }
        sc = {"id": "b1", "tax_year": 2025, "category": "boundary", "prompt": "Question?"}
        with mock.patch.dict("os.environ", {"GEMINI_API_KEY": "fake-key"}, clear=False):
            with mock.patch("eval.run_eval.urllib.request.urlopen", return_value=self._fake_http_response(body)) as m:
                parsed, _ = run_eval.call_gemini_api_sync("alone", sc, model="gemini-2.5-flash")
        self.assertEqual(parsed, expected)
        self.assertEqual(m.call_count, 1)

    def test_api_key_never_in_request_url(self):
        key = "fake-test-key-123"
        body = {"candidates": [{"content": {"role": "model", "parts": [{"text": "{}"}]}}]}
        sc = {"id": "b1", "tax_year": 2025, "category": "boundary", "prompt": "Question?"}
        with mock.patch.dict("os.environ", {"GEMINI_API_KEY": key}, clear=False):
            with mock.patch("eval.run_eval.urllib.request.urlopen", return_value=self._fake_http_response(body)) as m:
                run_eval.call_gemini_api_sync("alone", sc, model="gemini-x")
        for call in m.call_args_list:
            req = call.args[0]
            self.assertNotIn(key, req.full_url)
            self.assertNotIn("key=", req.full_url)
            self.assertEqual(req.get_header("X-goog-api-key"), key)
        src = (run_eval.ROOT / "eval" / "run_eval.py").read_text(encoding="utf-8")
        self.assertNotIn("key={", src)

    def test_tool_calling_loop_for_mcp_arm(self):
        final_obj = {"determined": True, "eitc": {"you": {"eligible": True, "credit": 3409}}}
        first = {
            "candidates": [{
                "content": {
                    "role": "model",
                    "parts": [{"functionCall": {"name": "coverage", "args": {}}}],
                }
            }]
        }
        second = {
            "candidates": [{
                "content": {
                    "role": "model",
                    "parts": [{"text": json.dumps(final_obj)}],
                }
            }]
        }
        responses = [self._fake_http_response(first), self._fake_http_response(second)]
        tool_decls = [{"name": "coverage", "description": "Coverage", "parameters": {"type": "object", "properties": {}}}]
        called = []

        def fake_exec(name, args):
            called.append((name, args))
            return {"rules_version": "1.1.0"}

        with mock.patch("eval.run_eval.urllib.request.urlopen", side_effect=responses) as m:
            parsed, _ = run_eval.gemini_tool_loop(
                api_key="fake-key",
                model="gemini-2.5-flash",
                system_prompt="sys",
                user_prompt="usr",
                function_declarations=tool_decls,
                execute_tool=fake_exec,
                max_turns=4,
            )
        self.assertEqual(parsed, final_obj)
        self.assertEqual(called, [("coverage", {})])
        self.assertEqual(m.call_count, 2)


class CheckpointAndResumeTest(unittest.TestCase):
    def test_resume_skips_completed_retries_errors_and_respects_delay(self):
        scenarios = [
            {"id": "s1", "category": "clean", "tax_year": 2025, "expected": {"eitc": {"you": {"credit": 100}}}, "prompt": "p1"},
            {"id": "s2", "category": "clean", "tax_year": 2025, "expected": {"eitc": {"you": {"credit": 200}}}, "prompt": "p2"},
            {"id": "s3", "category": "clean", "tax_year": 2025, "expected": {"eitc": {"you": {"credit": 300}}}, "prompt": "p3"},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            ckpt = Path(tmp) / "run.jsonl"
            # s1 completed cleanly; s2 failed previously with rate limit error; s3 not run yet
            ckpt.write_text(
                json.dumps({"arm": "alone", "scenario_id": "s1", "response": {"eitc": {"you": {"credit": 100}}}, "error": None}) + "\n"
                + json.dumps({"arm": "alone", "scenario_id": "s2", "response": None, "error": "rate limit"}) + "\n",
                encoding="utf-8",
            )
            calls = []

            def fake_call(arm, sc):
                calls.append((arm, sc["id"]))
                val = 200 if sc["id"] == "s2" else 300
                return {"eitc": {"you": {"credit": val}}}, "{}"

            with mock.patch("eval.run_eval.time.sleep") as mock_sleep:
                arm_scores = run_eval.run_live_with_checkpoint(
                    arms=["alone"],
                    scenarios=scenarios,
                    checkpoint_path=ckpt,
                    call_fn=fake_call,
                    backend="claude-cli",
                    model=None,
                    delay=1.5,
                )

            self.assertEqual(calls, [("alone", "s2"), ("alone", "s3")])
            mock_sleep.assert_called_once_with(1.5)
            self.assertEqual(arm_scores["alone"]["passed"], 3)
            self.assertEqual(arm_scores["alone"]["total"], 3)

    def test_detect_backend_order(self):
        with mock.patch("eval.run_eval.find_claude", return_value="/usr/local/bin/claude"):
            self.assertEqual(run_eval.detect_backend(), "claude-cli")
        with mock.patch("eval.run_eval.find_claude", return_value=None):
            with mock.patch.dict("os.environ", {"GEMINI_API_KEY": "k"}, clear=True):
                self.assertEqual(run_eval.detect_backend(), "gemini-api")
            with mock.patch.dict("os.environ", {}, clear=True):
                with mock.patch("eval.run_eval.shutil.which", return_value="/usr/local/bin/agy"):
                    self.assertEqual(run_eval.detect_backend(), "gemini-cli")

    def test_no_default_model(self):
        self.assertFalse(hasattr(run_eval, "DEFAULT_GEMINI_MODEL"))
        with mock.patch.dict("os.environ", {"GEMINI_API_KEY": "k"}):
            with self.assertRaises(ValueError):
                run_eval.call_gemini_api_sync("alone", {"tax_year": 2025, "prompt": "p"}, model=None)

    def test_model_flag_required(self):
        with mock.patch("sys.stderr", io.StringIO()):
            with self.assertRaises(SystemExit):
                run_eval.build_parser().parse_args(["--dry-run"])

    def test_every_row_records_the_model(self):
        scenarios = [{"id": f"s{i}", "category": "clean", "tax_year": 2025, "expected": {}, "prompt": "p"} for i in (1, 2)]

        def fake_call(arm, sc):
            if sc["id"] == "s2":
                raise RuntimeError("boom")
            return {}, "{}"

        with tempfile.TemporaryDirectory() as tmp:
            ckpt = Path(tmp) / "run.jsonl"
            with mock.patch("builtins.print"):
                run_eval.run_live_with_checkpoint(
                    arms=["alone"], scenarios=scenarios, checkpoint_path=ckpt, call_fn=fake_call,
                    backend="gemini-api", model="gemini-x-exact", delay=0.0,
                )
            rows = [json.loads(line) for line in ckpt.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["model"] for r in rows], ["gemini-x-exact", "gemini-x-exact"])

    def test_format_exception_unwraps_exception_group(self):
        inner = RuntimeError("Gemini API HTTP 400: bad schema")
        grp = ExceptionGroup("unhandled errors in a TaskGroup", [inner])
        nested = ExceptionGroup("outer", [grp])
        text = run_eval.format_exception(nested)
        self.assertIn("RuntimeError", text)
        self.assertIn("bad schema", text)
        self.assertNotIn("unhandled errors in a TaskGroup", text)

    def test_payload_or_error_returns_error_dict_instead_of_raising(self):
        err_result = mock.Mock(
            is_error=True,
            structured_content=None,
            content=[mock.Mock(text="UnexpectedToolError: bad household")],
        )
        out = run_eval._payload_or_error(err_result)
        self.assertIn("error", out)
        self.assertIn("bad household", out["error"])

    def test_live_progress_line_printed_and_flushed(self):
        scenarios = [
            {"id": "s1", "category": "clean", "tax_year": 2025, "expected": {"eitc": {"you": {"credit": 100}}}, "prompt": "p1"},
            {"id": "s2", "category": "clean", "tax_year": 2025, "expected": {"eitc": {"you": {"credit": 200}}}, "prompt": "p2"},
        ]

        def fake_call(arm, sc):
            if sc["id"] == "s1":
                return {"eitc": {"you": {"credit": 100}}}, "{}"
            raise RuntimeError("boom")

        with tempfile.TemporaryDirectory() as tmp:
            ckpt = Path(tmp) / "run.jsonl"
            with mock.patch("builtins.print") as mock_print:
                run_eval.run_live_with_checkpoint(
                    arms=["alone"],
                    scenarios=scenarios,
                    checkpoint_path=ckpt,
                    call_fn=fake_call,
                    backend="gemini-api",
                    model="gemini-3.5-flash-lite",
                    delay=0.0,
                )
            self.assertEqual(mock_print.call_count, 2)
            lines = [c.args[0] for c in mock_print.call_args_list]
            self.assertTrue(all(c.kwargs.get("flush") is True for c in mock_print.call_args_list))
            self.assertIn("PASS", lines[0])
            self.assertIn("s1", lines[0])
            self.assertIn("ERROR", lines[1])
            self.assertIn("boom", lines[1])

    def test_pe_mcp_server_returns_error_dict_on_bad_situation(self):
        import eval.pe_mcp_server as pe_srv

        fake_pe = mock.MagicMock()
        fake_pe.Simulation.side_effect = ValueError("Unknown variable 'foo'")
        with mock.patch.dict("sys.modules", {"policyengine_us": fake_pe}):
            with mock.patch("eval.pe_mcp_server.importlib.metadata.version", return_value="2.239.12"):
                out = pe_srv.calculate({"people": {}}, 2025)
        self.assertIn("error", out)
        self.assertIn("Unknown variable 'foo'", out["error"])
        self.assertIn("ValueError", out["error"])


class ModelVersionTest(unittest.TestCase):
    ANSWER = json.dumps({"people": {}, "eitc": {}})

    def _gemini_rows(self, versions):
        """Rows of one run whose HTTP replies carry the given modelVersion values, one reply per scenario."""
        replies = []
        for v in versions:
            body = {"candidates": [{"content": {"parts": [{"text": self.ANSWER}]}}], "modelVersion": v,
                    "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 7, "thoughtsTokenCount": 5,
                                      "totalTokenCount": 112}}
            reply = mock.MagicMock()
            reply.__enter__.return_value.read.return_value = json.dumps(body).encode()
            replies.append(reply)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict("os.environ", {"GEMINI_API_KEY": "fake-test-key-123"}), \
                mock.patch("eval.run_eval.urllib.request.urlopen", side_effect=replies), mock.patch("builtins.print"):
            ckpt = Path(tmp) / "run.jsonl"
            run_eval.run_live_with_checkpoint(
                arms=["alone"], scenarios=[{**SC, "id": f"s{i}"} for i in range(len(versions))], checkpoint_path=ckpt,
                call_fn=lambda a, sc: run_eval.call_gemini_api_sync(a, sc, model="m-1"), backend="gemini-api", model="m-1")
            return [json.loads(line) for line in ckpt.read_text().splitlines()]

    def test_gemini_row_records_requested_and_answering_model_and_tokens(self):
        rows = self._gemini_rows(["m-1", "m-2"])
        self.assertEqual([(r["model"], r["model_answered"]) for r in rows], [("m-1", ["m-1"]), ("m-1", ["m-2"])])
        self.assertEqual(rows[0]["usage"], {"requests": 1, "input_tokens": 100, "cached_input_tokens": 0,
                                            "output_tokens": 12})

    def test_tokens_and_models_add_up_over_the_calls_of_one_row(self):
        run_eval.reset_call_log()
        run_eval.log_answer("m-1", 100, 40, 5)
        run_eval.log_answer("m-2", 200, 0, 6)
        run_eval.log_answer("m-1", 1, 0, 0)
        self.assertEqual(run_eval.CALL_LOG["model_answered"], ["m-1", "m-2"])
        self.assertEqual(run_eval.CALL_LOG["usage"], {"requests": 3, "input_tokens": 301, "cached_input_tokens": 40,
                                                      "output_tokens": 11})

    def test_claude_stream_records_the_answering_model(self):
        run_eval.reset_call_log()
        usage = {"input_tokens": 3, "cache_read_input_tokens": 20, "cache_creation_input_tokens": 10, "output_tokens": 9}
        events = [
            {"type": "system", "subtype": "init", "model": "claude-x-1", "mcp_servers": []},
            {"type": "assistant", "message": {"id": "a", "model": "claude-x-2", "content": []}},
            {"type": "assistant", "message": {"id": "b", "model": "<synthetic>", "content": []}},
            {"type": "result", "result": "{}", "num_turns": 2, "usage": usage},
        ]
        run_eval._claude_stream("\n".join(map(json.dumps, events)), [])
        self.assertEqual(run_eval.CALL_LOG["model_answered"], ["claude-x-2"])
        self.assertEqual(run_eval.CALL_LOG["usage"], {"requests": 2, "input_tokens": 33, "cached_input_tokens": 20,
                                                      "output_tokens": 9})

    def test_report_warns_on_a_different_or_mixed_model(self):
        def report(*pairs):
            return run_eval.model_report([{"model": m, "model_answered": a, "error": None} for m, a in pairs])

        self.assertEqual(report(("m-1", ["m-1"]), ("m-1", ["m-1"])), {"model answered": "m-1 (2 rows)"})
        differs = report(("m-1", ["m-2"]))
        self.assertIn("requested m-1", differs["WARNING"])
        self.assertIn("m-2", differs["WARNING"])
        self.assertNotIn("mixes", differs["WARNING"])
        mixed = report(("m-1", ["m-1"]), ("m-1", ["m-2"]))
        self.assertIn("mixes", mixed["WARNING"])
        self.assertIn("mixes", report(("m-1", ["m-1", "m-2"]))["WARNING"])
        self.assertIn("mixes", report(("m-1", ["m-1"]), ("m-2", ["m-2"]))["WARNING"])

    def test_answers_without_a_recorded_model_are_counted_and_not_run_rows_ignored(self):
        rows = [{"model": "m-1", "error": None}, {"model": "m-1", "error": "x", "model_answered": []}]
        self.assertEqual(run_eval.model_report(rows), {"model answered": "not recorded (1 rows)"})


class SystemPromptTest(unittest.TestCase):
    NEUTRAL = "If you cannot answer reliably from what you have, say so and name what is missing or unsupported."

    def test_every_arm_gets_the_neutral_line_and_no_scope_list(self):
        for arm in run_eval.ARMS:
            prompt = run_eval.build_system_prompt(arm).lower()
            with self.subTest(arm=arm):
                self.assertIn(self.NEUTRAL.lower(), prompt)
                for topic in ("capital gains", "rental", "pension", "alimony", "gambling", "ira", "snap", "ctc",
                              "3+ claimants", "release 1", "2025 and 2026", "tie-breaker"):
                    self.assertNotIn(topic, prompt)

    def test_every_arm_is_told_what_winner_for_eitc_means(self):
        """User decision 2026-12-23: a right answer failed because the field could also be read as who may claim the child."""
        line = ('- "winner_for_eitc" is the filer who gets the child for the EITC with the claims made as the question says; '
                "null if nobody does.\n")
        for arm in run_eval.ARMS:
            with self.subTest(arm=arm):
                self.assertEqual(run_eval.build_system_prompt(arm).count(line), 1)

    def test_every_arm_gets_the_same_neutral_conditions_field(self):
        """User decision 2026-12-22: the answer format has a place for conditions and names no fact that could be one.
        2026-12-23: every arm is told to use it, no longer "optional", because leaving a condition out fails."""
        for arm in run_eval.ARMS:
            prompt = run_eval.build_system_prompt(arm)
            with self.subTest(arm=arm):
                self.assertTrue(prompt.startswith(run_eval._SYSTEM_BASE))
                for part in ('"credit_ranges": [', '"lowest": {"<filer_id>": 0}', '"highest": {"<filer_id>": 0}', '"credit_ranges" is optional',
                             '"conditions": [', '"if_true": {"<filer_id>": 0}', '"if_not": {"<filer_id>": 0}',
                             'depends on a fact the question does not state, list it in "conditions"'):
                    self.assertIn(part, prompt)
                for hint in ("ssn", "social security", "united states", "home", "abroad", "foreign", "assum"):
                    self.assertNotIn(hint, prompt.lower())

    def test_every_arm_is_told_the_main_amount_may_be_blank_and_the_example_suggests_no_amount(self):
        """User decision 2026-12-22."""
        for arm in run_eval.ARMS:
            prompt = run_eval.build_system_prompt(arm)
            with self.subTest(arm=arm):
                self.assertIn('"credit": <whole dollars or null>', prompt)
                self.assertNotIn('"credit": 0', prompt)
                self.assertIn('"credit" may be null when the answer depends on a missing fact', prompt)

    def test_no_suggested_person_ids_and_people_are_described(self):
        for arm in run_eval.ARMS:
            prompt = run_eval.build_system_prompt(arm)
            with self.subTest(arm=arm):
                for hint in ('"kid"', '"k1"', '"k2"', '"sam"', '"gp"', '"aunt"', '"uncle"', '"a"', '"b"', '"you"'):
                    self.assertNotIn(hint, prompt)
                self.assertIn('"people"', prompt)
                self.assertIn('"relationships"', prompt)

class MainTest(unittest.TestCase):
    def _main(self, *argv, call=None):
        printed = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch("sys.argv", ["run_eval", "--limit", "1", "--out-dir", tmp, *argv]), \
                mock.patch("sys.stderr", io.StringIO()), \
                mock.patch("eval.run_eval.call_gemini_api_sync", side_effect=call), \
                mock.patch("eval.run_eval.call_claude_cli", side_effect=call), \
                mock.patch("builtins.print", side_effect=lambda *a, **k: printed.append(" ".join(map(str, a)))):
            run_eval.main()
            (report,) = Path(tmp).glob("*.md")
            return report.read_text(encoding="utf-8"), "\n".join(printed)

    def test_report_and_console_show_not_run_count_per_arm(self):
        def call(arm, sc, **kw):
            if arm == "catala_mcp":
                raise run_eval.NotRunError("timed out")
            return {}, "{}"

        report, console = self._main("--backend", "gemini-api", "--model", "m", call=call)
        self.assertIn("alone 0, catala_mcp 1, policyengine_mcp 0", report)
        self.assertIn("- **limit:** 1\n", report)
        self.assertRegex(console, r"catala_mcp: .*not run 1")

    def test_report_of_one_run_shows_the_gate_for_information_only(self):
        report, _ = self._main("--backend", "gemini-api", "--model", "m", call=lambda arm, sc, **kw: ({}, "{}"))
        self.assertIn("## Gate rule (dev, for information only)", report)
        self.assertNotIn("PASSED", report)

    def test_report_counts_second_tries_per_arm(self):
        tried = []

        def call(arm, sc, **kw):
            tried.append(arm)
            if arm == "alone" and tried.count(arm) == 1:
                raise run_eval.ResponseFormatError("no JSON")
            return {}, "{}"

        report, _ = self._main("--backend", "gemini-api", "--model", "m", call=call)
        self.assertIn("**second try after malformed JSON:** alone 1, catala_mcp 0, policyengine_mcp 0", report)

    def test_claude_model_alias_is_refused(self):
        ok = lambda arm, sc, **kw: ({}, "{}")
        with self.assertRaises(SystemExit):
            self._main("--backend", "claude-cli", "--model", "sonnet", call=ok)
        self._main("--backend", "claude-cli", "--model", "claude-sonnet-5-6", call=ok)


class PartialRunTest(unittest.TestCase):
    """User decision 2026-12-22: chosen arms or scenario ids make a partial run, never a comparison."""

    LABEL = "partial, not for comparison"
    IDS = ("clean_2025_02_hoh_1c_wages", "clean_2025_01_single_0c_wages")

    def _run(self, *argv, usage=None):
        calls, printed = [], []

        def call(arm, sc, **kw):
            calls.append((arm, sc["id"]))
            run_eval.log_answer("m", *(usage or (0, 0, 0)))
            return {}, "{}"

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch("sys.argv", ["run_eval", "--backend", "gemini-api", "--model", "m", "--out-dir", tmp, *argv]), \
                mock.patch("sys.stderr", io.StringIO()) as err, \
                mock.patch("eval.run_eval.call_gemini_api_sync", side_effect=call), \
                mock.patch("builtins.print", side_effect=lambda *a, **k: printed.append(" ".join(map(str, a)))):
            try:
                run_eval.main()
            except SystemExit:
                return calls, None, err.getvalue()
            (report,) = Path(tmp).glob("*.md")
            (summary,) = Path(tmp).glob("*.json")
            return calls, report.read_text(encoding="utf-8"), json.loads(summary.read_text(encoding="utf-8"))

    def test_only_the_chosen_ids_run_on_every_arm(self):
        calls, report, summary = self._run("--scenario-ids", *self.IDS)
        self.assertEqual(set(calls), {(a, i) for a in run_eval.ARMS for i in self.IDS})
        self.assertEqual(len(calls), 6)
        self.assertIn(f"**{self.LABEL}**", report.splitlines()[2])
        self.assertNotIn("Gate rule", report)
        self.assertEqual(summary["metadata"]["partial"], self.LABEL)

    def test_a_chosen_arm_is_partial_too_and_all_arms_are_not(self):
        calls, report, _ = self._run("--arms", "catala_mcp", "--limit", "1")
        self.assertEqual([a for a, _ in calls], ["catala_mcp"])
        self.assertIn(self.LABEL, report)
        for argv in (("--limit", "1"), ("--limit", "1", "--arms", *run_eval.ARMS)):
            _, report, summary = self._run(*argv)
            self.assertNotIn(self.LABEL, report)
            self.assertNotIn("partial", summary["metadata"])

    def test_wrong_ids_and_heldout_are_refused_before_any_call(self):
        for argv, said in ((("--scenario-ids", self.IDS[0], "no_such_id"), "no_such_id"), (("--scenario-ids", self.IDS[0], "--limit", "1"), "--limit"),
                           (("--scenario-ids", self.IDS[0], "--split", "heldout", "--confirm-heldout"), "heldout"), (("--max-cost", "1"), "--prices")):
            with self.subTest(argv=argv):
                calls, report, err = self._run(*argv)
                self.assertEqual((calls, report), ([], None))
                self.assertIn(said, err)

    def test_stops_before_a_call_that_could_pass_the_cost_limit(self):
        # 100,000 input and 20,000 output tokens at 0.75 and 3.75 dollars per million: 0.15 dollars a call.
        argv = ("--arms", "alone", "--limit", "10", "--prices", "0.75", "3.75", "--max-cost")
        calls, report, _ = self._run(*argv, "0.40", usage=(100_000, 0, 20_000))
        self.assertEqual(len(calls), 2)
        self.assertIn("## Not run", report)
        self.assertEqual(len(self._run(*argv, "9", usage=(100_000, 0, 20_000))[0]), 10)


class SplitTest(unittest.TestCase):
    def test_dev_split_holds_all_116_current_scenarios(self):
        self.assertEqual(len(run_eval._select_scenarios(None, "dev")), 130)
        self.assertFalse((run_eval.ROOT / "eval" / "scenarios.json").exists())

    def test_unscorable_scenarios_can_be_skipped_before_the_limit(self):
        scorable = run_eval._select_scenarios(None, "dev", skip_unscorable=True)
        self.assertEqual(len(scorable), 112)
        self.assertFalse([s["id"] for s in scorable if "unscorable" in s["expected"]])
        self.assertEqual(len(run_eval._select_scenarios(100, "dev", skip_unscorable=True)), 100)
        self.assertEqual(len(run_eval._select_scenarios(10, "dev", skip_unscorable=True)), 10)

    def test_skip_unscorable_option_reaches_the_selection(self):
        with mock.patch("sys.argv", ["run_eval", "--skip-unscorable", "--dry-run", "--model", "m"]), \
                mock.patch("eval.run_eval._select_scenarios", side_effect=SystemExit) as sel:
            with self.assertRaises(SystemExit):
                run_eval.main()
        sel.assert_called_once_with(None, "dev", True)

    def test_split_defaults_to_dev(self):
        args = run_eval.build_parser().parse_args(["--dry-run", "--model", "m"])
        self.assertEqual(args.split, "dev")

    def test_heldout_requires_confirm_heldout(self):
        for split in ("heldout", "heldout_2"):
            with self.subTest(split=split), mock.patch("sys.argv", ["run_eval", "--split", split, "--dry-run", "--model", "m"]):
                with mock.patch("eval.run_eval._select_scenarios") as sel, mock.patch("sys.stderr", io.StringIO()) as err:
                    with self.assertRaises(SystemExit):
                        run_eval.main()
                    sel.assert_not_called()
                    self.assertIn("--confirm-heldout", err.getvalue())

    def test_empty_split_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "heldout").mkdir()
            with mock.patch("eval.run_eval.SCENARIOS_DIR", Path(tmp)):
                with self.assertRaises(SystemExit):
                    run_eval._select_scenarios(None, "heldout")

class FailureReasonTest(unittest.TestCase):
    def test_unparseable_output_is_a_format_error(self):
        with self.assertRaises(run_eval.ResponseFormatError):
            run_eval.parse_json_response("I think the credit is about $500.")

    def test_invalid_fenced_json_from_gemini_is_recorded_as_format_not_crash(self):
        bad_body = {"candidates": [{"content": {"role": "model", "parts": [
            {"text": '```json\n{"a": 1\n"b": 2}\n```'}
        ]}}]}
        with tempfile.TemporaryDirectory() as tmp:
            ckpt = Path(tmp) / "run.jsonl"
            with mock.patch.dict("os.environ", {"GEMINI_API_KEY": "fake-test-key-123"}), \
                    mock.patch("eval.run_eval.urllib.request.urlopen", return_value=_ok(bad_body)), \
                    mock.patch("builtins.print"):
                scores = run_eval.run_live_with_checkpoint(
                    arms=["alone"], scenarios=[SC], checkpoint_path=ckpt,
                    call_fn=lambda a, sc: run_eval.call_gemini_api_sync(a, sc, model="m"),
                    backend="gemini-api", model="m", delay=0.0,
                )
            row = json.loads(ckpt.read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual(row["error_kind"], "format")
        self.assertEqual(scores["alone"]["reasons"], {"format": 1})

    def test_rows_and_summary_separate_crash_format_and_wrong_answers(self):
        scenarios = [
            {"id": f"s{i}", "category": "clean", "tax_year": 2025, "expected": {"eitc": {"you": {"credit": 100}}}, "prompt": "p"}
            for i in range(1, 5)
        ] + [{"id": "u1", "category": "refusal", "tax_year": 2025, "expected": {"unscorable": "no amount"}, "prompt": "p"}]

        def fake_call(arm, sc):
            if sc["id"] == "s1":
                return {"eitc": {"you": {"credit": 99}}}, "{}"
            if sc["id"] == "s2":
                raise run_eval.ResponseFormatError("no JSON")
            if sc["id"] == "s3":
                raise ExceptionGroup("tg", [RuntimeError("HTTP 500")])
            if sc["id"] == "s4":
                raise ExceptionGroup("tg", [run_eval.ResponseFormatError("no JSON")])
            return {}, "{}"

        with tempfile.TemporaryDirectory() as tmp:
            ckpt = Path(tmp) / "run.jsonl"
            with mock.patch("builtins.print") as out:
                scores = run_eval.run_live_with_checkpoint(
                    arms=["alone"], scenarios=scenarios, checkpoint_path=ckpt, call_fn=fake_call,
                    backend="gemini-api", model="m", delay=0.0,
                )
            rows = {r["scenario_id"]: r for r in map(json.loads, ckpt.read_text(encoding="utf-8").splitlines())}
        self.assertEqual(rows["s2"]["error_kind"], "format")
        self.assertEqual(rows["s3"]["error_kind"], "crash")
        self.assertEqual(rows["s4"]["error_kind"], "format")
        reasons = {r["id"]: r["reasons"] for r in scores["alone"]["results"]}
        self.assertEqual(reasons, {"s1": ["wrong amount"], "s2": ["format"], "s3": ["crash"], "s4": ["format"], "u1": []})
        self.assertEqual(scores["alone"]["reasons"], {"wrong amount": 1, "format": 2, "crash": 1})
        self.assertEqual(scores["alone"]["wrong_amounts"], 1)
        self.assertTrue(any("UNSCORABLE" in c.args[0] for c in out.call_args_list))
        md = run_eval.format_markdown_report({"mode": "t"}, scores)
        self.assertIn("Failure reasons", md)
        self.assertIn("crash", md)


class MalformedJsonRetryTest(unittest.TestCase):
    """Malformed final JSON gets one second try in the same run, in every arm; failing twice is a format failure."""

    BAD = run_eval.ResponseFormatError("no JSON, seen in /home/someone/x")
    GOOD = ({"eitc": {"you": {"credit": 100}}}, "{}")

    def _run(self, outcomes, arms=("alone",), ckpt=None, delay=0.0):
        """outcomes: per arm, what each call does in turn. Returns (scores, rows, calls, sleep mock, printed text)."""
        calls = []

        def fake_call(arm, sc):
            calls.append(arm)
            run_eval.CALL_LOG["tool_calls"].append({"tool": "calculate", "arguments": {"n": len(calls)}, "result": {}})
            run_eval.log_answer("m", 10, 0, 5)
            out = outcomes[arm].pop(0)
            if isinstance(out, BaseException):
                raise out
            return out

        with tempfile.TemporaryDirectory() as tmp:
            path = ckpt or Path(tmp) / "run.jsonl"
            with mock.patch("builtins.print") as printed, mock.patch("eval.run_eval.time.sleep") as sleep:
                scores = run_eval.run_live_with_checkpoint(
                    arms=list(arms), scenarios=[{**SC, "expected": {"eitc": {"you": {"credit": 100}}}}], checkpoint_path=path,
                    call_fn=fake_call, backend="gemini-api", model="m", delay=delay)
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        return scores, rows, calls, sleep, " ".join(str(c.args[0]) for c in printed.call_args_list)

    def test_second_try_is_scored_and_recorded_in_every_arm(self):
        for bad in (self.BAD, ExceptionGroup("tg", [self.BAD])):
            arms = run_eval.ARMS
            scores, rows, calls, sleep, printed = self._run({a: [bad, self.GOOD] for a in arms}, arms, delay=2.0)
            self.assertEqual(calls, [a for a in arms for _ in range(2)])
            for arm, row in zip(arms, rows):
                with self.subTest(arm=arm):
                    self.assertEqual(scores[arm]["passed"], 1)
                    self.assertIsNone(row["error"])
                    self.assertIn("no JSON", row["format_retry"]["error"])
                    self.assertNotIn("someone", json.dumps(row["format_retry"]))
                    self.assertEqual((len(row["format_retry"]["tool_calls"]), len(row["tool_calls"])), (1, 1))
                    self.assertNotEqual(row["format_retry"]["tool_calls"], row["tool_calls"])
                    self.assertEqual((row["usage"]["requests"], row["usage"]["input_tokens"]), (2, 20))
            self.assertEqual(sleep.call_args_list, [mock.call(2.0)] * 5)  # before each second try and between rows
            self.assertIn("second try", printed)

    def test_failing_twice_is_a_format_failure_and_is_not_tried_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            ckpt = Path(tmp) / "run.jsonl"
            scores, rows, calls, _, _ = self._run({"alone": [self.BAD, self.BAD, self.GOOD]}, ckpt=ckpt)
            self.assertEqual((len(calls), rows[0]["error_kind"], scores["alone"]["reasons"]), (2, "format", {"format": 1}))
            scores, rows, calls, _, _ = self._run({"alone": [self.GOOD]}, ckpt=ckpt)  # --resume
            self.assertEqual((len(calls), len(rows), scores["alone"]["reasons"]), (0, 1, {"format": 1}))

    def test_format_row_from_before_the_rule_is_retried_on_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            ckpt = Path(tmp) / "run.jsonl"
            ckpt.write_text(json.dumps({"arm": "alone", "scenario_id": SC["id"], "response": None, "error": "x", "error_kind": "format"}) + "\n")
            scores, _, calls, _, _ = self._run({"alone": [self.GOOD]}, ckpt=ckpt)
        self.assertEqual((len(calls), scores["alone"]["passed"]), (1, 1))

    def test_only_malformed_json_gets_a_second_try(self):
        for error, kind in ((RuntimeError("HTTP 500"), "crash"), (run_eval.RateLimitError("429"), "not run"), (run_eval.StopRunError("quota"), "not run")):
            _, rows, calls, _, _ = self._run({"alone": [error, self.GOOD]})
            with self.subTest(kind=kind):
                self.assertEqual((len(calls), rows[0]["error_kind"], rows[0]["format_retry"]), (1, kind, None))
        _, rows, calls, _, _ = self._run({"alone": [({"eitc": {"you": {"credit": 5}}}, "{}"), self.GOOD]})
        self.assertEqual((len(calls), rows[0]["format_retry"]), (1, None))

    def test_quota_on_the_second_try_is_not_run_and_resumable(self):
        with tempfile.TemporaryDirectory() as tmp:
            ckpt = Path(tmp) / "run.jsonl"
            scores, rows, _, _, printed = self._run({"alone": [self.BAD, run_eval.StopRunError("quota")]}, ckpt=ckpt)
            self.assertEqual((rows[0]["error_kind"], len(scores["alone"]["not_run"])), ("not run", 1))
            self.assertIn("--resume", printed)
            scores, _, calls, _, _ = self._run({"alone": [self.GOOD]}, ckpt=ckpt)
            self.assertEqual((len(calls), scores["alone"]["passed"]), (1, 1))


class RedactionTest(unittest.TestCase):
    SID = "01234567-89ab-4cde-8f01-23456789abcd"
    TEXT = 'claude-cli exited 1: {"session_id":"%s","uuid":"%s"} at /home/someone/.local/bin/claude and /Users/other/x' % (SID, SID)

    def test_redact_strips_session_ids_and_home_paths(self):
        out = run_eval.redact(self.TEXT)
        self.assertNotIn(self.SID, out)
        self.assertNotIn("/home/someone", out)
        self.assertNotIn("/Users/other", out)
        self.assertIn("~/.local/bin/claude", out)
        self.assertIn('"session_id":"<redacted>"', out)

    def test_rows_are_redacted_before_writing(self):
        scenarios = [{"id": f"s{i}", "category": "clean", "tax_year": 2025, "expected": {}, "prompt": "p"} for i in (1, 2)]

        def fake_call(arm, sc):
            if sc["id"] == "s1":
                raise RuntimeError(self.TEXT)
            return {}, self.TEXT

        with tempfile.TemporaryDirectory() as tmp:
            ckpt = Path(tmp) / "run.jsonl"
            with mock.patch("builtins.print"):
                run_eval.run_live_with_checkpoint(
                    arms=["alone"], scenarios=scenarios, checkpoint_path=ckpt, call_fn=fake_call,
                    backend="claude-cli", model="m", delay=0.0,
                )
            text = ckpt.read_text(encoding="utf-8")
        self.assertNotIn(self.SID, text)
        self.assertNotIn("/home/someone", text)

def _http_error(code, body):
    return urllib.error.HTTPError("https://example.invalid", code, "error", {}, io.BytesIO(body))


def _http_429(headers=None, body=b"{}"):
    import urllib.error
    return urllib.error.HTTPError("https://example.invalid", 429, "Too Many Requests", headers or {}, io.BytesIO(body))


def _http_503(headers=None, body=b"{}"):
    import urllib.error
    return urllib.error.HTTPError("https://example.invalid", 503, "Service Unavailable", headers or {}, io.BytesIO(body))


def _http_500(headers=None, body=b"{}"):
    import urllib.error
    return urllib.error.HTTPError("https://example.invalid", 500, "Internal Server Error", headers or {}, io.BytesIO(body))


def _ok(body):
    resp = mock.MagicMock()
    resp.read.return_value = json.dumps(body).encode("utf-8")
    resp.__enter__ = lambda s: s
    resp.__exit__ = lambda s, *a: False
    return resp


FINAL = {"candidates": [{"content": {"role": "model", "parts": [{"text": "{}"}]}}]}
SC = {"id": "s1", "category": "clean", "tax_year": 2025, "expected": {"eitc": {"you": {"credit": 1}}}, "prompt": "p"}


class RetryAndToolCallTest(unittest.TestCase):
    def _run(self, urlopen_effects, arm="alone"):
        with tempfile.TemporaryDirectory() as tmp:
            ckpt = Path(tmp) / "run.jsonl"
            with mock.patch.dict("os.environ", {"GEMINI_API_KEY": "fake-test-key-123"}), \
                    mock.patch("eval.run_eval.urllib.request.urlopen", side_effect=urlopen_effects), \
                    mock.patch("eval.run_eval.time.sleep") as sleep, mock.patch("builtins.print"):
                scores = run_eval.run_live_with_checkpoint(
                    arms=[arm], scenarios=[SC], checkpoint_path=ckpt,
                    call_fn=lambda a, sc: run_eval.call_gemini_api_sync(a, sc, model="m"),
                    backend="gemini-api", model="m", delay=0.0,
                )
            row = json.loads(ckpt.read_text(encoding="utf-8").splitlines()[0])
        return row, scores[arm], [c.args[0] for c in sleep.call_args_list]

    def test_429_waits_honor_retry_after_then_body_then_backoff(self):
        body_delay = json.dumps({"error": {"details": [{"retryDelay": "3s"}]}}).encode("utf-8")
        row, _, waits = self._run([_http_429({"Retry-After": "7"}), _http_429(body=body_delay), _http_429(), _ok(FINAL)])
        self.assertEqual(waits, [7.0, 3.0, 20.0])
        self.assertEqual(row["retries"], 3)
        self.assertIsNone(row["error"])

    def test_five_429s_is_not_run_and_left_out_of_scores(self):
        row, score, waits = self._run([_http_429() for _ in range(5)])
        self.assertEqual(len(waits), 4)
        self.assertEqual(row["error_kind"], "not run")
        self.assertEqual(row["retries"], 4)
        self.assertEqual(score["total"], 0)
        self.assertEqual(score["not_run"], ["s1"])
        self.assertEqual(score["reasons"], {})
        self.assertIn("Not run", run_eval.format_markdown_report({}, {"alone": score}))

    def test_503_retries_with_retry_after_body_and_backoff(self):
        body_delay = json.dumps({"error": {"details": [{"retryDelay": "2s"}]}}).encode("utf-8")
        row, _, waits = self._run([_http_503({"Retry-After": "4"}), _http_503(body=body_delay), _http_503(), _ok(FINAL)])
        self.assertEqual(waits, [4.0, 2.0, 20.0])
        self.assertEqual(row["retries"], 3)
        self.assertIsNone(row["error"])

    def test_five_503s_is_not_run_and_left_out_of_scores(self):
        row, score, waits = self._run([_http_503() for _ in range(5)])
        self.assertEqual(len(waits), 4)
        self.assertEqual(row["error_kind"], "not run")
        self.assertEqual(row["retries"], 4)
        self.assertEqual(score["total"], 0)
        self.assertEqual(score["not_run"], ["s1"])
        self.assertEqual(score["reasons"], {})
        self.assertIn("Not run", run_eval.format_markdown_report({}, {"alone": score}))

    def test_500_is_not_retried_and_stays_crash(self):
        row, score, waits = self._run([_http_500()])
        self.assertEqual(waits, [])
        self.assertEqual(row["retries"], 0)
        self.assertEqual(row["error_kind"], "crash")
        self.assertEqual(score["total"], 1)
        self.assertEqual(score["not_run"], [])
        self.assertEqual(score["reasons"], {"crash": 1})

    def test_timeouts_retry_like_429_then_record_not_run(self):
        for label, exc in (("read", TimeoutError("The read operation timed out")),
                           ("connect", urllib.error.URLError(TimeoutError("timed out")))):
            with self.subTest(label=label):
                row, _, waits = self._run([exc, _ok(FINAL)])
                self.assertEqual((waits, row["retries"], row["error"]), ([5.0], 1, None))
                row, score, waits = self._run([exc] * 5)
                self.assertEqual(waits, [5.0, 10.0, 20.0, 40.0])
                self.assertEqual((row["error_kind"], row["retries"]), ("not run", 4))
                self.assertEqual((score["total"], score["not_run"]), (0, ["s1"]))

    def test_other_connection_errors_stay_crashes(self):
        row, _, waits = self._run([urllib.error.URLError(ConnectionRefusedError("refused"))])
        self.assertEqual((waits, row["error_kind"]), ([], "crash"))

    def test_bad_key_or_daily_quota_stops_the_run_at_once(self):
        daily = b'{"error": {"details": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}, {"retryDelay": "3s"}]}}'
        cases = {
            "invalid key": _http_error(400, b'{"error": {"details": [{"reason": "API_KEY_INVALID"}]}}'),
            "unauthenticated": _http_error(401, b"{}"),
            "forbidden": _http_error(403, b"{}"),
            "daily quota": _http_error(429, daily),
            "prepaid credit used up": _http_error(402, b'{"error": {"code": 402, "status": "RESOURCE_EXHAUSTED"}}'),
        }
        for label, exc in cases.items():
            with self.subTest(label=label), tempfile.TemporaryDirectory() as tmp:
                ckpt = Path(tmp) / "run.jsonl"
                with mock.patch.dict("os.environ", {"GEMINI_API_KEY": "fake-test-key-123"}), \
                        mock.patch("eval.run_eval.urllib.request.urlopen", side_effect=exc) as http, \
                        mock.patch("eval.run_eval.time.sleep") as sleep, mock.patch("builtins.print"):
                    scores = run_eval.run_live_with_checkpoint(
                        arms=["alone"], scenarios=[SC, {**SC, "id": "s2"}], checkpoint_path=ckpt,
                        call_fn=lambda a, sc: run_eval.call_gemini_api_sync(a, sc, model="m"),
                        backend="gemini-api", model="m",
                    )
                self.assertEqual((http.call_count, sleep.call_count), (1, 0))
                self.assertEqual(scores["alone"]["not_run"], ["s1", "s2"])

    def test_stop_error_wrapped_by_the_mcp_client_stops_the_run(self):
        calls = []

        def call(arm, sc):
            calls.append(sc["id"])
            raise ExceptionGroup("client", [ExceptionGroup("task", [run_eval.StopRunError("daily quota")])])

        with tempfile.TemporaryDirectory() as tmp, mock.patch("builtins.print"):
            scores = run_eval.run_live_with_checkpoint(
                arms=["catala_mcp"], scenarios=[SC, {**SC, "id": "s2"}], checkpoint_path=Path(tmp) / "run.jsonl",
                call_fn=call, backend="gemini-api", model="m",
            )
        self.assertEqual(calls, ["s1"])
        self.assertEqual(scores["catala_mcp"]["not_run"], ["s1", "s2"])

    def test_http_402_stops_every_arm_and_records_the_rest_as_not_run(self):
        """User decision 2026-12-23. The tool arms raise it inside the MCP client, so wrapped in exception groups."""
        for first in run_eval.ARMS:
            arms = [first, *(a for a in run_eval.ARMS if a != first)]
            calls = []

            def call(arm, sc):
                calls.append((arm, sc["id"]))
                try:
                    run_eval._gemini_post("fake-test-key-123", "m", {}, 5)
                except run_eval.StopRunError as exc:
                    raise exc if arm == "alone" else ExceptionGroup("client", [ExceptionGroup("task", [exc])])

            with self.subTest(first=first), tempfile.TemporaryDirectory() as tmp, mock.patch("builtins.print"), \
                    mock.patch("eval.run_eval.urllib.request.urlopen", side_effect=_http_error(402, b"{}")) as http, \
                    mock.patch("eval.run_eval.time.sleep"):
                scores = run_eval.run_live_with_checkpoint(
                    arms=arms, scenarios=[SC, {**SC, "id": "s2"}], checkpoint_path=Path(tmp) / "run.jsonl",
                    call_fn=call, backend="gemini-api", model="m")
                self.assertEqual((calls, http.call_count), ([(first, "s1")], 1))
                for arm in arms:
                    self.assertEqual((scores[arm]["not_run"], scores[arm]["total"], scores[arm]["reasons"]), (["s1", "s2"], 0, {}))

    def test_error_text_never_holds_the_key(self):
        with mock.patch.dict("os.environ", {"GEMINI_API_KEY": "fake-test-key-123"}):
            self.assertNotIn("fake-test-key-123", run_eval.redact("Consumer 'api_key:fake-test-key-123' suspended"))

    def test_tool_calls_recorded_and_redacted(self):
        from types import SimpleNamespace

        class FakeClient:
            def __init__(self, params):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def list_tools(self):
                return SimpleNamespace(tools=[SimpleNamespace(name="calculate", description="d", input_schema={"type": "object", "properties": {}})])

            async def call_tool(self, name, args):
                return SimpleNamespace(is_error=False, structured_content={"credit": 576, "where": "/home/someone/x"}, content=[])

        fake_mcp = SimpleNamespace(client=SimpleNamespace(Client=FakeClient, stdio=SimpleNamespace(StdioServerParameters=lambda **k: None)))
        call = {"candidates": [{"content": {"role": "model", "parts": [{"functionCall": {"name": "calculate", "args": {"period": 2025}}}]}}]}
        with mock.patch.dict("sys.modules", {"mcp": fake_mcp, "mcp.client": fake_mcp.client, "mcp.client.stdio": fake_mcp.client.stdio}):
            row, _, _ = self._run([_ok(call), _ok(FINAL)], arm="catala_mcp")
        self.assertEqual(row["tool_calls"], [{"tool": "calculate", "arguments": {"period": 2025}, "result": {"credit": 576, "where": "~/x"}}])
        self.assertEqual(row["retries"], 0)


class ToolTurnLimitTest(unittest.TestCase):
    """User decision 2026-12-22: 16 turns, the same for every arm and backend."""

    SCENARIO = {"id": "s", "tax_year": 2025, "prompt": "q"}

    def _gemini(self, arm, tool_turns):
        """One question on the Gemini API when the model calls the tool `tool_turns` times and then answers; returns the requests made."""
        from types import SimpleNamespace

        class FakeClient:
            def __init__(self, params):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def list_tools(self):
                return SimpleNamespace(tools=[])

            async def call_tool(self, name, args):
                return SimpleNamespace(is_error=False, structured_content={"credit": 1}, content=[])

        def turn(part):
            return {"candidates": [{"content": {"role": "model", "parts": [part]}}]}

        replies = [turn({"functionCall": {"name": "calculate", "args": {}}})] * tool_turns + [turn({"text": '{"determined": true}'})]
        fake = SimpleNamespace(client=SimpleNamespace(Client=FakeClient, stdio=SimpleNamespace(StdioServerParameters=lambda **k: None)))
        run_eval.reset_call_log()
        with mock.patch.dict("sys.modules", {"mcp": fake, "mcp.client": fake.client, "mcp.client.stdio": fake.client.stdio}), \
                mock.patch.object(run_eval, "_gemini_post", side_effect=replies) as post:
            if arm == "alone":
                answer, _ = run_eval.gemini_tool_loop("k", "m", "s", "u", [{"name": "calculate"}], lambda name, args: {})
            else:
                answer, _ = asyncio.run(run_eval._call_gemini_api_with_mcp(arm, self.SCENARIO, "k", "m"))
        self.assertEqual(answer, {"determined": True})
        return post.call_count

    def test_gemini_api_allows_sixteen_turns_in_every_arm(self):
        for arm in run_eval.ARMS:
            with self.subTest(arm=arm):
                self.assertEqual(self._gemini(arm, 15), 16)
                with self.assertRaisesRegex(RuntimeError, "16 turns"):
                    self._gemini(arm, 16)

    def test_claude_cli_gets_the_same_limit_in_every_arm(self):
        for arm in run_eval.ARMS:
            with self.subTest(arm=arm):
                cmd, _ = run_eval.build_claude_cmd(arm, "prompt", model="claude-x")
                self.assertEqual(cmd[cmd.index("--max-turns") + 1], "16")

    def test_claude_cli_reaching_the_limit_is_a_crash_not_a_malformed_answer(self):
        """A malformed answer would get a second try, which the Gemini arms do not get at the limit."""
        end = json.dumps({"type": "result", "subtype": "error_max_turns", "is_error": False, "num_turns": 16, "usage": {}})
        with self.assertRaisesRegex(RuntimeError, "16 turns") as caught:
            run_eval._claude_stream(end, [])
        self.assertEqual(run_eval._error_kind(caught.exception), "crash")


if __name__ == "__main__":
    unittest.main()
