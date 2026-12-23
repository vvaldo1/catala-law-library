import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "activitylog.py"
STAMP_RE = re.compile(r"^### \d{4}-\d\d-\d\d \d\d:\d\d:\d\d \S+ \(UTC[+-]\d{4}\)$", re.M)
FIELDS = ["what", "files", "commands", "result", "decision", "next"]


def run(root, *args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        capture_output=True, text=True,
    )


def add(root, **overrides):
    args = ["add"]
    for f in FIELDS:
        args += [f"--{f}", overrides.get(f, f"{f} text")]
    return run(root, *args)


def stamp(dt):
    return f"### {dt.strftime('%Y-%m-%d %H:%M:%S')} UTC (UTC+0000)"


def write_log(root, stamps, extra_lines=0):
    body = "# Activity Log\n\n## Carry-over\n\n## Entries\n"
    for s in stamps:
        body += f"\n{s}\n\n- What: x\n"
    body += "filler\n" * extra_lines
    (root / "ACTIVITY_LOG.md").write_text(body)


class AddTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def test_creates_log_with_header_carryover_entries(self):
        self.assertEqual(add(self.root).returncode, 0)
        text = (self.root / "ACTIVITY_LOG.md").read_text()
        self.assertTrue(text.startswith("# Activity Log"))
        self.assertLess(text.index("## Carry-over"), text.index("## Entries"))

    def test_entry_has_system_stamp_and_all_fields(self):
        add(self.root, what="did a thing")
        text = (self.root / "ACTIVITY_LOG.md").read_text()
        self.assertEqual(len(STAMP_RE.findall(text)), 1)
        expected = subprocess.run(["date", "+%Y-%m-%d"], capture_output=True, text=True).stdout.strip()
        self.assertIn(f"### {expected}", text)
        self.assertIn("- What: did a thing", text)
        for label in ["Files", "Commands", "Result", "Decision", "Next"]:
            self.assertIn(f"- {label}: ", text)
        entry = text[text.index("## Entries"):]
        self.assertLess(entry.index("- What:"), entry.index("- Next:"))

    def test_appends_and_keeps_earlier_entries(self):
        add(self.root, what="first")
        add(self.root, what="second")
        text = (self.root / "ACTIVITY_LOG.md").read_text()
        self.assertEqual(len(STAMP_RE.findall(text)), 2)
        self.assertLess(text.index("first"), text.index("second"))

    def test_all_fields_required(self):
        r = run(self.root, "add", "--what", "only what")
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((self.root / "ACTIVITY_LOG.md").exists())

    def test_newlines_in_values_cannot_forge_a_stamp(self):
        add(self.root, result="line one\n### 2000-01-01 00:00:00 UTC (UTC+0000)")
        text = (self.root / "ACTIVITY_LOG.md").read_text()
        self.assertEqual(len(STAMP_RE.findall(text)), 1)


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.now = datetime.now(timezone.utc)

    def test_reports_counts_and_not_due(self):
        write_log(self.root, [stamp(self.now - timedelta(hours=2)), stamp(self.now)])
        out = run(self.root, "check").stdout
        self.assertIn("Entries: 2", out)
        self.assertRegex(out, r"Lines: \d+")
        self.assertRegex(out, r"Hours since first entry: 2\.\d")
        self.assertIn("Archive due: no", out)

    def test_due_after_24_hours(self):
        write_log(self.root, [stamp(self.now - timedelta(hours=25))])
        self.assertIn("Archive due: yes", run(self.root, "check").stdout)

    def test_due_over_300_lines(self):
        write_log(self.root, [stamp(self.now)], extra_lines=300)
        self.assertIn("Archive due: yes", run(self.root, "check").stdout)

    def test_no_entries(self):
        write_log(self.root, [])
        out = run(self.root, "check").stdout
        self.assertIn("Entries: 0", out)
        self.assertIn("Archive due: no", out)


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.stamps = [stamp(datetime(2026, 12, 18, 9, tzinfo=timezone.utc)),
                       stamp(datetime(2026, 12, 20, 9, tzinfo=timezone.utc))]

    def test_moves_log_and_starts_fresh(self):
        write_log(self.root, self.stamps)
        old = (self.root / "ACTIVITY_LOG.md").read_text()
        self.assertEqual(run(self.root, "archive").returncode, 0)
        target = self.root / "archive" / "ACTIVITY_LOG_2026-12-18_to_2026-12-20.md"
        self.assertEqual(target.read_text(), old)
        fresh = (self.root / "ACTIVITY_LOG.md").read_text()
        self.assertIn("## Carry-over", fresh)
        self.assertIn("## Entries", fresh)
        self.assertIn("archive/ACTIVITY_LOG_2026-12-18_to_2026-12-20.md", fresh)
        self.assertEqual(len(STAMP_RE.findall(fresh)), 0)

    def test_never_overwrites(self):
        for _ in range(3):
            write_log(self.root, self.stamps)
            run(self.root, "archive")
        names = sorted(p.name for p in (self.root / "archive").iterdir())
        self.assertEqual(names, [
            "ACTIVITY_LOG_2026-12-18_to_2026-12-20.md",
            "ACTIVITY_LOG_2026-12-18_to_2026-12-20_2.md",
            "ACTIVITY_LOG_2026-12-18_to_2026-12-20_3.md",
        ])

    def test_refuses_empty_log(self):
        write_log(self.root, [])
        self.assertNotEqual(run(self.root, "archive").returncode, 0)
        self.assertFalse((self.root / "archive").exists())


if __name__ == "__main__":
    unittest.main()
