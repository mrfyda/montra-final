/* The results page.

   The JSONL is already the public database, so this file reads it at runtime:
   no build step, and no second copy of the numbers to keep in sync. The one
   piece of logic shared with Python is `corrections.json` — a human ruling has
   to beat the OCR on the page exactly as it does in the pipeline — so
   `applyCorrections` mirrors `store.apply_corrections`, and `node site/app.js
   --selftest` is what the test suite uses to check the page agrees with
   `store.load`.
*/

const DATE = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short",
                                               timeZone: "UTC" });

// The graphic groups thousands with a dot ("21.570"), so the page does too:
// pt-PT would use a space, and a second convention for the same number invites
// a misreading.
const group = (n) => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ".");

const VERDICT_FIELDS = ["total", "guess", "margin", "difference", "won"];

// Statuses that mean "we know what happened, it just was not a verdict".
const UNVERIFIED = new Set(["low_confidence", "no_margin", "no_total",
                            "no_reveal", "no_graphic"]);

function parseJsonl(text) {
  return text.split("\n").map((l) => l.trim()).filter(Boolean).map(JSON.parse);
}

function applyCorrections(rows, table) {
  return rows.map((row) => {
    const fix = table[row.date];
    if (!fix) return row;
    const out = { ...row };
    const applied = {};
    for (const [field, value] of Object.entries(fix)) {
      if (field === "note" || field === "evidence") continue;
      if (out[field] !== value) {
        applied[field] = { was: out[field], now: value, why: fix.note || "" };
      }
      out[field] = value;
    }
    if (out.total != null && out.guess != null) {
      out.difference = Math.abs(out.total - out.guess);
      if (Number.isInteger(out.margin)) {
        // One-sided, as in store.apply_corrections: the margin forgives an
        // undershoot, never a guess above the price.
        out.won = out.guess <= out.total && out.difference <= out.margin;
      }
    }
    if (Object.keys(applied).length) {
      out.corrected = applied;
      out.status = "ok";                       // a ruling is a settled row
    }
    return out;
  });
}

function judged(rows) {
  return rows.filter((r) => r.status === "ok" &&
                          VERDICT_FIELDS.every((k) => r[k] != null));
}

function stats(rows) {
  const ok = judged(rows);
  const wins = ok.filter((r) => r.won).length;
  const miss = ok.reduce((sum, r) => sum + r.difference, 0);
  const margin = ok.reduce((sum, r) => sum + r.margin, 0);
  const closest = ok.reduce((best, r) =>
    !r.won && (!best || r.difference < best.difference) ? r : best, null);
  const widest = ok.reduce((best, r) =>
    !best || r.difference > best.difference ? r : best, null);

  // The streak is read newest-first off settled rows: how long the same answer
  // has been repeating, which is the only "form" this game can have.
  let streak = 0;
  for (let i = ok.length - 1; i >= 0; i--) {
    if (ok[i].won !== ok[ok.length - 1].won) break;
    streak++;
  }

  return {
    rows: rows.length,
    ok: ok.length,
    wins,
    losses: ok.length - wins,
    rate: ok.length ? wins / ok.length : null,
    miss: ok.length ? miss / ok.length : null,
    margin: ok.length ? margin / ok.length : null,
    closest,
    widest,
    streak,
    streakWin: ok.length ? ok[ok.length - 1].won : null,
    // Sign of the error, not size: a guess above the total loses whatever the
    // margin, so how often that happens is part of the story.
    over: ok.filter((r) => r.guess > r.total).length,
    under: ok.filter((r) => r.guess < r.total).length,
    unverified: rows.filter((r) => UNVERIFIED.has(r.status)).length,
    holes: rows.filter((r) => r.status === "capture_failed").length,
    offAired: rows.filter((r) => r.status === "no_episode" || r.status === "pending").length,
  };
}

const money = (n) => (n == null ? "—" : group(n));
const day = (iso) => DATE.format(new Date(iso + "T12:00:00Z"));
const pct = (x) => (x == null ? "—" : Math.round(x * 100) + "%");
const plural = (n, one, many) => n + " " + (n === 1 ? one : many);

function card(value, label, hint) {
  const el = document.createElement("div");
  el.className = "card";
  const v = document.createElement("div");
  v.className = "value";
  v.textContent = value;
  const l = document.createElement("div");
  l.className = "label";
  l.textContent = label;
  el.append(v, l);
  if (hint) {
    const h = document.createElement("div");
    h.className = "hint";
    h.textContent = hint;
    el.append(h);
  }
  return el;
}

function renderSummary(el, s) {
  el.replaceChildren(
    card(s.wins + " / " + s.ok, "wins", "of the broadcasts read (" + pct(s.rate) + ")"),
    card(money(Math.round(s.miss)), "average miss",
         "average margin " + money(Math.round(s.margin))),
    card(s.streak || "—",
         s.streakWin ? plural(s.streak, "win", "wins") + " in a row"
                     : plural(s.streak, "loss", "losses") + " in a row",
         s.closest ? "closest loss: " + money(s.closest.difference) +
                     " on " + day(s.closest.date) : null),
    card(s.over, "guesses over the total",
         s.under + " under the total; " + s.wins + " landed inside the margin")
  );
}

function renderCoverage(el, s) {
  // Coverage is not a headline: it belongs next to the rows it qualifies, where
  // a reader who wonders about a gap will look for it.
  el.textContent = [
    s.rows + " rows",
    s.ok + " settled",
    plural(s.unverified, "unverified row", "unverified rows"),
    plural(s.offAired, "night", "nights") + " the show was not on",
    plural(s.holes, "hole", "holes"),
  ].join(" · ");
}

function renderChart(el, rows) {
  const ok = judged(rows);
  if (!ok.length) {
    el.textContent = "Nothing to plot yet.";
    return;
  }
  const ns = "http://www.w3.org/2000/svg";
  const avail = el.clientWidth || 720;
  const step = Math.max(30, Math.min(88, Math.floor(avail / ok.length)));
  const pad = 24, height = 220, top = 18, bottom = height - 30;
  // The svg is capped at the panel's width, so a long season is scaled down;
  // labels then have to thin out, measured after that scale, or they collide
  // into a grey smear on a phone.
  const drawn = ok.length * step + pad * 2;
  const shrink = Math.min(1, avail / drawn);
  const every = Math.max(1, Math.ceil(56 / Math.max(1, step * shrink)));

  // Zero is the total, and the bar is `total − guess`, the same direction as the
  // graphic's own DIFERENCA: up means the guess came in under the price, which is
  // the only side the margin forgives. Plotting `guess − total` reads as a
  // permanent negative for every win, which is how a chart teaches the wrong sign.
  const signed = ok.map((r) => r.total - r.guess);
  const peak = Math.max(...ok.map((r, i) => Math.max(Math.abs(signed[i]), r.margin)), 1);
  const mid = (top + bottom) / 2, half = (bottom - top) / 2;
  const scale = (v) => (v / peak) * half;
  const width = step * 0.54;

  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", `0 0 ${drawn} ${height}`);
  svg.setAttribute("width", drawn);
  svg.setAttribute("height", height);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Guess against the total, one bar per broadcast, zero at the total");

  const line = (y, cls) => {
    const l = document.createElementNS(ns, "line");
    l.setAttribute("x1", pad - 8);
    l.setAttribute("x2", pad + ok.length * step - 4);
    l.setAttribute("y1", y);
    l.setAttribute("y2", y);
    l.setAttribute("class", cls);
    svg.append(l);
  };
  line(top, "grid");
  line(bottom, "grid");
  line(mid, "zero");

  const cap = (y, text, anchor) => {
    const t = document.createElementNS(ns, "text");
    t.setAttribute("x", pad + ok.length * step - 6);
    t.setAttribute("y", y);
    t.setAttribute("text-anchor", anchor);
    t.setAttribute("class", "gridlabel");
    t.textContent = text;
    svg.append(t);
  };
  cap(top - 3, money(peak), "end");
  cap(bottom + 12, "−" + money(peak), "middle");

  ok.forEach((r, i) => {
    const x = pad + i * step;
    const over = signed[i] < 0;              // the guess came in above the price

    // The margin is drawn only where it can be used: a guess over the price has
    // no forgiveness zone, so a column hanging there would be a rule that does
    // not apply.
    const h = Math.max(2, Math.abs(scale(signed[i])));
    const y = over ? mid : mid - h;

    if (!over) {
      const band = document.createElementNS(ns, "rect");
      band.setAttribute("x", x);
      band.setAttribute("y", mid - Math.max(2, scale(r.margin)));
      band.setAttribute("width", width);
      band.setAttribute("height", Math.max(2, scale(r.margin)));
      band.setAttribute("rx", 2);
      band.setAttribute("class", "column");
      svg.append(band);
    }
    const bar = document.createElementNS(ns, "rect");
    bar.setAttribute("x", x + width * 0.22);
    bar.setAttribute("y", y);
    bar.setAttribute("width", width * 0.56);
    bar.setAttribute("height", h);
    bar.setAttribute("rx", 1.5);
    bar.setAttribute("class", (r.won ? "bar win" : "bar loss") + (over ? " over" : ""));
    const title = document.createElementNS(ns, "title");
    title.textContent = `${r.date}: guessed ${money(r.guess)} against ${money(r.total)}, ` +
      `${over ? "over" : "under"} by ${money(Math.abs(signed[i]))}` +
      `${over ? ", margin does not apply" : ", margin " + money(r.margin)} — ` +
      `${r.won ? "win" : "loss"}`;
    bar.append(title);
    svg.append(bar);

    if (!over) {
      const tick = document.createElementNS(ns, "line");
      const ty = mid - Math.max(2, scale(r.margin));
      tick.setAttribute("x1", x - 1);
      tick.setAttribute("x2", x + width + 1);
      tick.setAttribute("y1", ty);
      tick.setAttribute("y2", ty);
      tick.setAttribute("class", "tick");
      svg.append(tick);
    }

    if (i % every === 0) {
      const label = document.createElementNS(ns, "text");
      label.setAttribute("x", x + width / 2);
      label.setAttribute("y", height - 8);
      label.setAttribute("text-anchor", "middle");
      label.setAttribute("class", "ticklabel");
      label.textContent = day(r.date);
      svg.append(label);
    }
  });
  el.replaceChildren(svg);
}

function renderTable(tbody, rows) {
  const newest = [...rows].reverse();
  const frag = document.createDocumentFragment();
  for (const r of newest) {
    const tr = document.createElement("tr");
    if (r.status !== "ok") tr.className = "dim";

    const cells = [day(r.date), money(r.total), money(r.guess),
                   money(r.margin), money(r.difference)];
    cells.forEach((text, i) => {
      const td = document.createElement("td");
      td.textContent = text;
      if (i) td.className = "num";
      tr.append(td);
    });

    const verdict = document.createElement("td");
    if (r.won === true) verdict.innerHTML = '<span class="badge win">win</span>';
    else if (r.won === false) verdict.innerHTML = '<span class="badge loss">loss</span>';
    else verdict.innerHTML = '<span class="badge">—</span>';
    tr.append(verdict);

    const reading = document.createElement("td");
    reading.className = "reading";
    if (r.status !== "ok") {
      const badge = document.createElement("span");
      badge.className = "badge muted";
      badge.textContent = r.status;
      reading.append(badge);
    }
    if (r.corrected) {
      reading.append(document.createTextNode(" corrected"));
      reading.title = Object.entries(r.corrected)
        .map(([k, c]) => `${k}: ${c.was} → ${c.now}${c.why ? " (" + c.why + ")" : ""}`)
        .join("\n");
    } else if (r.detail && r.status !== "ok") {
      reading.append(document.createTextNode(" " + r.detail));
    }
    const evidence = r.evidence ? r.evidence.replace(/^evidence\//, "./evidence/") : null;
    if (evidence) {
      const a = document.createElement("a");
      a.href = evidence;
      a.textContent = " frame";
      a.className = "evidence";
      reading.append(a);
    }
    tr.append(reading);
    frag.append(tr);
  }
  tbody.replaceChildren(frag);
}

async function load(path) {
  const res = await fetch(path, { cache: "no-cache" });
  if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`);
  return res;
}

async function main() {
  const summary = document.getElementById("summary");
  try {
    const [rowsRes, fixesRes] = await Promise.all([
      load("./data/results.jsonl"), load("./data/corrections.json"),
    ]);
    const rows = applyCorrections(parseJsonl(await rowsRes.text()), await fixesRes.json());
    rows.sort((a, b) => (a.date < b.date ? -1 : 1));
    const s = stats(rows);
    renderSummary(summary, s);
    renderChart(document.getElementById("chart"), rows);
    renderTable(document.querySelector("#results tbody"), rows);
    renderCoverage(document.getElementById("coverage"), s);
    document.title = `${s.wins}/${s.ok} won — montra-final`;
  } catch (err) {
    summary.replaceChildren(Object.assign(document.createElement("p"),
      { className: "loading", textContent: "Could not load the dataset: " + err.message }));
  }
}

if (typeof document !== "undefined") {
  main();
} else if (process.argv.includes("--selftest")) {
  // Used by tests/test_site.py: the page's own numbers, on the real files.
  const fs = require("fs");
  const path = require("path");
  const root = path.resolve(__dirname, "..");
  const rows = applyCorrections(
    parseJsonl(fs.readFileSync(path.join(root, "data/results.jsonl"), "utf8")),
    JSON.parse(fs.readFileSync(path.join(root, "data/corrections.json"), "utf8")));
  const s = stats(rows);
  process.stdout.write(JSON.stringify({ rows: s.rows, ok: s.ok, wins: s.wins,
                                       over: s.over }) + "\n");
}
