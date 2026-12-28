import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from precocerto.analyze import select_runs  # noqa: E402


class SelectRuns(unittest.TestCase):
    def test_keeps_longest_and_late_short_runs(self):
        # The 25 Dec tail: a 2s reveal run ranked 6th of 7 by duration and was
        # third from the end; both facts must get it selected.
        runs = [(138.0, 156.0), (266.0, 268.0), (280.0, 284.0),
                (340.0, 344.0), (364.0, 366.0), (378.0, 382.0),
                (404.0, 404.0)]
        chosen = select_runs(runs)
        self.assertIn((364.0, 366.0), chosen)
        self.assertIn((138.0, 156.0), chosen)
        self.assertEqual(len(chosen), len(set(chosen)))

    def test_deduplicates_overlap_between_longest_and_late(self):
        runs = [(0.0, 10.0), (2.0, 4.0)]
        chosen = select_runs(runs)
        self.assertEqual(len(chosen), len(set(chosen)))
        self.assertEqual(set(chosen), set(runs))

    def test_empty(self):
        self.assertEqual(select_runs([]), [])


if __name__ == "__main__":
    unittest.main()
