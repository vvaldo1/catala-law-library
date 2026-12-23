"""No Google API key may appear in eval results or the activity logs."""

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
KEY_PATTERN = re.compile(r"AIza[0-9A-Za-z_\-]{35}")


def files_with_keys(paths):
    """Names of files holding a key: never the key itself, so a failure message cannot leak it."""
    value = os.environ.get("GEMINI_API_KEY", "").strip()
    forms = {value, json.dumps(value)[1:-1]} - {""}
    hits = []
    for p in paths:
        if p.is_file():
            text = p.read_text(encoding="utf-8", errors="replace")
            if KEY_PATTERN.search(text) or any(f in text for f in forms):
                hits.append(str(p))
    return hits


def result_files(folder=ROOT / "eval" / "results"):
    """Every file in the results folder and all its subfolders."""
    return [p for p in folder.rglob("*") if p.is_file()]


def files_with_private_ids(paths):
    bad = re.compile(r'(session_id|uuid)\\?"\s*:\s*\\?"[0-9a-f]{8}-|/home/[^/\s"]+|/Users/[^/\s"]+')
    # eval/run_eval.py writes its checkpoint's full path into the local reports, which git ignores
    known = re.compile(r"checkpoint\W+/\S+?\.jsonl")
    return [str(p) for p in paths if bad.search(known.sub("", p.read_text(encoding="utf-8", errors="replace")))]


class NoApiKeysTest(unittest.TestCase):
    def test_pattern_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            leak = Path(tmp) / "row.jsonl"
            leak.write_text('{"error": "url ?key=' + "AIza" + "B" * 35 + '"}', encoding="utf-8")
            self.assertEqual(files_with_keys([leak]), [str(leak)])

    def test_actual_key_value_is_detected_whatever_its_shape(self):
        value = 'odd "shape"\n key'
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict("os.environ", {"GEMINI_API_KEY": value + "\n"}):
            plain, escaped, clean = (Path(tmp) / n for n in ("plain.md", "row.jsonl", "clean.md"))
            plain.write_text("x " + value, encoding="utf-8")
            escaped.write_text(json.dumps({"error": value}), encoding="utf-8")
            clean.write_text("nothing here", encoding="utf-8")
            self.assertEqual(files_with_keys([plain, escaped, clean]), [str(plain), str(escaped)])

    def test_unset_key_matches_nothing(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict("os.environ", {"GEMINI_API_KEY": " "}):
            clean = Path(tmp) / "clean.md"
            clean.write_text("nothing here", encoding="utf-8")
            self.assertEqual(files_with_keys([clean]), [])

    def test_results_and_activity_logs_hold_no_key(self):
        paths = result_files() + [ROOT / "ACTIVITY_LOG.md", ROOT / "PROGRESS.md"]
        paths += list((ROOT / "archive").glob("ACTIVITY_LOG_*.md"))
        self.assertEqual(files_with_keys(paths), [])

    def test_scans_reach_every_subfolder(self):
        with tempfile.TemporaryDirectory() as tmp:
            leaks = [Path(tmp) / n for n in ("top.jsonl", "a/row.jsonl", "a/b/report.md", "a/b/console.txt")]
            for leak in leaks:
                leak.parent.mkdir(parents=True, exist_ok=True)
                leak.write_text('"path": "/home/' + 'someone/x", "key": "' + "AIza" + "B" * 35 + '"', encoding="utf-8")
            names = sorted(map(str, leaks))
            self.assertEqual(sorted(files_with_keys(result_files(Path(tmp)))), names)
            self.assertEqual(sorted(files_with_private_ids(result_files(Path(tmp)))), names)

    def test_results_hold_no_session_ids_or_home_paths(self):
        files = result_files()
        self.assertIn("heldout_run", {p.parent.name for p in files})
        self.assertEqual(files_with_private_ids(files), [])

    def test_gitignore_covers_env_files(self):
        for path in (".env", "eval/.env", ".env.local"):
            with self.subTest(path=path):
                done = subprocess.run(["git", "check-ignore", "-q", path], cwd=ROOT)
                self.assertEqual(done.returncode, 0, f"{path} is not ignored by .gitignore")


if __name__ == "__main__":
    unittest.main()
