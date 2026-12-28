"""Video -> one result row.

    python -m precocerto.analyze --video capture.ts --date 2026-12-01
"""
import argparse
import json
import os
import shutil
import sys

from .frames import FFMPEG, duration, extract_frames, iter_rgb, probe_size
from .reader import group_runs, read_frame, solve

SAMPLE_W, SAMPLE_H = 192, 108


def graphic_score(buf, w, h, step=2):
    """How much this frame looks like a result graphic (0..3), crudely.

    Only ever used to decide which frames are worth reading: a flat blue
    field on the right, a good number of saturated red pixels (the arrows), and
    some pure white (the digits).
    """
    blue = red = white = total = 0
    for y in range(int(h * 0.08), int(h * 0.92), step):
        row = y * w * 3
        for x in range(int(w * 0.45), w, step):
            i = row + x * 3
            r, g, b = buf[i], buf[i + 1], buf[i + 2]
            total += 1
            if b > 55 and b > r + 22 and r < 115:
                blue += 1
            elif r > 125 and g < 95 and b < 115:
                red += 1
            elif r > 200 and g > 200 and b > 200:
                white += 1
    if not total:
        return 0
    blue_f, red_f, white_f = blue / total, red / total, white / total
    return int(blue_f > 0.30) + int(red_f > 0.008) + int(white_f > 0.006)


def find_candidates(path, step=2.0, min_score=3, window=None):
    """Timestamps whose right panel looks like a result graphic.

    `window=(start, dur)` restricts the scan: the reveal sits minutes before the
    end of the show, so when the schedule is known there is no reason to look at
    the other two hours of the recording.
    """
    hits = []
    start, dur = window if window else (None, None)
    for _, t, buf in iter_rgb(path, fps=1.0 / step, width=SAMPLE_W, height=SAMPLE_H,
                              start=start, dur=dur, keyframes=True):
        if graphic_score(buf, SAMPLE_W, SAMPLE_H) >= min_score:
            hits.append(t)
    return hits


def select_runs(runs, max_runs=3, tail_runs=3):
    """Pick candidate runs to examine: the longest plus the last few.

    Length alone is usually enough because the reveal is held for several
    seconds (and often merges with nearby hits), but a short late reveal can
    rank below longer studio/LED-wall stretches — on 2026-12-25 the 2s reveal
    run was third from the end and ranked 6th of 7 by duration. Keeping the
    last few runs bounded alongside the longest catches that case without
    scanning every candidate.
    """
    if not runs:
        return []
    ranked = sorted(range(len(runs)), key=lambda i: runs[i][1] - runs[i][0],
                    reverse=True)
    chosen = ranked[:max_runs]
    for i in range(max(0, len(runs) - tail_runs), len(runs)):
        if i not in chosen:
            chosen.append(i)
    return [runs[i] for i in chosen]


def observe(path, runs, workdir, size=None, coarse_fps=1, fine_fps=4,
            lookback=110, max_runs=3, tail_runs=3, budget=120, refine_span=4.0):
    """Read the reveal graphics — coarse first, then dense around what it found.

    Two graphics matter: the reveal (VALOR/APOSTA/third) and, a minute or two
    earlier, the stage LED wall carrying the margin. A coarse pass over a run
    reads one frame per second; only the seconds that already yield a row of
    numbers are worth dense frames.
    """
    observations, trusted, traces = [], [], []
    seen = set()
    runs = select_runs(runs, max_runs=max_runs, tail_runs=tail_runs)

    def read(paths, dense):
        got = []
        for fr in paths:
            if fr in seen:
                continue
            seen.add(fr)
            rows = read_frame(fr, size=size)
            if len(rows) < 2:
                continue
            values = [(r["value"], r.get("conf", 10.0)) for r in rows]
            observations.append(values)
            traces.append({"values": [v for v, _ in values], "frame": fr})
            if dense:
                trusted.append(values)
            got.append(fr)
        return got

    for i, (t0, t1) in enumerate(runs):
        span = min(max(t1 - t0, 4), budget)
        coarse = extract_frames(path, max(0, t0 - 1), span + 2, coarse_fps,
                                os.path.join(workdir, "coarse%d" % i))
        hits = read(coarse[:budget + 2], dense=False)
        if not hits:
            continue
        # dense pass only around the coarse frames that actually read numbers
        for h_i, fr in enumerate(coarse[:budget + 2]):
            if fr not in hits:
                continue
            t_hit = max(0, t0 - 1) + h_i / float(coarse_fps)
            fine = extract_frames(path, max(0, t_hit - refine_span), refine_span * 2,
                                  fine_fps, os.path.join(workdir, "fine%d_%d" % (i, h_i)))
            read(fine, dense=True)

    if not trusted:
        trusted = observations

    # The margin lives on the LED wall just before the reveal, so a run-up pass
    # is only worth it when the reveal did not already carry the margin itself.
    if runs and not any(len(o) >= 3 for o in trusted):
        t0 = min(r[0] for r in runs)
        pre = extract_frames(path, max(0, t0 - lookback), lookback, 1,
                             os.path.join(workdir, "pre"))
        read(pre[:40], dense=True)
    return observations, trusted, traces


def save_evidence(frame, out_path, keep=0.40):
    """Crop the result panel out of a frame and keep it.

    Cropping from 40% of the width drops the contestant inset, so what is stored
    is the graphic — the labels and the three numbers — and not a face. This is
    the artefact a human (or a model, later) checks a row against.
    """
    from .frames import run
    w, h = probe_size(frame)
    x = int(w * keep)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    run([FFMPEG, "-hide_banner", "-loglevel", "error", "-i", frame,
         "-vf", "crop=%d:%d:%d:0" % (w - x, h, x), "-q:v", "4", "-y", out_path])
    return out_path


def _evidence_frame(traces, result):
    """The frame to keep: the one that produced the values we actually wrote."""
    want = [result.get("total"), result.get("guess")]
    for t in traces:
        if len(t["values"]) >= 3 and t["values"][:2] == want:
            return t["frame"]
    for t in reversed(traces):
        if len(t["values"]) >= 3:
            return t["frame"]
    return traces[-1]["frame"] if traces else None


def analyze(path, workdir=None, keep_evidence=None, window=None):
    own = workdir is None
    if own:
        import tempfile
        workdir = tempfile.mkdtemp(prefix="precocerto-")   # never shared between runs
    os.makedirs(workdir, exist_ok=True)
    try:
        hits = find_candidates(path, window=window)
        if not hits and window:
            hits = find_candidates(path)          # schedule was wrong; look everywhere
        if not hits:
            return {"status": "no_graphic", "duration": duration(path), "candidates": 0}
        runs = group_runs(hits)
        observations, trusted, traces = observe(path, runs, workdir,
                                                 size=probe_size(path))
        result = solve(observations)
        result["candidates"] = len(runs)
        result["runs"] = runs[:12]
        result["traces"] = traces[:12]
        if keep_evidence:
            frame = _evidence_frame(traces, result)
            if frame:
                result["evidence"] = save_evidence(frame, keep_evidence)
        dur = duration(path)
        result["duration"] = dur
        # Say *why* a row is empty, in terms of what was actually analysed. This
        # only ever sees a tail clip, so it must not claim the source was short.
        if result.get("status") in ("no_graphic", "no_reveal"):
            result["detail"] = "no readable reveal in %.0fs analysed" % (dur or 0)
        return result
    finally:
        if own:
            shutil.rmtree(workdir, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--date")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    res = analyze(args.video)
    if args.date:
        res["date"] = args.date
    if args.json:
        print(json.dumps(res, ensure_ascii=False))
    else:
        for k in ("date", "status", "total", "guess", "margin", "difference",
                  "won", "frames", "support", "candidates"):
            if k in res:
                print("%-10s %s" % (k, res[k]))
    return 0 if res.get("status") in ("ok",) else 1


if __name__ == "__main__":
    sys.exit(main())
