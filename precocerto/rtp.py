"""Talking to RTP: the live channel, and the on-demand episodes.

The on-demand path that the player uses is DRM (SAMPLE-AES); the same asset is
also published unencrypted under /hls/ instead of /drm-fps/. The live channel
needs no auth at all — just a browser User-Agent.
"""
import base64
import re
import urllib.parse

from .frames import run
from .http import UA, fetch_html

LIVE_MASTER = "https://streaming-live.rtp.pt/liverepeater/rtp1HD.smil/playlist.m3u8"
PLAY = "https://www.rtp.pt/play/%s/o-preco-certo"

SEASONS = ["p17275", "p15334"]


def _b64_assets(html):
    out = []
    for m in re.finditer(r'atob\( decodeURIComponent\(\[((?:"[^"]+",?)+)\]', html):
        blob = urllib.parse.unquote("".join(re.findall(r'"([^"]+)"', m.group(1))))
        blob += "=" * (-len(blob) % 4)
        try:
            out.append(base64.b64decode(blob).decode("utf-8", "replace"))
        except Exception:
            continue
    return out


def undrm(url):
    """Same asset, DRM-free path."""
    return (url.replace("/drm-fps/", "/hls/")
               .replace(",/h264", ",%2Fh264")
               .replace(",.urlset", ",%2Eurlset"))


def vod_hls(episode_url):
    """DRM-free HLS for one episode.

    Some pages also carry a stale player for an old season (p1525) above the
    real one, so the asset has to match this episode's programme id; taking the
    first match hands back a 2021 clip that no longer resolves.
    """
    html, _ = fetch_html(episode_url)
    pid = re.search(r"/play/(p\d+)/", episode_url)
    pid = pid.group(1) if pid else None
    assets = [a for a in _b64_assets(html)
              if "/drm-fps/" in a and a.endswith("master.m3u8")]
    if pid:
        mine = [a for a in assets if "/%s/" % pid in a]
        if mine:
            return undrm(mine[-1])
    return undrm(assets[-1]) if assets else None


MONTHS = {"jan": 1, "fev": 2, "mar": 3, "abr": 4, "mai": 5, "jun": 6,
          "jul": 7, "ago": 8, "set": 9, "out": 10, "nov": 11, "dez": 12}


def parse_pt_date(text):
    """'18 nov 2026' -> '2026-11-18'."""
    m = re.search(r"(\d{1,2})\s+([a-zç]{3})[a-zç]*\.?\s+(\d{4})", (text or "").lower())
    if not m:
        return None
    day, mon, year = int(m.group(1)), MONTHS.get(m.group(2)), int(m.group(3))
    if not mon:
        return None
    return "%04d-%02d-%02d" % (year, mon, day)


PART_LINK = re.compile(
    r'<a href="(/play/p\d+/e\d+/[a-z-]+/(\d+))"[^>]*title="Parte (\d+)')


def base_url(episode_url):
    """Strip a part id, so /.../1492440 and /... both mean the episode."""
    return re.sub(r"/\d+$", "", episode_url)


def parts(episode_url):
    """[(n, url)] for a split episode.

    RTP Play sometimes publishes a show as PARTE 1/PARTE 2. The listing only
    links part 1, and part 1 alone is a third of the broadcast — reading it is
    what made a normal episode look like a truncated upload. Part 1 is the page
    itself (rendered as a span, not a link), later parts are links.
    """
    base = base_url(episode_url)
    html, _ = fetch_html(base)
    found = [(int(n), "https://www.rtp.pt" + href)
             for href, _mid, n in PART_LINK.findall(html)]
    return sorted({1: base, **{n: u for n, u in found}}.items())


def episode_date(episode_url):
    html, how = fetch_html(episode_url)
    m = re.search(r"<title>O Preço Certo de ([^<]+) - RTP Play", html)
    return parse_pt_date(m.group(1)) if m else None


def list_episodes(season=None, debug=False):
    """Episode URLs currently offered on RTP Play, newest first.

    Defaults to sweeping every season in SEASONS because RTP1 occasionally
    broadcasts reruns from an earlier season, which RTP Play files under that
    season's programme id.
    """
    seasons = [season] if season else SEASONS
    seen, out = set(), []
    for s in seasons:
        html, how = fetch_html(PLAY % s)
        html = html or ""
        if debug or not re.search(r"/play/%s/e\d+" % s, html):
            head = html[:400].replace("\n", " ")
            print("  [rtp] %s -> %d bytes, tail=%s, head=%s" % (
                PLAY % s, len(html), html[-4:].strip(), head), flush=True)
        for eid in re.findall(r"/play/%s/(e\d+)/o-preco-certo" % s, html):
            if eid not in seen:
                seen.add(eid)
                out.append(("https://www.rtp.pt/play/%s/%s/o-preco-certo" % (s, eid), eid))
    return out


def live_head():
    """Cheap probe: does the live feed answer at all from this host?"""
    p = run(["curl", "-s", "-m", "25", "-A", UA, "-H", "Referer: https://www.rtp.pt/",
             "-o", "/dev/null", "-w", "%{http_code}", LIVE_MASTER])
    return p.stdout.strip()
