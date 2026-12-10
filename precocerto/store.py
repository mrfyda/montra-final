"""Results live in one JSONL file, committed to git. That is the database."""
import json
import os

# Field order in the file only. Anything else on the row is kept too: a whitelist
# here silently swallowed `detail`, which is exactly what makes a row
# self-explaining a year later.
FIELDS = ["date", "status", "total", "guess", "margin", "difference", "won",
          "margin_source", "detail", "tries", "votes", "frames", "candidates",
          "duration", "evidence", "epg", "capture", "source", "vod_url"]
INTERNAL = {"traces"}


def load(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def upsert(path, row, force=False):
    """Append, replacing any earlier attempt for the same date.

    A good row is never overwritten by a worse one: re-running a date after a
    transient failure (dead network, truncated upload) must not destroy a
    verdict that was already read and corroborated.
    """
    existing = {r.get("date"): r for r in load(path)}
    prev = existing.get(row.get("date"))
    if prev and prev.get("status") == "ok" and row.get("status") != "ok" and not force:
        return list(existing.values()), False
    rows = [r for r in load(path) if r.get("date") != row.get("date")]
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
