"""The bundled programs must match the hand-calculated timing in run_tests.py."""

import unittest

from run_tests import CASES, run_case


def _make_test(case):
    def test(self):
        result = run_case(case)
        self.assertTrue(result.passed, "\n".join(result.failures))

    test.__doc__ = case.description
    if case.known_issue:
        # Flips to "unexpected success" once the engine is fixed: then clear known_issue.
        test = unittest.expectedFailure(test)
    return test


class ProgramTimingTests(unittest.TestCase):
    pass


for _case in CASES:
    setattr(ProgramTimingTests, f"test_{_case.name}", _make_test(_case))


if __name__ == "__main__":
    unittest.main()
