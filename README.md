# montra-final

Did the contestant win the montra final on *O Preço Certo* (RTP1, Mon–Sat)?

https://github.com/mrfyda/montra-final — browsable at
https://mrfyda.github.io/montra-final/

One row per broadcast day: the three numbers off the reveal graphic, and the
verdict derived from them.

```json
{"date":"2026-11-18","total":21570,"guess":20000,"margin":1000,"difference":1570,"won":false}
```

`total`, `guess`, `margin`, `difference` and `won` are the on-screen `VALOR`,
`APOSTA`, `MARGEM`, `DIFERENCA` and `acertou` — the fields are English, the
graphic keeps its own labels.

## Why it is built this way

**Holes are permanent.** RTP publishes no DVR backlog (`livetvhlsDVR` returns an
empty playlist), and the on-demand uploads are occasionally truncated — of the
eleven episodes on RTP Play for early November, two are 13- and 16-minute
fragments, and one full-length file ends before the reveal is shown. If a night
is not captured, that night is gone. So capture is unconditional, dumb, and
first; everything clever happens afterwards, from a file on disk.

**Capture and analysis are separate.** Analysis bugs become reruns, not data
loss.

**VOD is the repair path, not the primary.** Live gives 1280x720 at 2.54 Mbps on
the top variant — the same raster as on-demand. Live is primary because only
live is complete.

## How the reveal is read

Two graphics carry the numbers, in two layouts:

```
VALOR      21.570      reveal graphic        APOSTA   16.000   stage LED wall
APOSTA     20.000      (full-screen)         MARGEM    2.000   (in the run-up)
DIFERENCA   1.570      or MARGEM, depending on the episode
```

Nothing is hard-coded about the layout. Each frame's red channel — which makes
white digits *and* the red DIFERENCA row bright against the dark-blue field — is
segmented into 4-connected blobs; big, right-hand, digit-shaped components are
matched against the broadcast font's 12×20 binary masks and grouped into rows.
Positive DIFERENCA digits are green, so a red pass that finds fewer than three
rows falls back to the green plane (white MARGEM and red negative DIFERENCA
still go through the red path unchanged).
The meaning of the third row is then resolved by arithmetic: if it equals
`|VALOR − APOSTA|` it is the difference, otherwise it is the margin.

Every value has to be corroborated, and the numbers check each other:

- `VALOR − APOSTA` must equal the observed difference
- the margin must differ from the difference
- the `APOSTA` on the LED wall must equal the `APOSTA` in the reveal

Anything that fails a check is recorded as `low_confidence`, never silently
written as fact.

The margin is one-sided: it forgives an undershoot and nothing else.

```
won = guess <= total and difference <= margin
```

Guessing above the price loses however close it lands — 2026-12-01 guessed
20.000 against 19.270, 730 over a 2.000 margin, and lost. A guess exactly equal
to the price still wins if it is inside the margin (difference 0).

## Cost

Never whole-frame: the scan samples at 0.5 fps decoding **keyframes only**, so a
2.5 h capture costs ~60 s to scan. Frame decoding and digit matching are spent
narrowly:

1. when the schedule is known, look only at `[slot_end − 8 min, slot_end + 5 min]`
   (~13 min of video instead of 150); a wrong schedule costs time, not
   correctness, because an empty window triggers a full rescan;
2. candidate runs are ranked by length plus the last few runs, so a short late
   reveal is not dropped just because a longer studio/LED-wall stretch outranks
   it; inside a candidate run, a coarse pass at 1 fps, then dense 4 fps only
   around the seconds that already read a row of numbers.

That is ~40-80 frame reads per episode instead of ~400.

Recording time is budgeted, not open-ended: `WINDOW_CAP` in `daily.py` plus
`SETUP_ALLOWANCE` and `ANALYSIS_ALLOWANCE` must fit inside the workflow's
`timeout-minutes`. A cap equal to the timeout means an early start spends its
entire budget recording and is killed before it can write a row.
`tests/test_daily.py` reads both numbers and fails if they ever stop agreeing.

## Running

```bash
python -m precocerto.daily --mode capture      # tonight's broadcast (gated to 18:05-18:50 Lisbon)
python -m precocerto.daily --mode backfill     # from RTP Play, for a past date
python -m precocerto.daily --probe             # does the feed answer from here?
python -m precocerto.analyze --video x.ts      # just the reader
python -m unittest discover -s tests
```

Requirements: `ffmpeg`, Python 3.10+. No other dependencies — every frame is
extracted through an ffmpeg pipe and read in pure Python.

Set `NTFY_TOPIC` for push alerts and `HEALTHCHECK_URL` for the dead-man's switch.

## Status codes

| status | meaning |
|---|---|
| `ok` | verdict read and corroborated |
| `low_confidence` | numbers found, checks or votes too thin — treat as unverified |
| `no_margin` | VALOR and APOSTA read, margin not found |
| `no_total` | margin found, reveal not |
| `no_reveal` / `no_graphic` | nothing readable in the runtime |
| `pending` | the show's window has not ended yet, or the upload is not up — not judged |
| `capture_failed` | show was scheduled, we have no capture — **a real hole** |
| `no_episode` | schedule has no show that day (football, holiday) — not a hole |

`no_episode` is decided from an EPG lookup *after* the fact. The schedule is
never consulted to decide whether to record.

## What happens on a GitHub runner (verified, 2026-12-01)

| Check | Result |
|---|---|
| Live feed reachable from an Azure runner | **200** |
| Live capture actually pulls segments | **yes** — 20 s, 7.0 MB (~2.8 Mbps, 720p) |
| RTP Play HTML (for VOD backfill) | **blocked** — F5 JS challenge, 3 KB page, browser-shaped headers do not help |

Consequences: the nightly job is live-only, and that is fine, because live is
the complete path. **Backfill runs from a residential IP** — the same command,
on your machine. A failed night therefore has no automated repair, which is
exactly why the capture is dumb, verified by duration, and alerted.

## Split episodes

RTP Play sometimes publishes a show as PARTE 1 / PARTE 2, and the listing links
only part 1 — which is a third of the broadcast. Reading part 1 alone is what
made 26 and 27 Nov look like truncated uploads. `rtp.parts()` finds the parts
and the backfill reads them newest-first, because the reveal is at the end.

## Known gaps

- Backfill needs a residential IP: `www.rtp.pt` challenges datacenter ranges.
- History is limited to what RTP Play still holds (~4 weeks).
- Evidence crops are deliberately not stored in the repo: the graphics
  are captured in the same shot as contestants.
- Digit truncation is the recurring OCR failure (`31.800` -> `3180`), so when two
  candidates differ by exactly 10x the one with as many digits as APOSTA wins:
  a montra total and a guess are always in the same order of magnitude.
- Live endpoints are intermittently flaky at the HTTP level (empty 200s); the
  capture retries, and re-verifies duration rather than trusting an exit code.
