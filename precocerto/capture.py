"""Record the broadcast. Dumb on purpose: no analysis, no cleverness.

If this does not run, the day is unrecoverable — RTP publishes no DVR backlog
and its on-demand uploads are sometimes truncated. So: record the whole window,
verify something plausible landed, and let the analysis stage worry later.
"""
import os
import subprocess
import time

from .frames import FFMPEG, duration
from .rtp import LIVE_MASTER, UA


def capture(out_path, seconds, attempts=3, min_ratio=0.55):
    """Record `seconds` of RTP1 to out_path. Returns (ok, detail)."""
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    best = 0.0
    detail = "not started"
    for attempt in range(1, attempts + 1):
        tmp = out_path + ".part"
        if os.path.exists(tmp):
            os.remove(tmp)
        cmd = [FFMPEG, "-hide_banner", "-loglevel", "error",
               "-user_agent", UA, "-headers", "Referer: https://www.rtp.pt/\r\n",
               "-reconnect", "1", "-reconnect_streamed", "1",
               "-reconnect_delay_max", "5",
               "-i", LIVE_MASTER, "-t", str(int(seconds)),
               "-map", "0:v:0?", "-map", "0:a:0?",
               "-c", "copy", "-f", "mpegts", "-y", tmp]
        proc = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
        got = duration(tmp) if os.path.exists(tmp) else 0.0
        detail = "attempt %d: %.0fs of %ds (rc=%d) %s" % (
            attempt, got, seconds, proc.returncode, (proc.stderr or "").strip()[:200])
        if got >= seconds * min_ratio:
            os.replace(tmp, out_path)
            return True, detail
        best = max(best, got)
        if os.path.exists(tmp):
            os.replace(tmp, out_path)      # keep the best partial for forensics
        time.sleep(min(30, 5 * attempt))
    return False, detail + " | best %.0fs" % best
