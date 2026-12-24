"""scripts/example.py asks the README's example question without an AI app; the answer is the IRS table's."""

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TABLE = ROOT / "tests" / "official" / "fixtures" / "eitc_table_2025.json"


class ExampleTest(unittest.TestCase):
    def test_prints_the_readme_question_and_the_irs_amount(self):
        table = json.loads(TABLE.read_text(encoding="utf-8"))
        single_no_child = 2 + table["columns"].index("single_0")
        [row] = [r for r in table["rows"] if r[0] <= 7500 < r[1]]
        run = subprocess.run([sys.executable, "-m", "scripts.example"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertRegex(run.stdout, rf"(?m)^Credit: \${row[single_no_child]}$")
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        self.assertIn("python3 -m scripts.example", readme)
        self.assertIn(re.search(r"(?m)^Question: (.+)$", run.stdout).group(1), readme)
        self.assertIn(f"The answer should be ${row[single_no_child]}.", readme)


if __name__ == "__main__":
    unittest.main()
