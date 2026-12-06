"""Sweep recent days for gaps and fill them from RTP Play.

This is the safety net that makes a single scheduled capture enough. It runs
later in the evening over a window of days, so a night the scheduler dropped —
or a night the reader was not sure about — is repaired rather than lost. It also
needs a real browser: `www.rtp.pt` challenges datacenter IPs.

    python -m precocerto.repair --days 7
"""
import argparse
import datetime as dt
import sys

from . import epg, store
from .daily import LISBON, aired, run


def candidate_dates(days, end=None, start=None):
    end = end or dt.datetime.now(LISBON).date()
    start = start or (end - dt.timedelta(days=days - 1))
    out, d = [], start
    while d <= end:
        if d.weekday() != 6:                 # the show is Mon-Sat
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


def gaps(results, days, end=None, start=None):
    """Dates in the window that do not have a usable row yet.

    `no_episode` is a settled answer, not a gap. `low_confidence` is a gap: it
    means we looked and could not commit to a verdict. A date whose show has
    not finished airing is not a gap either — there is nothing to find yet, and
    trying would write `capture_failed` over a broadcast still on screen.
    """
    rows = {r.get("date"): r for r in store.load(results)}
    out = []
    for date in candidate_dates(days, end, start):
        if not aired(date):
            continue
        row = rows.get(date)
        if row is None:
            out.append(date)
            continue
        status = row.get("status")
        if status not in ("capture_failed", "pending", "no_reveal",
                          "no_graphic", "no_total", "low_confidence"):
            continue
        # A truncated upload will not heal. Retrying it every night would crowd
        # real gaps out of the budget, so give it three goes and then settle.
        if row.get("tries", 0) >= 3:
            continue
        out.append(date)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--date", help="repair exactly this date")
    ap.add_argument("--outdir", default="captures")
    ap.add_argument("--results", default="data/results.jsonl")
    ap.add_argument("--max", type=int, default=4, help="cap work per run")
    a = ap.parse_args(argv)

    if a.date:
        todo = [a.date]
    else:
        todo = gaps(a.results, a.days)[-a.max:]

    if not todo:
        print("nothing to repair")
        return 0

    print("repairing: %s" % ", ".join(todo), flush=True)
    worst = 0
    for date in todo:
        if not aired(date):
            print("%s: show has not finished airing yet, not repairing" % date, flush=True)
            continue
        if not epg.was_scheduled(date) and epg.covers(date):
            print("%s: epg says no show, skipping" % date, flush=True)
            continue
        prev = next((r for r in store.load(a.results) if r.get("date") == date), {})
        row, code = run(date, "backfill", a.outdir, a.results,
                        extra={"tries": prev.get("tries", 0) + 1})
        print("%s -> %s (%s)" % (date, row.get("status"), row.get("detail", "")),
              flush=True)
        worst = max(worst, code)
    return 0 if worst == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
