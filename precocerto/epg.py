"""Schedule lookup, used only to classify a result after the fact.

Never used to decide whether to record: that decision must not depend on a
third-party scrape. Its only job is to tell "the show was not on" apart from
"we failed to capture it" — one is normal, the other is a hole.
"""
import gzip
import re
import subprocess

FEEDS = [
    "https://epgshare01.online/epgshare01/epg_ripper_PT1.xml.gz",
]
CHANNEL = "RTP.1.HD.pt"
TITLE = re.compile(r"pre[çc]o certo", re.I)


def _programmes(date_iso):
    day = date_iso.replace("-", "")
    for feed in FEEDS:
        p = subprocess.run(["curl", "-sL", "-m", "90", feed], capture_output=True)
        if not p.stdout:
            continue
        try:
            xml = gzip.decompress(p.stdout).decode("utf-8", "replace")
        except Exception:
            continue
        out = []
        for m in re.finditer(
                r'<programme start="(\d{14})[^"]*" stop="(\d{14})[^"]*" channel="%s">(.*?)</programme>'
                % re.escape(CHANNEL), xml, re.S):
            start, stop, body = m.group(1), m.group(2), m.group(3)
            if not start.startswith(day):
                continue
            t = re.search(r"<title[^>]*>([^<]*)</title>", body)
            out.append({"start": start, "stop": stop, "title": t.group(1) if t else ""})
        return out
    return []


def slot(date_iso):
    """The show's scheduled slot for a date: {start, stop} in UTC, or None."""
    for prog in _programmes(date_iso):
        if TITLE.search(prog["title"]):
            return prog
    return None


def was_scheduled(date_iso):
    return slot(date_iso) is not None


def covers(date_iso):
    """True when the feed actually holds that day, so 'not listed' means something."""
    return bool(_programmes(date_iso))
