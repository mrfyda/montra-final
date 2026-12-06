"""Results live in one JSONL file, committed to git. That is the database."""
import json
import os

CORRECTIONS = "data/corrections.json"

# Field order in the file only. Anything else on the row is kept too: a whitelist
# here silently swallowed `detail`, which is exactly what makes a row
# self-explaining a year later.
FIELDS = ["date", "status", "total", "guess", "margin", "difference", "won",
          "margin_source", "detail", "tries", "votes", "frames", "candidates",
          "duration", "evidence", "epg", "capture", "source", "vod_url"]
INTERNAL = {"traces"}


def corrections(path=CORRECTIONS):
    """Human rulings, kept apart from what the pipeline read.

    A value the machine got wrong is recorded here rather than edited into the
    row, so the OCR output stays reproducible and the fix stays auditable.
    """
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def apply_corrections(row, table=None):
    table = table if table is not None else corrections()
    fix = table.get(row.get("date"))
    if not fix:
        return row
    out = dict(row)
    applied = {}
    for field, value in fix.items():
        if field in ("note", "evidence"):
            continue
        if out.get(field) != value:
            applied[field] = {"was": out.get(field), "now": value,
                              "why": fix.get("note", ""), "evidence": fix.get("evidence")}
        out[field] = value
    if "total" in out and "guess" in out:
        out["difference"] = abs(out["total"] - out["guess"])
        if isinstance(out.get("margin"), int):
            # One-sided: the margin only forgives a guess below the price.
            out["won"] = (out["guess"] <= out["total"]
                          and out["difference"] <= out["margin"])
    if applied:
        out["corrected"] = applied
        out["status"] = "ok"
    return out


def load(path, apply=True):
    """Rows as written, with human corrections applied on the way out.

    `apply=False` is what the writer uses, so a correction is never baked into
    the file: the pipeline's own output and the human ruling stay separate.
    """
    if not os.path.exists(path):
        return []
    table = corrections() if apply else {}
    with open(path, encoding="utf-8") as fh:
        return [apply_corrections(json.loads(line), table) for line in fh if line.strip()]


def upsert(path, row, force=False):
    """Append, replacing any earlier attempt for the same date.

    A good row is never overwritten by a worse one: re-running a date after a
    transient failure (dead network, truncated upload) must not destroy a
    verdict that was already read and corroborated.
    """
    existing = {r.get("date"): r for r in load(path, apply=False)}
    prev = existing.get(row.get("date"))
    if prev and prev.get("status") == "ok" and row.get("status") != "ok" and not force:
        return list(existing.values()), False
    rows = [r for r in load(path, apply=False) if r.get("date") != row.get("date")]
    ordered = {k: row[k] for k in FIELDS if k in row}
    ordered.update({k: v for k, v in row.items()
                    if k not in ordered and k not in INTERNAL and not k.startswith("_")})
    row = ordered
    rows.append(row)
    rows.sort(key=lambda r: r.get("date") or "")
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return rows, True


def coverage(rows):
    ok = [r for r in rows if r.get("status") == "ok"]
    return {"rows": len(rows), "ok": len(ok),
            "rate": round(len(ok) / len(rows), 3) if rows else None}
