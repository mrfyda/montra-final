import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from precocerto import store  # noqa: E402


class Corrections(unittest.TestCase):
    """A human ruling recomputes the verdict, and the verdict is one-sided.

    The margin forgives a guess below the price and nothing else, so a
    recomputation that used `difference <= margin` would turn 2026-12-01 (730
    over a 2.000 margin) back into a win.
    """

    def row(self, **kw):
        base = {"date": "2026-12-01", "status": "ok", "total": 19270,
                "guess": 20000, "margin": 2000, "difference": 730, "won": True}
        base.update(kw)
        return base

    def test_an_overshoot_stays_a_loss_when_a_correction_recomputes_it(self):
        fixed = store.apply_corrections(self.row(), {"2026-12-01": {"margin": 2000}})
        self.assertFalse(fixed["won"])

    def test_an_undershoot_inside_the_margin_is_a_win(self):
        fixed = store.apply_corrections(
            self.row(total=24850, guess=24500, margin=1000, difference=350, won=False),
            {"2026-12-01": {"margin": 1000}})
        self.assertTrue(fixed["won"])

    def test_the_correction_still_overrides_the_number(self):
        fixed = store.apply_corrections(self.row(), {"2026-12-01": {"margin": 500}})
        self.assertEqual(fixed["margin"], 500)
        self.assertEqual((fixed["corrected"]["margin"]["was"],
                          fixed["corrected"]["margin"]["now"]), (2000, 500))


if __name__ == "__main__":
    unittest.main()
