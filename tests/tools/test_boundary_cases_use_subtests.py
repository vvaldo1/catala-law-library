"""Every boundary case runs in its own subTest, so results count cases, not methods."""

import unittest

from tests.tools.boundary_report import CaseCounter, run


class BoundaryCasesUseSubTestsTest(unittest.TestCase):
    def test_counter_counts_subtests_and_flags_bare_methods(self):
        class _Planted(unittest.TestCase):
            def test_two_cases(self):
                for n in (1, 2):
                    with self.subTest(n=n):
                        self.assertEqual(n, n)

            def test_bare(self):
                self.assertTrue(True)

        result = CaseCounter()
        unittest.defaultTestLoader.loadTestsFromTestCase(_Planted).run(result)
        self.assertEqual(sum(result.cases.values()), 2)
        self.assertEqual([t.rsplit(".", 1)[-1] for t in result.methods_without_cases], ["test_bare"])

    def test_every_boundary_method_runs_its_cases_in_subtests(self):
        result = run()
        self.assertEqual(result.methods_without_cases, [])
        self.assertGreater(sum(result.cases.values()), 0)


if __name__ == "__main__":
    unittest.main()
