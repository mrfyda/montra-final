"""The page and the pipeline must agree on the numbers.

The page is not generated from the pipeline: it reads the committed JSONL and
re-applies `corrections.json` itself, because that is the only way the site stays
a view of the database rather than a second copy of it. Two implementations of
one ruling drift unless something compares them, so the page's own
`--selftest` runs here and its counts are held against `store.load`.
"""
import json
import os
import shutil
import subprocess
import unittest

from precocerto import store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = os.path.join(ROOT, "data", "results.jsonl")
APP = os.path.join(ROOT, "site", "app.js")
PAGES = os.path.join(ROOT, ".github", "workflows", "pages.yml")


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class Site(unittest.TestCase):
    def test_the_page_counts_what_the_pipeline_counts(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        out = subprocess.run(["node", "site/app.js", "--selftest"], cwd=ROOT,
                             capture_output=True, text=True, check=True)
        page = json.loads(out.stdout)
        rows = store.load(RESULTS)
        ok = [r for r in rows if r.get("status") == "ok"]
        self.assertEqual(page["rows"], len(rows))
        self.assertEqual(page["ok"], len(ok),
                         "a row the pipeline settles must be settled on the page")
        self.assertEqual(page["wins"], sum(1 for r in ok if r.get("won")))

    def test_every_settled_row_carries_the_fields_the_page_reads(self):
        self.assertIn('VERDICT_FIELDS = ["total", "guess", "margin", '
                      '"difference", "won"]', read(APP))
        for row in store.load(RESULTS):
            if row.get("status") == "ok":
                for key in ("total", "guess", "margin", "difference", "won"):
                    self.assertIn(key, row, "%s has no %s" % (row["date"], key))

    def test_the_deploy_stages_exactly_what_the_page_fetches(self):
        workflow = read(PAGES)
        app = read(APP)
        for path in ("data/results.jsonl", "data/corrections.json"):
            self.assertIn(path, workflow)
            self.assertIn('"./' + path + '"', app)
        self.assertIn("cp -r site/. _site/", workflow)

    def test_the_page_is_not_behind_a_schedule(self):
        # Both triggers matter: a new row must republish the site, or the page
        # silently keeps yesterday's numbers.
        self.assertIn("data/results.jsonl", read(PAGES).split("paths:")[1])


if __name__ == "__main__":
    unittest.main()
