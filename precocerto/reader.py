"""Read the montra-final reveal off the broadcast.

Two graphics carry the numbers, in two different layouts:

    VALOR      21.570        <- reveal, full-screen panel
    APOSTA     20.000
    DIFERENCA   1.570        <- third row is DIFERENCA here, MARGEM elsewhere

    APOSTA     16.000        <- pre-reveal, on the stage LED wall
    MARGEM      2.000

The panel's horizontal position moves between layouts, so nothing is hard-coded:
the red arrow shapes are the anchor, and the numbers always sit to the right of
them. Rows are read top-to-bottom; the meaning of the third row is resolved by
arithmetic (|VALOR-APOSTA| == third -> it is the difference) rather than by
reading the label, which is far too small to trust.
"""
import collections
import re

from . import glyphs
from .frames import plane_gray

def parse_amount(text):
    """'21.570' -> 21570, '21570' -> 21570, '21:35' -> None.

    The thousands dot is not required because the glyph reader emits digits
    only; whole-string validation still rejects stray labels like 'Hoje 21:35'.
    """
    raw = (text or "").strip()
    if not raw or re.search(r"[^\d.\s]", raw):
        return None
    digits = re.sub(r"\D", "", raw)
    if not 3 <= len(digits) <= 6:
        return None
    value = int(digits)
    # The margin can be as small as 500, so three digits must parse. Everything
    # else that is too small to be a price is filtered by size and position.
    return value if 100 <= value <= 500000 else None


def panel_signature(buf, w, h, step=3):
    """Fractions of dark-blue / red / white pixels in the right-hand panel."""
    blue = red = white = total = 0
    x0, x1 = int(w * 0.50), w
    y0, y1 = int(h * 0.10), int(h * 0.90)
    for y in range(y0, y1, step):
        row = y * w * 3
        for x in range(x0, x1, step):
            i = row + x * 3
            r, g, b = buf[i], buf[i + 1], buf[i + 2]
            total += 1
            if b > 60 and b > r + 25 and r < 110:
                blue += 1
            elif r > 130 and g < 90 and b < 110:
                red += 1
            elif r > 200 and g > 200 and b > 200:
                white += 1
    if not total:
        return dict(blue=0.0, red=0.0, white=0.0)
    return dict(blue=blue / total, red=red / total, white=white / total)


def looks_like_graphic(sig):
    return sig["blue"] > 0.30 and sig["red"] > 0.010 and sig["white"] > 0.004


def find_candidates(path, step=2.0, width=160, height=90):
    """Timestamps (in seconds) where the reveal panel is on screen."""
    from .frames import iter_rgb

    hits = []
    for _, t, buf in iter_rgb(path, fps=1.0 / step, width=width, height=height):
        if looks_like_graphic(panel_signature(buf, width, height, step=2)):
            hits.append(t)
    return hits


def group_runs(times, gap=8.0):
    runs = []
    for t in times:
        if runs and t - runs[-1][1] <= gap:
            runs[-1][1] = t
        else:
            runs.append([t, t])
    return [tuple(r) for r in runs]


def _read_plane(jpg, plane, size=None, min_height=38, min_conf=84.0,
                min_margin=0.02, thresh=145):
    """Read digit rows from one colour plane."""
    buf, width, height = plane_gray(jpg, plane, size=size)
    if not buf:
        return []
    min_h = max(20, int(min_height * height / 720.0))
    max_h = int(height * 0.25)

    # Segment across the full width so the red arrows are seen whole (w/h ~ 2.6)
    # and never sliced into digit-shaped tips at an artificial left margin.
    cands = []
    for x, y, bw, bh in glyphs.find_components(buf, width, height, thresh=thresh):
        if x < 0.30 * width or not (min_h <= bh <= max_h):
            continue
        if not (0.28 <= bw / bh <= 0.78):
            continue
        digit, sim, margin = glyphs.match(
            glyphs.sample_bits(buf, width, (x, y, bw, bh), thresh=thresh))
        cands.append({"x": x, "y": y, "w": bw, "h": bh, "digit": digit,
                      "conf": sim * 100.0, "ok": sim * 100.0 >= min_conf and margin >= min_margin})

    # Group digit-shaped boxes into horizontal baselines of matching height.
    groups = []
    for box in sorted(cands, key=lambda d: d["y"]):
        cy = box["y"] + box["h"] / 2.0
        for g in groups:
            if (abs(cy - g["centre"]) < g["h"] * 0.5
                    and min(box["h"], g["h"]) / max(box["h"], g["h"]) >= 0.75):
                g["boxes"].append(box)
                break
        else:
            groups.append({"centre": cy, "h": box["h"], "boxes": [box]})

    rows = []
    for g in groups:
        boxes = sorted(g["boxes"], key=lambda d: d["x"])
        clusters = [[boxes[0]]]
        for box in boxes[1:]:
            prev = clusters[-1][-1]
            gap = box["x"] - (prev["x"] + prev["w"])
            # Thousands-dot gap is ~0.3-0.5 * h; anything wider is a separate object.
            if gap <= g["h"] * 0.85:
                clusters[-1].append(box)
            else:
                clusters.append([box])

        best = None
        for cluster in clusters:
            if not (3 <= len(cluster) <= 6) or not all(b["ok"] for b in cluster):
                continue
            text = "".join(b["digit"] for b in cluster)
            value = parse_amount(text)
            if value is None:
                continue
            best = {"y": min(b["y"] for b in cluster), "value": value,
                    "text": text, "conf": min(b["conf"] for b in cluster)}
        if best is not None:
            rows.append(best)
    rows.sort(key=lambda r: r["y"])
    return rows


def read_frame(jpg, size=None, min_height=38, min_conf=84.0, min_margin=0.02,
               thresh=145):
    """One frame -> amounts found, ordered top to bottom.

    Segments 4-connected bright blobs in the red channel (which keeps white
    digits and the red DIFERENCA row bright against the dark-blue field) and
    matches each digit-shaped component against the broadcast font's 12x20
    masks. A cluster is only accepted if every component in it matches cleanly,
    so half-transition frames are dropped rather than truncated.

    Positive DIFERENCA digits are green, so a red pass that finds fewer than
    three rows falls back to the green plane. White MARGEM rows are bright in
    both planes and red negative DIFERENCA rows only in red, so existing
    layouts keep going through the red path unchanged.
    """
    kwargs = dict(size=size, min_height=min_height, min_conf=min_conf,
                  min_margin=min_margin, thresh=thresh)
    rows = _read_plane(jpg, "r", **kwargs)
    if len(rows) < 3:
        green = _read_plane(jpg, "g", **kwargs)
        if len(green) > len(rows):
            rows = green
    return rows


def _keys_in_order(rows):
    return [r["value"] for r in sorted(rows, key=lambda c: c["y"])]


def rows_to_observations(rows):
    return _keys_in_order(rows)


def observations_from_frames(frames):
    """frames: [(values, verified_flags)] -> (observations, verified_observations)."""
    obs, ver = [], []
    for values, flags in frames:
        obs.append(values)
        if all(flags):
            ver.append(values)
    return obs, ver


def _prefer_scale(votes, guess):
    """Pick the OCR value, resolving factor-of-ten truncations against APOSTA.

    '31.800' gets read as '3180' often enough that it can outvote the truth. The
    montra total and the guess are always in the same order of magnitude, so
    when two candidates differ by exactly 10x, the one with as many digits as
    APOSTA is the real one.
    """
    cands = sorted(votes.items(), key=lambda kv: -kv[1])
    if not cands:
        return None
    best = cands[0][0]
    for v, _ in cands[1:]:
        if (v * 10 == best or best * 10 == v) and len(str(v)) == len(str(guess)):
            return v
    return best


def solve(observations):
    """Turn per-frame reads into one verdict.

    Two graphics feed this, and position alone does not identify a value's
    meaning across frames: the LED wall's top row is APOSTA, the reveal's top row
    is VALOR, and row 3 is sometimes the difference and sometimes the margin.

    What does identify it is arithmetic, so arithmetic decides and OCR only
    breaks ties:

      * APOSTA is corroborated everywhere (both graphics show it) — trusted.
      * MARGEM is corroborated across the LED-wall frames — trusted when present.
      * row3 either equals MARGEM (then it is the margin) or is the difference.
      * when row3 is the difference, VALOR = APOSTA +/- row3, so an OCR read of
        VALOR that matches neither is a misread and gets discarded.
    """
    def plausible_margin(guess, margin):
        """A tolerance bigger than the prize is not a tolerance.

        Relative, not absolute: observed margins run 500-2000 on prizes of
        8.000-30.000, so a third of the value is a generous ceiling, and a
        "margin" larger than the bet itself is a misread row rather than a rule.
        """
        return margin <= guess * 0.35

    def split(rows):
        """Accept [21570, ...] or [(21570, conf), ...]; weight votes by conf.

        Cleaner frames (full-screen reveal, crisp digits) score higher than
        blurry or angled frames, so vote weight matters as much as vote count.
        """
        out = []
        for r in rows:
            if isinstance(r, tuple):
                out.append((r[0], max(1.0, r[1])))
            else:
                out.append((r, 10.0))
        return out

    guess_votes = collections.Counter()
    total_votes = collections.Counter()
    third_votes = collections.Counter()
    led_votes = collections.Counter()
    counts = collections.Counter()

    for rows in observations:
        vals = split(rows)
        if len(vals) >= 3:
            total_votes[vals[0][0]] += vals[0][1]
            guess_votes[vals[1][0]] += vals[1][1]
            third_votes[vals[2][0]] += vals[2][1]
            counts[vals[2][0]] += 1
        elif len(vals) == 2:
            (a, aw), (m, mw) = vals
            if plausible_margin(a, m):
                guess_votes[a] += aw
                led_votes[m] += mw
            else:
                # Not a margin: this is a three-row reveal whose bottom row did
                # not parse. Reading it as APOSTA/MARGEM is how 26 Nov turned
                # 22.500 against 20.840 into a fake exact hit.
                total_votes[a] += aw
                guess_votes[m] += mw

    out = {"frames": len(observations)}
    if not guess_votes:
        return dict(out, status="no_reveal", detail="nothing readable")

    guess, guess_n = guess_votes.most_common(1)[0]
    out["guess"] = guess

    if not third_votes:
        margin = led_votes.most_common(1)[0][0] if led_votes else None
        out.update(margin=margin, margin_source="led_wall" if margin else None,
                   status="no_total", detail="reveal never appeared")
        return out

    third, third_n = third_votes.most_common(1)[0]
    margin = led_votes.most_common(1)[0][0] if led_votes else None
    margin_n = led_votes.most_common(1)[0][1] if led_votes else 0

    if margin is not None and third == margin:
        # row 3 is the margin; the difference must come from the numbers
        total = _prefer_scale(total_votes, guess)
        source = "reveal+led_wall"      # both graphics carried the margin
    else:
        # row 3 is the difference: VALOR = APOSTA +/- row3, so an OCR read that
        # matches neither option is a misread and is discarded
        options = [guess + third, guess - third]
        best_n, total = max((total_votes.get(v, 0), v) for v in options)
        if best_n == 0:
            total = _prefer_scale(total_votes, guess)
        source = "led_wall" if margin is not None else None

    if total is None:
        out.update(status="no_total", margin=margin, difference=third)
        return out

    diff = abs(total - guess)
    if margin is None and third != diff:
        margin, source = third, "reveal"       # row 3 was the margin after all
        diff = abs(total - guess)

    out.update(total=total, difference=diff, margin=margin, margin_source=source,
               votes={"total": total_votes.get(total, 0), "guess": guess_n,
                      "third": third_n, "margin": margin_n})

    if margin is None:
        out["status"] = "no_margin"
        return out

    # The margin forgives an undershoot only. A guess above the price is a loss
    # however close it lands: 2026-12-01 guessed 20.000 against 19.270 — 730 over
    # a 2.000 margin — and that night was lost, not won.
    out["won"] = guess <= total and diff <= margin
    corroborated = (guess_n >= 10 and third_n >= 5 and margin_n >= 5
                    and total_votes.get(total, 0) >= 5)
    out["status"] = "ok" if corroborated else "low_confidence"
    if margin == diff:
        # An exact hit: row 3 could be either the margin or the difference, but
        # the verdict is the same either way (difference <= margin).
        out["detail"] = "exact hit: margin equals difference"
    return out
