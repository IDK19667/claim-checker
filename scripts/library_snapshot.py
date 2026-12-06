"""
Build checked_library.json from a draft entries file and a saved-answers database.

For each draft entry (claim, authority_name, authority_url, authority_sentence,
read_on, plain_answer, optional checked_by, optional in_batch) this reads the
claim's CURRENT saved answer and stores it whole, as the engine serves it, in
the entry's "locked" field. A person approves the drafts before this runs; the
engine never marks anything checked.

It writes no database. The database file you give is copied to a temporary
folder and the copy is opened read-only; the copy is removed afterwards. The
only file written is the output JSON. There is no GET JSON route for a saved
answer on the site, and this tool never posts to it, so the source is a copy of
the database (a local file copy of the live data, or an export of it). Each
entry records "snapshot_at" and "snapshot_source" (the file name, its size and
its last-changed time), so how fresh the copy was stays on the record.

    .venv/bin/python scripts/library_snapshot.py DRAFTS.json --db COPY.db [--out checked_library.json]

A draft whose claim has no whole saved answer, or whose entry the loader
(library.problems) would refuse, is left out and named on stderr. Exit code 1
when any draft was left out, so a half-built file is never mistaken for a whole one.
"""
import argparse
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import db  # noqa: E402  (only its pure helpers are used; no connection is opened)
import library  # noqa: E402


def saved_answer(conn, claim):
    """The saved answer for `claim` as db.get_cached_by_key reads it, or None."""
    row = conn.execute("SELECT * FROM verdict_cache WHERE claim_key = ?", (db.normalize_claim(claim),)).fetchone()
    if row is None or not db._whole(row):
        return None
    return {
        "search_query": row["search_query"] or "",
        "verdict": row["verdict"],
        "tldr": row["tldr"] or "",
        "explanation": row["explanation"],
        "still_open": row["still_open"] or "",
        "breakdown": db._breakdown(row),
        "cited_studies": json.loads(row["cited_json"] or "[]"),
        "studies": json.loads(row["studies_json"] or "[]"),
        "cached_at": row["created_at"],
        "method_stamp": db._stamp(row),
    }


def build(drafts, db_path, now=None):
    now = now or datetime.now(timezone.utc)
    st = os.stat(db_path)
    source = (f"{os.path.basename(db_path)}, {st.st_size} bytes, last changed "
              f"{datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec='seconds')}")
    entries, left_out = [], []
    work = tempfile.mkdtemp(prefix="library_snapshot_")
    try:
        copy = os.path.join(work, "copy.db")
        shutil.copyfile(db_path, copy)
        conn = sqlite3.connect(f"file:{copy}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            for d in drafts:
                if d.get("in_batch") is False:
                    continue
                claim = d.get("claim")
                locked = saved_answer(conn, claim) if isinstance(claim, str) else None
                if locked is None:
                    left_out.append((claim, "no whole saved answer"))
                    continue
                e = {k: d[k] for k in ("claim", "authority_name", "authority_url", "authority_sentence",
                                       "read_on", "plain_answer") if k in d}
                e["checked_by"] = d.get("checked_by") or library.DEFAULT_CHECKED_BY
                e["locked"] = locked
                e["snapshot_at"] = now.isoformat(timespec="seconds")
                e["snapshot_source"] = source
                bad = library.problems(e)
                if bad:
                    left_out.append((claim, ", ".join(bad)))
                    continue
                entries.append(e)
        finally:
            conn.close()
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return entries, left_out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("drafts")
    ap.add_argument("--db", required=True, help="a copy of the saved-answers database (never the live file)")
    ap.add_argument("--out", default=library.PATH)
    a = ap.parse_args(argv)
    if os.path.abspath(a.out) == os.path.abspath(a.db) or a.out.endswith((".db", ".sqlite", ".sqlite3")):
        print("refusing to write the output over a database", file=sys.stderr)
        return 2
    with open(a.drafts, encoding="utf-8") as f:
        drafts = json.load(f)
    if isinstance(drafts, dict):
        drafts = drafts.get("entries") or []
    entries, left_out = build(drafts, a.db)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(entries, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"wrote {len(entries)} entries to {a.out}")
    for claim, why in left_out:
        print(f"left out: {claim!r}: {why}", file=sys.stderr)
    return 1 if left_out else 0


if __name__ == "__main__":
    sys.exit(main())
