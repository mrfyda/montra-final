import datetime as dt
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from precocerto import daily, repair, store  # noqa: E402


class Gaps(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "results.jsonl")

    def test_missing_and_unsettled_are_gaps(self):
        store.upsert(self.path, {"date": "2026-11-30", "status": "ok"})
        store.upsert(self.path, {"date": "2026-12-01", "status": "low_confidence"})
        store.upsert(self.path, {"date": "2026-11-26", "status": "no_reveal", "tries": 3})
        got = repair.gaps(self.path, days=7, end=dt.date(2026, 12, 3))
        self.assertNotIn("2026-11-30", got, "a settled ok row is not a gap")
        self.assertIn("2026-12-01", got, "low_confidence is worth another look")
        self.assertNotIn("2026-11-26", got, "a source that cannot heal stops being retried")


class RepairCallsRun(unittest.TestCase):
    """Guards the signature repair depends on — it broke once, silently."""

    def test_passes_tries_to_run(self):
        path = os.path.join(tempfile.mkdtemp(), "results.jsonl")
        seen = {}

        def fake_run(date, mode, outdir, results, extra=None):
            seen["extra"] = extra
            return {"date": date, "status": "ok"}, 0

        with mock.patch.object(daily, "run", fake_run), \
                mock.patch.object(repair, "run", fake_run), \
                mock.patch.object(repair.epg, "was_scheduled", return_value=True):
            repair.main(["--date", "2026-11-27", "--results", path])
        self.assertEqual(seen["extra"], {"tries": 1})
