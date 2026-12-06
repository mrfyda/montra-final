import datetime as dt
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from precocerto import daily, repair, store  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def at(hour, minute, second=0, day=4):
    return dt.datetime(2026, 12, day, hour, minute, second, tzinfo=daily.LISBON)


class Budget(unittest.TestCase):
    """Recording + setup + analysis must fit in the job's own timeout.

    2026-12-04 was lost because `window_seconds` could ask for exactly the
    workflow's 150 minutes: the deadline landed 86 s before the recording it was
    still making would have ended, so nothing was analysed and no row was
    written. These are the two numbers, in two different files, that have to
    agree.
    """

    def test_cap_plus_overheads_fit_inside_the_workflow_timeout(self):
        path = os.path.join(ROOT, ".github", "workflows", "capture.yml")
        with open(path, encoding="utf-8") as fh:
            minutes = int(re.search(r"timeout-minutes:\s*(\d+)", fh.read()).group(1))
        need = (daily.WINDOW_CAP[0] * 60 + daily.SETUP_ALLOWANCE
                + daily.ANALYSIS_ALLOWANCE)
        self.assertLessEqual(need, minutes * 60)

    def test_earliest_gate_start_gets_the_whole_cap_and_no_more(self):
        self.assertEqual(daily.window_seconds(at(18, 5)), daily.WINDOW_CAP[0] * 60)

    def test_a_capped_recording_still_covers_the_reveal(self):
        now = at(18, 5)
        ends = now + dt.timedelta(seconds=daily.window_seconds(now))
        self.assertGreater(ends, now.replace(hour=daily.REVEAL[0], minute=daily.REVEAL[1]))

    def test_late_in_the_gate_the_window_is_what_is_left(self):
        self.assertEqual(daily.window_seconds(at(18, 45)), 120 * 60)
        self.assertEqual(daily.window_seconds(at(18, 50)), 115 * 60)


class Aired(unittest.TestCase):
    def test_a_past_date_has_aired(self):
        self.assertTrue(daily.aired("2026-12-03", now=at(9, 0)))

    def test_today_has_not_aired_before_the_settle_time(self):
        self.assertFalse(daily.aired("2026-12-04", now=at(11, 46)))

    def test_today_has_aired_once_the_evening_is_well_along(self):
        self.assertTrue(daily.aired("2026-12-04", now=at(21, 30)))

    def test_a_future_date_never_has(self):
        self.assertFalse(daily.aired("2026-12-05", now=at(23, 0)))


class NotYetAired(unittest.TestCase):
    def test_a_show_still_on_screen_is_pending_not_capture_failed(self):
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "results.jsonl")
        with mock.patch.object(daily, "aired", return_value=False), \
                mock.patch.object(daily, "extract_vod_tails", return_value=[]), \
                mock.patch.object(daily.epg, "covers", return_value=True), \
                mock.patch.object(daily.epg, "was_scheduled", return_value=True):
            row, _ = daily.run("2026-12-04", "backfill",
                               os.path.join(tmp, "captures"), path)
        self.assertEqual(row["status"], "pending")
        self.assertEqual(row["detail"], "show has not finished airing yet")

    def test_the_sweep_does_not_judge_a_date_that_has_not_aired(self):
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "results.jsonl")
        with mock.patch.object(repair, "aired", side_effect=lambda d: d < "2026-12-04"):
            got = repair.gaps(path, days=2, end=dt.date(2026, 12, 4))
        self.assertNotIn("2026-12-04", got)
        self.assertIn("2026-12-03", got)

    def test_the_sweep_skips_an_explicitly_named_date_that_has_not_aired(self):
        path = os.path.join(tempfile.mkdtemp(), "results.jsonl")
        with mock.patch.object(repair, "aired", return_value=False), \
                mock.patch.object(repair, "run") as run:
            code = repair.main(["--date", "2026-12-04", "--results", path])
        run.assert_not_called()
        self.assertEqual(code, 0)
        self.assertEqual(store.load(path), [])


class Preempted(unittest.TestCase):
    """A night the show was not on must not read like a night it could not be read.

    2026-12-05: RTP1 aired `Estrelas ao Sábado` instead, the capture was clean,
    and the row carried `frames: 0`, 17 candidates and "no readable reveal in
    7200s analysed" under a `no_episode` status — three facts about an episode
    that did not exist, in the one field a reader checks to explain the row.
    """

    def test_a_preempted_night_is_explained_by_the_epg_not_by_ocr(self):
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "results.jsonl")
        outdir = os.path.join(tmp, "captures")
        os.makedirs(outdir)

        def fake_capture(video, seconds, **kwargs):
            open(video, "wb").close()
            return True, "attempt 1: 7200s of 7200s (rc=0) "

        analysis = {"status": "no_reveal", "frames": 0, "candidates": 17,
                    "runs": [[5091.0, 5093.0]], "duration": 7200.0,
                    "detail": "no readable reveal in 7200s analysed"}
        with mock.patch.object(daily, "in_gate", return_value=True), \
                mock.patch.object(daily, "capture", side_effect=fake_capture), \
                mock.patch.object(daily, "analyze", return_value=dict(analysis)), \
                mock.patch.object(daily.epg, "covers", return_value=True), \
                mock.patch.object(daily.epg, "was_scheduled", return_value=False):
            row, code = daily.run("2026-12-05", "capture", outdir, path)

        self.assertEqual(row["status"], "no_episode")
        self.assertEqual(row["detail"],
                         "not in the EPG for this date: pre-empted, or no show")
        self.assertEqual(row["capture"], "ok", "the capture did happen; keep saying so")
        for key in ("frames", "candidates", "runs", "duration"):
            self.assertNotIn(key, row)
        self.assertEqual(code, 1, "a non-ok row still fails the job")


class RevealWindow(unittest.TestCase):
    def test_the_scan_starts_a_lookback_before_the_reveal(self):
        started = at(18, 13, 37)
        start, dur = daily._window_for(started)
        reveal = started.replace(hour=daily.REVEAL[0], minute=daily.REVEAL[1],
                                 second=0, microsecond=0)
        self.assertEqual(start + daily.LOOKBACK,
                         int((reveal - started).total_seconds()))
        self.assertGreater(start, 0, "the scan must skip the hours before the montra")
        self.assertIsNone(dur, "and run to the end of the recording")

    def test_a_start_after_the_reveal_scans_from_the_top(self):
        self.assertEqual(daily._window_for(at(20, 10))[0], 0)


if __name__ == "__main__":
    unittest.main()
