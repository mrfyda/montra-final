import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from precocerto import store  # noqa: E402


class Store(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "results.jsonl")

    def test_a_good_row_is_not_overwritten_by_a_failure(self):
        store.upsert(self.path, {"date": "2026-12-08", "status": "ok", "total": 21770})
        rows, written = store.upsert(
            self.path, {"date": "2026-12-08", "status": "capture_failed"})
        self.assertFalse(written)
        self.assertEqual(rows[0]["status"], "ok")
        self.assertEqual(store.load(self.path)[0]["total"], 21770)

    def test_force_replaces_an_existing_ok_row(self):
        store.upsert(self.path, {"date": "2026-12-08", "status": "ok", "total": 21710})
        _, written = store.upsert(
            self.path, {"date": "2026-12-08", "status": "ok", "total": 21770}, force=True)
        self.assertTrue(written)
        self.assertEqual(store.load(self.path)[0]["total"], 21770)

    def test_rows_are_sorted_by_date_and_strip_internal_fields(self):
        store.upsert(self.path, {"date": "2026-12-09", "status": "ok", "traces": [1]})
        store.upsert(self.path, {"date": "2026-12-07", "status": "ok", "_tmp": True})
        rows = store.load(self.path)
        self.assertEqual([r["date"] for r in rows], ["2026-12-07", "2026-12-09"])
        self.assertNotIn("traces", rows[1])
        self.assertNotIn("_tmp", rows[0])


if __name__ == "__main__":
    unittest.main()
