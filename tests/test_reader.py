import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from precocerto.reader import parse_amount, read_frame, solve  # noqa: E402


class ParseAmount(unittest.TestCase):
    def test_portuguese_thousands(self):
        self.assertEqual(parse_amount("21.570"), 21570)
        self.assertEqual(parse_amount("1.570"), 1570)

    def test_separator_often_missing(self):
        self.assertEqual(parse_amount("21570"), 21570)
        self.assertEqual(parse_amount("20 000"), 20000)

    def test_three_digit_margin(self):
        # 26 Nov: MARGEM 500. Rejecting it made a 3-row reveal look like a 2-row
        # LED-wall graphic, and produced a fake exact hit.
        self.assertEqual(parse_amount("500"), 500)

    def test_rejects_noise(self):
        for junk in ("", "Hoje", "21:35", "12", "1234567"):
            self.assertIsNone(parse_amount(junk), junk)


class Solve(unittest.TestCase):
    """The reveal shows VALOR/APOSTA/DIFERENCA; the margin sits on the LED wall."""

    def test_loss(self):
        obs = [[21570, 20000, 1570]] * 4 + [[20000, 1000]] * 6
        out = solve(obs)
        self.assertEqual((out["total"], out["guess"], out["margin"]), (21570, 20000, 1000))
        self.assertFalse(out["won"])
        self.assertEqual(out["status"], "ok")

    def test_exact_guess_is_a_win(self):
        obs = [[31800, 23800, 8000]] * 3 + [[23800, 8000]] * 3
        out = solve(obs)
        self.assertTrue(out["won"], "difference equal to the margin must count as a win")

    def test_guessing_above_the_price_loses_however_close(self):
        # 2026-12-01: guessed 20.000 against 19.270 with a 2.000 margin. 730 is
        # inside the margin and still a loss — the margin forgives undershoots.
        obs = [[19270, 20000, 730]] * 6 + [[20000, 2000]] * 6
        out = solve(obs)
        self.assertEqual((out["total"], out["guess"], out["margin"]), (19270, 20000, 2000))
        self.assertEqual(out["difference"], 730)
        self.assertFalse(out["won"])
        self.assertEqual(out["status"], "ok")

    def test_guessing_under_the_price_within_the_margin_wins(self):
        obs = [[24850, 24500, 350]] * 6 + [[24500, 1000]] * 6
        out = solve(obs)
        self.assertEqual(out["difference"], 350)
        self.assertTrue(out["won"])

    def test_third_row_may_be_the_margin(self):
        # 28 Nov: the reveal graphic itself carried MARGEM, not DIFERENCA
        obs = [[31800, 23800, 1500]] * 5
        out = solve(obs)
        self.assertEqual(out["margin"], 1500)
        self.assertEqual(out["difference"], 8000)
        self.assertEqual(out["margin_source"], "reveal")
        self.assertFalse(out["won"])

    def test_margin_from_led_wall(self):
        obs = [[31800, 23800, 8000]] * 2 + [[23800, 1500]] * 9
        out = solve(obs)
        self.assertEqual(out["margin"], 1500)
        self.assertEqual(out["margin_source"], "led_wall")

    def test_degraded_two_row_reveal_is_not_an_exact_hit(self):
        # 26 Nov as it actually read before the fix: VALOR, APOSTA, and the
        # margin row dropped. 22.500 against 20.840 is a loss, never a win.
        obs = [[(20840, 50), (22500, 50)]] * 5 + [[(20840, 50), (22500, 50), (500, 50)]] * 3
        out = solve(obs)
        self.assertEqual((out["total"], out["guess"], out["margin"]), (20840, 22500, 500))
        self.assertEqual(out["difference"], 1660)
        self.assertFalse(out["won"])

    def test_no_reveal(self):
        self.assertEqual(solve([])["status"], "no_reveal")
        self.assertEqual(solve([[20000, 1000]] * 3)["status"], "no_total")

    def test_no_margin(self):
        out = solve([[31800, 23800, 8000]] * 3)
        self.assertEqual(out["status"], "no_margin")
        self.assertEqual(out["total"], 31800)

    def test_single_frame_difference_only_gives_no_margin(self):
        # third row equals |VALOR-APOSTA|, so it is the difference, not a margin
        out = solve([[21570, 20000, 1570]])
        self.assertEqual(out["status"], "no_margin")

    def test_single_frame_is_not_trusted(self):
        out = solve([[31800, 23800, 1500]])
        self.assertEqual(out["status"], "low_confidence")
        self.assertEqual(out["margin"], 1500)


@unittest.skipUnless(os.environ.get("PRECOCERTO_FIXTURES"),
                     "set PRECOCERTO_FIXTURES=1 to run image fixtures")
class FixtureFrames(unittest.TestCase):
    def test_reveal_frame_yields_two_values(self):
        values = [r["value"] for r in read_frame("fixtures/2026-11-18_reveal.jpg")]
        self.assertIn(21570, values)
        self.assertIn(20000, values)


if __name__ == "__main__":
    unittest.main()
