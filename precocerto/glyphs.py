"""Fixed-font digit templates and connected-component segmentation.

RTP1 renders both the full-screen reveal graphic and the stage LED wall in the
same ultra-condensed display font. Tesseract 5's LSTM systematically misreads
this face (`500` -> `300`, `25.500` -> `25.900`, `21.770` -> `21.710`), whereas
each digit is a clean isolated connected component in the red channel and
matches its 12x20 binary mask directly.
"""
import re

GLYPH_W = 12
GLYPH_H = 20
GLYPH_BITS = GLYPH_W * GLYPH_H

# 12x20 binary prototypes derived from the broadcast reveal frames.
# Each digit is human-auditable here and compiled to a 240-bit integer below.
_ART = {
    "0": (
        "...######...",
        ".##########.",
        ".##########.",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        ".##########.",
        ".##########.",
        "...######...",
    ),
    "1": (
        ".......#####",
        ".....#######",
        "...#########",
        "############",
        "############",
        "...#########",
        ".....#######",
        ".....#######",
        ".....#######",
        ".....#######",
        ".....#######",
        ".....#######",
        ".....#######",
        ".....#######",
        ".....#######",
        ".....#######",
        ".....#######",
        ".....#######",
        ".....#######",
        ".....#######",
    ),
    "2": (
        "...######...",
        ".#########..",
        ".##########.",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "......######",
        "......#####.",
        ".....######.",
        "....######..",
        "....#####...",
        "...######...",
        "..######....",
        "..#####.....",
        ".######.....",
        "######......",
        "############",
        "############",
        "############",
    ),
    "3": (
        "..#######...",
        ".##########.",
        "###########.",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        ".......#####",
        "......#####.",
        "....######..",
        "....#######.",
        "....########",
        ".......#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "###########.",
        ".##########.",
        "...######...",
    ),
    "4": (
        "....#######.",
        "....#######.",
        "...########.",
        "...########.",
        "...########.",
        "..#########.",
        "..###.#####.",
        "..###.#####.",
        ".####.#####.",
        ".####.#####.",
        ".###..#####.",
        ".###..#####.",
        "####..#####.",
        "############",
        "############",
        "############",
        "############",
        "......#####.",
        "......#####.",
        "......#####.",
    ),
    "5": (
        "###########.",
        "###########.",
        "###########.",
        "#####.......",
        "#####.......",
        "#####.####..",
        "###########.",
        "############",
        "#####..#####",
        "#####..#####",
        ".......#####",
        ".......#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        ".###########",
        ".##########.",
        "...######...",
    ),
    "6": (
        "...######...",
        ".##########.",
        ".##########.",
        "#####..#####",
        "#####..#####",
        "#####.......",
        "#####.......",
        "###########.",
        "###########.",
        "############",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        ".###########",
        ".##########.",
        "...######...",
    ),
    "7": (
        "############",
        "############",
        "############",
        "############",
        "......######",
        "......######",
        ".....######.",
        ".....######.",
        ".....######.",
        ".....######.",
        "....######..",
        "....######..",
        "....######..",
        "....######..",
        "...######...",
        "...######...",
        "...######...",
        "..#######...",
        "..######....",
        "..######....",
    ),
    "8": (
        "...######...",
        ".##########.",
        ".##########.",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        ".####..####.",
        "..########..",
        ".##########.",
        "############",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        ".###########",
        ".##########.",
        "...######...",
    ),
    "9": (
        "...######...",
        ".##########.",
        ".##########.",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "#####..#####",
        "############",
        ".###########",
        ".###########",
        ".......#####",
        ".......#####",
        "#####..#####",
        "#####..#####",
        ".##########.",
        ".##########.",
        "...######...",
    ),
}


def _pack(rows):
    bits = 0
    for row in rows:
        for ch in row:
            bits = (bits << 1) | (1 if ch == "#" else 0)
    return bits


TEMPLATES = {digit: _pack(rows) for digit, rows in _ART.items()}


def find_components(buf, w, h, thresh=145):
    """4-connected bright blobs in an 8-bit grayscale buffer -> [(x, y, bw, bh)].

    Scans horizontal runs in C via regex and unions overlapping intervals across
    adjacent scanlines, avoiding a Python loop over dark background pixels.
    """
    if not buf or w <= 0 or h <= 0:
        return []
    pat = re.compile(b"[%c-\xff]+" % max(1, min(255, int(thresh))))
    parent = []
    bounds = []

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra == rb:
            return ra
        parent[rb] = ra
        ba, bb = bounds[ra], bounds[rb]
        if bb[0] < ba[0]:
            ba[0] = bb[0]
        if bb[1] < ba[1]:
            ba[1] = bb[1]
        if bb[2] > ba[2]:
            ba[2] = bb[2]
        if bb[3] > ba[3]:
            ba[3] = bb[3]
        return ra

    prev_runs = []
    for y in range(h):
        row = buf[y * w : (y + 1) * w]
        cur_runs = []
        pi = 0
        plen = len(prev_runs)
        for m in pat.finditer(row):
            x0, x1 = m.start(), m.end()
            while pi < plen and prev_runs[pi][1] <= x0:
                pi += 1
            lbl = None
            j = pi
            while j < plen and prev_runs[j][0] < x1:
                if lbl is None:
                    lbl = find(prev_runs[j][2])
                    b = bounds[lbl]
                    if x0 < b[0]:
                        b[0] = x0
                    if x1 - 1 > b[2]:
                        b[2] = x1 - 1
                    b[3] = y
                else:
                    lbl = union(lbl, prev_runs[j][2])
                j += 1
            if lbl is None:
                lbl = len(parent)
                parent.append(lbl)
                bounds.append([x0, y, x1 - 1, y])
            cur_runs.append((x0, x1, lbl))
            if j > pi:
                pi = j - 1
        prev_runs = cur_runs

    return [(b[0], b[1], b[2] - b[0] + 1, b[3] - b[1] + 1)
            for i, b in enumerate(bounds) if parent[i] == i]


def sample_bits(buf, w, box, thresh=145):
    """Resample a bounding box (x, y, bw, bh) onto the 12x20 binary grid."""
    x0, y0, bw, bh = box
    bits = 0
    for gy in range(GLYPH_H):
        iy = min(y0 + bh - 1, int(y0 + (gy + 0.5) * bh / GLYPH_H))
        row = iy * w
        for gx in range(GLYPH_W):
            ix = min(x0 + bw - 1, int(x0 + (gx + 0.5) * bw / GLYPH_W))
            bits = (bits << 1) | (1 if buf[row + ix] >= thresh else 0)
    return bits


def match(bits):
    """Best-matching digit -> (digit, similarity, margin_over_runner_up)."""
    best_d = None
    best_s = -1.0
    second_s = -1.0
    for digit, proto in TEMPLATES.items():
        sim = 1.0 - (bits ^ proto).bit_count() / GLYPH_BITS
        if sim > best_s:
            second_s = best_s
            best_s = sim
            best_d = digit
        elif sim > second_s:
            second_s = sim
    return best_d, best_s, best_s - second_s
