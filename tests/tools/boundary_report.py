"""Boundary results as asserted cases: each subTest is one case.

Run: python3 -m tests.tools.boundary_report
"""

import sys
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class CaseCounter(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.cases = Counter()
        self.methods_without_cases = []
        self._with_cases = set()

    def addSubTest(self, test, subtest, outcome):
        super().addSubTest(test, subtest, outcome)
        self._with_cases.add(test.id())
        status = "pass" if outcome is None else "fail" if issubclass(outcome[0], test.failureException) else "error"
        self.cases[test.__class__.__module__.rsplit(".", 1)[-1], status] += 1

    def stopTest(self, test):
        super().stopTest(test)
        if test.id() not in self._with_cases:
            self.methods_without_cases.append(test.id())


def run():
    result = CaseCounter()
    unittest.defaultTestLoader.discover(str(ROOT / "tests" / "boundary"), top_level_dir=str(ROOT)).run(result)
    return result


def main():
    result = run()
    for module in sorted({m for m, _ in result.cases}):
        counts = {s: result.cases[module, s] for s in ("pass", "fail", "error")}
        print(f"{module}: {sum(counts.values())} cases, {counts['pass']} pass, {counts['fail']} fail, {counts['error']} error")
    print(f"total: {sum(result.cases.values())} cases, {sum(v for (_, s), v in result.cases.items() if s == 'pass')} pass")
    for test_id in result.methods_without_cases:
        print(f"no subTest: {test_id}")
    return 0 if result.wasSuccessful() and not result.methods_without_cases else 1


if __name__ == "__main__":
    sys.exit(main())
