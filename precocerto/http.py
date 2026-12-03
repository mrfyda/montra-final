"""HTTP access to RTP's site and streams.

The stream CDN is open; `www.rtp.pt` sits behind an F5 JS challenge that
datacenter IPs trip — a runner gets a 3 KB challenge page instead of the
programme listing, and browser-shaped headers do not change that. curl is tried
first (fast, and what works from a residential IP); a headless Chromium is the
fallback, because the challenge exists to be solved by a browser.

Playwright is optional and lazily imported: the nightly capture never needs it.
"""
import re

from .frames import run

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:93.0) "
      "Gecko/20100101 Firefox/93.0")

HEADERS = [
    "-H", "Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "-H", "Accept-Language: pt-PT,pt;q=0.9,en;q=0.7",
    "-H", "Sec-Fetch-Dest: document",
    "-H", "Sec-Fetch-Mode: navigate",
    "-H", "Sec-Fetch-Site: none",
    "-H", "Upgrade-Insecure-Requests: 1",
]

CHALLENGE = re.compile(r"_fs-ch-|fs-challenge|window\.location\.reload", re.I)


def looks_blocked(html):
    return bool(html) and len(html) < 20000 and bool(CHALLENGE.search(html))


def curl_html(url, timeout=40):
    return run(["curl", "-sL", "-m", str(timeout), "-A", UA, "--compressed"]
               + HEADERS + [url]).stdout or ""


def browser_html(url, timeout=60000, settle=5000):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return ""
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(args=["--no-sandbox"])
            page = browser.new_page(user_agent=UA, locale="pt-PT")
            page.goto(url, wait_until="domcontentloaded", timeout=timeout)
            page.wait_for_timeout(settle)          # let the challenge script run
            html = page.content()
            browser.close()
            return html
    except Exception as exc:                        # noqa: BLE001
        print("  [http] chromium %s -> %s" % (url, exc), flush=True)
        return ""


def fetch_html(url, allow_browser=True):
    html = curl_html(url)
    if html and not looks_blocked(html):
        return html, "curl"
    if not allow_browser:
        return html, "blocked"
    print("  [http] curl got %d bytes of challenge page; using chromium"
          % len(html), flush=True)
    alt = browser_html(url)
    return (alt or html), ("chromium" if alt and not looks_blocked(alt) else "blocked")
