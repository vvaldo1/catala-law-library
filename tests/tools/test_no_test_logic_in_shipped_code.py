"""Guard: shipped code (laws/, mcp_server/) holds no test logic.

Shipped code must not name test examples, read fixtures, import test
frameworks, or branch on which test is running. Tests reach the law code only
through its public entry points.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHIPPED = ("laws", "mcp_server")
SUFFIXES = {".py", ".catala_en"}

FORBIDDEN = [
    (re.compile(r"\bp(?:501|596)_p?\d"), "IRS example id"),
    (re.compile(r"example_id"), "branch on example id"),
    (re.compile(r"_examples\.json|eitc_table|\btests\W+official\b|\btests[/.]"), "reference to test fixtures or tests/"),
    (re.compile(r"^\s*(?:import|from)\s+(?:unittest|pytest)\b", re.M), "test framework import"),
    (re.compile(r"^\s*(?:import|from)\s+policyengine", re.M), "PolicyEngine import (AGPL-3.0)"),
]


def violations(text):
    """(pattern description, matched text) for every forbidden pattern in text."""
    return [(why, m.group(0)) for rx, why in FORBIDDEN for m in rx.finditer(text)]


def shipped_files():
    for top in SHIPPED:
        base = ROOT / top
        if base.exists():
            yield from (p for p in base.rglob("*") if p.suffix in SUFFIXES and p.is_file())


class NoTestLogicInShippedCodeTest(unittest.TestCase):
    def test_shipped_code_is_clean(self):
        found = {str(p.relative_to(ROOT)): v for p in shipped_files() if (v := violations(p.read_text(encoding="utf-8")))}
        self.assertEqual(found, {})

    def test_guard_catches_planted_examples(self):
        planted = [
            'if example_id == "p501_p09_hoh_ex1_child_18":',
            "DATA = json.load(open('tests/official/pub596_2025_examples.json'))",
            "import unittest",
            "from policyengine_us import Simulation",
            "TABLE = json.load(open('data/eitc_table_2025.json'))",
            "FIXTURES = ROOT / 'tests' / 'official'",
            "from tests.official.household_paths import paths",
        ]
        for line in planted:
            with self.subTest(line=line):
                self.assertTrue(violations(line))

    def test_guard_scans_the_law_code(self):
        files = {p.name for p in shipped_files()}
        self.assertIn("definitions.catala_en", files)
        self.assertIn("household.py", files)


if __name__ == "__main__":
    unittest.main()
