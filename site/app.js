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
      if (Number.isInteger(out.margin)) out.won = out.difference <= out.margin;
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
    card(s.streak || "—", s.streakWin ? "wins in a row" : "losses in a row",
         s.closest ? "closest loss: " + money(s.closest.difference) +
                     " on " + day(s.closest.date) : null),
    card(s.holes, "holes", s.unverified + " unverified, " +
         plural(s.offAired, "night", "nights") + " the show was not on")
  );
}

function renderChart(el, rows) {
  const ok = judged(rows);
  if (!ok.length) {
    el.textContent = "Nothing to plot yet.";
    return;
  }
  const ns = "http://www.w3.org/2000/svg";
  // Bars are drawn at page scale, not stretched: a handful of episodes should
  // use the panel, and many should stay readable rather than get thinner and
  // thinner. Past `step`'s ceiling the svg stops growing and the page scrolls
  // nothing — it just gets denser, which is what a season looks like.
  const avail = el.clientWidth || 720;
  const step = Math.max(30, Math.min(88, Math.floor(avail / ok.length)));
  const pad = 24, height = 190, top = 14, base = height - 34;
  // The svg is capped at the panel's width, so a long season is scaled down;
  // labels then have to thin out, measured after that scale, or they collide
  // into a grey smear on a phone.
  const drawn = ok.length * step + pad * 2;
  const shrink = Math.min(1, avail / drawn);
  const every = Math.max(1, Math.ceil(56 / Math.max(1, step * shrink)));
  const peak = Math.max(...ok.map((r) => Math.max(r.difference, r.margin)), 1);
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", `0 0 ${ok.length * step + pad * 2} ${height}`);
  // Without an intrinsic width an svg falls back to 100% of its container and
  // the bars scale with the page; these keep the chart at its drawn size until
  // the viewport is smaller than the chart.
  svg.setAttribute("width", ok.length * step + pad * 2);
  svg.setAttribute("height", height);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Miss per broadcast, against the margin");

  const scale = (v) => (v / peak) * (base - top);
  const width = step * 0.54;

  const grid = document.createElementNS(ns, "line");
  grid.setAttribute("x1", pad - 8);
  grid.setAttribute("x2", pad + ok.length * step - 4);
  grid.setAttribute("y1", top);
  grid.setAttribute("y2", top);
  grid.setAttribute("class", "grid");
  svg.append(grid);
  const gridlabel = document.createElementNS(ns, "text");
  gridlabel.setAttribute("x", pad + ok.length * step - 6);
  gridlabel.setAttribute("y", top - 4);
  gridlabel.setAttribute("text-anchor", "end");
  gridlabel.setAttribute("class", "gridlabel");
  gridlabel.textContent = money(peak);
  svg.append(gridlabel);

  const axis = document.createElementNS(ns, "line");
  axis.setAttribute("x1", pad - 6);
  axis.setAttribute("x2", pad + ok.length * step - 6);
  axis.setAttribute("y1", base);
  axis.setAttribute("y2", base);
  axis.setAttribute("class", "axis");
  svg.append(axis);

  ok.forEach((r, i) => {
    const x = pad + i * step;

    // The margin is an area, not a point: draw the tolerance as a column and the
    // miss as a narrower bar in front of it, so "inside the column" is the win
    // condition read visually rather than by comparing two numbers.
    const column = document.createElementNS(ns, "rect");
    column.setAttribute("x", x);
    column.setAttribute("y", base - Math.max(2, scale(r.margin)));
    column.setAttribute("width", width);
    column.setAttribute("height", Math.max(2, scale(r.margin)));
    column.setAttribute("rx", 2);
    column.setAttribute("class", "column");
    svg.append(column);

    const h = Math.max(2, scale(r.difference));
    const bar = document.createElementNS(ns, "rect");
    bar.setAttribute("x", x + width * 0.22);
    bar.setAttribute("y", base - h);
    bar.setAttribute("width", width * 0.56);
    bar.setAttribute("height", h);
    bar.setAttribute("rx", 1.5);
    bar.setAttribute("class", r.won ? "bar win" : "bar loss");
    const title = document.createElementNS(ns, "title");
    title.textContent = `${r.date}: miss ${money(r.difference)}, margin ${money(r.margin)} — ${r.won ? "win" : "loss"}`;
    bar.append(title);
    svg.append(bar);

    const tick = document.createElementNS(ns, "line");
    const y = base - Math.max(2, scale(r.margin));
    tick.setAttribute("x1", x - 1);
    tick.setAttribute("x2", x + width + 1);
    tick.setAttribute("y1", y);
    tick.setAttribute("y2", y);
    tick.setAttribute("class", "tick");
    svg.append(tick);

    if (i % every === 0) {
      const label = document.createElementNS(ns, "text");
      label.setAttribute("x", x + width / 2);
      label.setAttribute("y", height - 12);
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
  process.stdout.write(JSON.stringify({ rows: s.rows, ok: s.ok, wins: s.wins }) + "\n");
}
