"""One night: gate, capture, analyse, classify, store, alert.

    python -m precocerto.daily --date 2026-12-02 --capture
    python -m precocerto.daily --date 2026-12-02 --backfill   # from RTP Play
"""
import argparse
import datetime as dt
import json
import os
import subprocess
import sys
from zoneinfo import ZoneInfo

from . import epg, rtp, store
from .analyze import analyze
from .capture import capture
from .frames import FFMPEG, duration

LISBON = ZoneInfo("Europe/Lisbon")
WINDOW_END = (20, 45)
# Both crons fire in both seasons (16:14/17:14 UTC); this band catches exactly
# one of them whatever the DST offset, and still tolerates ~35 min of the delay
# GitHub routinely applies to scheduled runs.
GATE = (18, 5, 18, 50)


def local_now():
    return dt.datetime.now(LISBON)


def in_gate(now=None):
    now = now or local_now()
    return GATE[0] * 60 + GATE[1] <= now.hour * 60 + now.minute <= GATE[2] * 60 + GATE[3]


def window_seconds(now=None):
    """Record until the end of the slot, not for a fixed duration.

    A run that starts late should still cover the montra rather than stopping
    short of it; the reveal is minutes before 20:00, never after.
    """
    now = now or local_now()
    end = now.replace(hour=WINDOW_END[0], minute=WINDOW_END[1], second=0, microsecond=0)
    seconds = int((end - now).total_seconds())
    return max(15 * 60, min(seconds, 150 * 60))


def notify(text, level="info"):
    """ntfy.sh push. Silence if unconfigured — never fail a run over a bell."""
    topic = os.environ.get("NTFY_TOPIC")
    if not topic:
        return
    subprocess.run(["curl", "-s", "-m", "15", "-H", "Title: preco-certo",
                    "-H", "Priority: %s" % ("default" if level == "info" else "high"),
                    "-d", text, "https://ntfy.sh/%s" % topic],
                   capture_output=True)


def heartbeat(ok, message):
    url = os.environ.get("HEALTHCHECK_URL")
    if not url:
        return
    target = url if ok else url.rstrip("/") + "/fail"
    subprocess.run(["curl", "-s", "-m", "15", "-d", message, target], capture_output=True)


def extract_vod_tails(date_iso, outdir, tail=420):
    """Tail clips for every part of the on-demand episode, in broadcast order.

    A split episode is listed as part 1 only; the reveal lives at the end of the
    *last* part, so all parts are grabbed and analysed newest-first.
    """
    os.makedirs(outdir, exist_ok=True)
    episodes = rtp.list_episodes()
    print("backfill %s: %d episodes listed" % (date_iso, len(episodes)), flush=True)
    for url, eid in episodes:
        got = rtp.episode_date(url)
        if got != date_iso:
            continue
        print("  %s -> %s" % (eid, got), flush=True)
        paths = []
        for n, purl in rtp.parts(url):
            hls = rtp.vod_hls(purl)
            if not hls:
                print("  part %d: no hls" % n, flush=True)
                continue
            out = os.path.join(outdir, "vod-%s-p%d.ts" % (date_iso, n))
            proc = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error",
                                   "-sseof", "-%d" % tail, "-i", hls,
                                   "-c", "copy", "-y", out],
                                  capture_output=True, encoding="utf-8", errors="replace")
            size = os.path.getsize(out) if os.path.exists(out) else 0
            print("  part %d: %.0fs of source, %d bytes rc=%d%s"
                  % (n, duration(hls), size, proc.returncode,
                     "" if size > 1_000_000 else " " + (proc.stderr or "")[:200]), flush=True)
            if size > 1_000_000:
                paths.append(out)
        if paths:
            return paths
    return []


def run(date_iso, mode, outdir, results, extra=None):
    row = {"date": date_iso}
    row.update(extra or {})
    video = os.path.join(outdir, "%s.ts" % date_iso)

    started = local_now()
    if os.path.exists(video) and os.path.getsize(video) > 50_000_000:
        row["capture"] = "present"
    elif mode == "capture":
        if not in_gate():
            print("outside the capture gate (%s local); not recording" % local_now().strftime("%H:%M"))
            return row, 0
        ok, detail = capture(video, window_seconds())
        row["capture"] = "ok" if ok else "failed"
        row["capture_detail"] = detail
        print(detail)
        if not ok:
            notify("capture failed for %s: %s" % (date_iso, detail), "high")
    else:
        row["capture"] = "missing"

    if os.path.exists(video):
        res = analyze(video, window=_window_for(date_iso, started),
                      keep_evidence=os.path.join("evidence", "%s.jpg" % date_iso))
        row.update({k: v for k, v in res.items() if k != "traces"})
        row["source"] = "live"
    else:
        tails = extract_vod_tails(date_iso, os.path.join(outdir, "vod"))
        res = None
        for tail in reversed(tails):        # the reveal sits at the end
            res = analyze(tail, keep_evidence=os.path.join(
                "evidence", "%s.jpg" % date_iso))
            if res.get("status") == "ok":
                break
        if not tails:
            # A scheduled show whose upload has not appeared yet is not a failed
            # capture — it is late. Saying "capture_failed" would put a hole in
            # the coverage numbers for a row that is about to be fillable.
            slot = epg.slot(date_iso)
            lagging = False
            if slot:
                try:
                    stop = dt.datetime.strptime(slot["stop"], "%Y%m%d%H%M%S").replace(
                        tzinfo=LISBON)
                    lagging = 0 <= (local_now() - stop).total_seconds() < 12 * 3600
                except (KeyError, ValueError):
                    lagging = False
            if lagging:
                row["status"] = "pending"
                row["detail"] = "show aired; on-demand upload not published yet"
            else:
                row["detail"] = "no on-demand parts found for this date"
        if res is not None:
            row.update({k: v for k, v in res.items() if k != "traces"})
            row["source"] = "vod"
            row["parts"] = len(tails)
        else:
            row.setdefault("status", "capture_failed")

    # Classify against the schedule, so a non-broadcast day is not a hole.
    covered = epg.covers(date_iso)
    scheduled = epg.was_scheduled(date_iso)
    row["epg"] = "scheduled" if scheduled else ("not_scheduled" if covered else "unknown")
    # 'not listed' only means 'no show' when the feed actually holds that day.
    # Outside its window an absence proves nothing, and must not disguise a
    # failed capture as a normal non-broadcast day.
    if covered and not scheduled and row.get("status") != "ok":
        row["status"] = "no_episode"

    kept = store.upsert(results, row)
    if isinstance(kept, tuple):
        _, written = kept
        if not written:
            print("kept existing ok row for %s (new status was %s)" % (date_iso, row.get("status")))
            row = next((r for r in kept[0] if r.get("date") == date_iso), row)
    ok = row.get("status") == "ok"
    heartbeat(ok, "%s %s" % (date_iso, row.get("status")))
    if not ok:
        notify("%s -> %s" % (date_iso, row.get("status")), "high")
    return row, 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=local_now().date().isoformat())
    ap.add_argument("--mode", choices=["capture", "backfill", "auto"], default="auto")
    ap.add_argument("--outdir", default="captures")
    ap.add_argument("--results", default="data/results.jsonl")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--probe", action="store_true", help="just check the live feed answers")
    ap.add_argument("--smoke", type=int, metavar="SECONDS",
                    help="record N seconds from the live feed and report; writes nothing")
    a = ap.parse_args(argv)

    if not a.date:
        a.date = local_now().date().isoformat()

    if a.smoke:
        # Proves the runner can actually pull segments, not just reach a URL that
        # answers 200 — an F5 challenge page also answers 200.
        out = os.path.join(a.outdir, "smoke.ts")
        ok, detail = capture(out, a.smoke, attempts=2, min_ratio=0.5)
        print("smoke: ok=%s %s" % (ok, detail))
        if os.path.exists(out):
            print("smoke file: %.1f MB, %.0fs" % (os.path.getsize(out) / 1e6, duration(out)))
        return 0 if ok else 1

    if a.probe:
        status = rtp.live_head()
        print("live feed http status: %s" % status)
        slot = epg.slot(a.date)
        print("epg slot: %s" % (slot or "no Preco Certo scheduled"))
        return 0 if status == "200" else 1

    row, code = run(a.date, "capture" if a.mode == "capture" else "backfill", a.outdir, a.results)
    print(json.dumps(row, ensure_ascii=False, indent=2) if a.json else row)
    return code


if __name__ == "__main__":
    sys.exit(main())
