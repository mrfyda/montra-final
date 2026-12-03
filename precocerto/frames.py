"""ffmpeg plumbing. No image libraries — everything goes through ffmpeg pipes."""
import os
import shutil
import subprocess
import tempfile

FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = shutil.which("ffprobe") or "ffprobe"
TESSERACT = shutil.which("tesseract") or "tesseract"


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", **kw)


def duration(path):
    p = run([FFPROBE, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", path])
    try:
        return float(p.stdout.strip())
    except ValueError:
        return 0.0


def iter_rgb(path, fps, width, height, start=None, dur=None, keyframes=False):
    """Yield (index, seconds_into_clip, bytes) of scaled rgb24 frames.

    keyframes=True decodes only I-frames: the scan is looking for a graphic that
    is on screen for seconds, so 1-2 samples per second is plenty and the rest of
    the decode is waste.
    """
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error"]
    if keyframes:
        cmd += ["-skip_frame", "nokey"]
    if start is not None:
        cmd += ["-ss", str(start)]
    cmd += ["-i", path]
    if dur is not None:
        cmd += ["-t", str(dur)]
    cmd += ["-vf", "fps=%s,scale=%d:%d" % (fps, width, height),
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    size = width * height * 3
    i = 0
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            yield i, (start or 0) + i / float(fps), buf
            i += 1
    finally:
        proc.stdout.close()
        proc.kill()
        proc.wait()


def raw_rgb(path, t):
    """Single full-resolution frame at timestamp t -> (bytes, w, h)."""
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error"]
    if t:
        cmd += ["-ss", str(t)]          # -ss 0 breaks single-image inputs
    cmd += ["-i", path, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    p = subprocess.run(cmd, capture_output=True)
    if not p.stdout:
        return None, 0, 0
    w, h = probe_size(path)
    return p.stdout[:w * h * 3], w, h


def probe_size(path):
    p = run([FFPROBE, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height", "-of", "csv=p=0", path])
    try:
        w, h = p.stdout.strip().split(",")[:2]
        return int(w), int(h)
    except Exception:
        return 1280, 720


def extract_frames(path, start, dur, fps, outdir):
    """Write PNG frames for a slice; returns sorted list of paths.

    PNG, not JPEG: the digits are read at native scale, and JPEG ringing at the
    glyph edges is exactly what turns 7 into 1.
    """
    if os.path.isdir(outdir):
        for stale in os.listdir(outdir):
            if stale.endswith((".jpg", ".png")):
                os.remove(os.path.join(outdir, stale))
    os.makedirs(outdir, exist_ok=True)
    pattern = os.path.join(outdir, "f_%04d.png")
    run([FFMPEG, "-hide_banner", "-loglevel", "error", "-ss", str(start), "-i", path,
         "-t", str(dur), "-vf", "fps=%s" % fps, "-y", pattern])
    return sorted(os.path.join(outdir, n) for n in os.listdir(outdir) if n.endswith(".png"))


def plane_png_bytes(src, crop, plane):
    """Crop a rectangle and extract one colour plane, as PNG bytes.

    plane 'r' keeps white text *and* red text bright against a dark blue field,
    so one image serves the VALOR/APOSTA rows and the red DIFERENCA row alike.
    Returned as bytes so nothing touches the filesystem.
    """
    x, y, w, h = [int(v) for v in crop]
    vf = "crop=%d:%d:%d:%d,format=gbrp,extractplanes=%s" % (w, h, x, y, plane)
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error"]
    if src.lower().endswith((".jpg", ".jpeg", ".png")):
        cmd += ["-i", src]
    else:
        cmd += ["-i", src]
    cmd += ["-vf", vf, "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"]
    return subprocess.run(cmd, capture_output=True).stdout


def crop_scale_png_bytes(src, box, plane="r", scale=2):
    """Tight crop of one box, upscaled with nearest neighbour.

    Nearest neighbour (not interpolation) is what re-renders the digits as clean
    blocks at 2x, which is what stops 5 -> 1 and 7 -> 1 confusions.
    """
    x, y, w, h = [int(v) for v in box]
    vf = "crop=%d:%d:%d:%d,format=gbrp,extractplanes=%s,scale=iw*%d:ih*%d:flags=neighbor" % (
        w, h, x, y, plane, scale, scale)
    return subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-i", src,
                           "-vf", vf, "-frames:v", "1", "-f", "image2pipe",
                           "-vcodec", "png", "-"], capture_output=True).stdout


def ocr_tsv_bytes(png, psm=11, lang="eng"):
    """OCR returning word boxes: [(text, x, y, w, h, conf)]."""
    cmd = [TESSERACT, "stdin", "stdout", "-l", lang, "--psm", str(psm), "tsv"]
    p = subprocess.run(cmd, input=png, capture_output=True)
    out = []
    for line in p.stdout.decode("utf-8", "replace").splitlines()[1:]:
        f = line.split("\t")
        if len(f) < 12 or not f[11].strip():
            continue
        try:
            out.append((f[11].strip(), int(f[6]), int(f[7]), int(f[8]), int(f[9]), float(f[10])))
        except ValueError:
            continue
    return out


def png_from_plane(src, plane="r", scale=None):
    """Whole frame as one colour plane, PNG bytes."""
    vf = "format=gbrp,extractplanes=%s" % plane
    if scale:
        vf = "scale=%d:-1,%s" % (scale, vf)
    return subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-i", src,
                           "-vf", vf, "-frames:v", "1", "-f", "image2pipe",
                           "-vcodec", "png", "-"], capture_output=True).stdout


def ocr_png_bytes(png, psm=6, lang="eng", whitelist=None):
    """OCR straight from stdin — avoids OCR engines that choke on long paths."""
    cmd = [TESSERACT, "stdin", "stdout", "-l", lang, "--psm", str(psm)]
    if whitelist:
        cmd += ["-c", "tessedit_char_whitelist=" + whitelist]
    p = subprocess.run(cmd, input=png, capture_output=True)
    return p.stdout.decode("utf-8", "replace")


def tmpdir():
    return tempfile.mkdtemp(prefix="precocerto-")
