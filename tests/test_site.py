"""The page and the pipeline must agree on the numbers.

The page is not generated from the pipeline: it reads the committed JSONL
directly, so the site stays a view of the database rather than a second copy of
it. The page's own `--selftest` runs here and its counts are held against
`store.load`.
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
        # The page counts overshoots itself; the one-sided margin is the rule
        # most likely to be re-implemented differently on the two sides.
        self.assertEqual(page["over"],
                         sum(1 for r in ok if r["guess"] > r["total"]))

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
        self.assertIn("data/results.jsonl", workflow)
        self.assertIn('"./data/results.jsonl"', app)
        self.assertIn("cp -r site/. _site/", workflow)

    def test_a_new_row_republishes_the_site(self):
        # Both paths matter. The push filter covers a human editing the data; the
        # workflow_run covers the pipeline, whose commits arrive under
        # GITHUB_TOKEN and therefore start no push workflow at all.
        workflow = read(PAGES)
        self.assertIn("data/results.jsonl", workflow.split("paths:")[1])
        self.assertIn("workflow_run:", workflow)
        for name in ("capture", "repair"):
            self.assertIn('"%s"' % name, workflow.split("workflow_run:")[1])

    def test_the_deploy_reads_the_branch_tip_not_the_triggering_commit(self):
        # On workflow_run, checkout defaults to the commit the upstream run
        # started from — the parent of the row it wrote.
        self.assertIn("ref: ${{ github.event.repository.default_branch }}",
                      read(PAGES))

    def test_every_cited_evidence_crop_exists(self):
        for row in store.load(RESULTS):
            ev = row.get("evidence")
            if ev:
                self.assertTrue(os.path.exists(os.path.join(ROOT, ev)),
                                "%s cites missing %s" % (row["date"], ev))


if __name__ == "__main__":
    unittest.main()
