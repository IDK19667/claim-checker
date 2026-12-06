"""
Build checked_library.json from a draft entries file and the claims' current saved answers.

For each draft entry (claim, authority_name, authority_url, authority_sentence,
read_on, plain_answer, optional checked_by, optional in_batch) this reads the
claim's CURRENT answer and stores it whole in the entry. A person approves the
drafts before this runs; the engine never marks anything checked.

Two sources, the first preferred:

  live (default)  A plain GET of <base>/?q=<claim>, one a second, GET only (never
                  a POST to the live site). The page carries the answer as JSON in
                  <script id="server-result">. That payload is the answer AFTER the
                  display-side steps (the safety line joined to the short answer, the
                  shown label, a fixed answer), so it is stored as "served" and the
                  app sends it as it stands: no step is run on it a second time. Only
                  share_url is worked out again, because it carries the server's own
                  address. Each page fetched is saved under --pages-dir as the record
                  of what was locked. A refused read (any status but 200) stops the run
                  at once: the URL and status are printed, nothing is retried, and no
                  output file is written.
  db (--source db) A copy of the saved-answers database, opened read-only (copied to a
                  temporary folder first; no database is ever written). The saved row
                  is stored as "locked" and the app runs its normal display steps on it.
                  The copy's age is recorded; use a fresh one.

Each entry records "snapshot_at" and "snapshot_source". A draft whose answer cannot
be read, that no longer matches what the draft was reviewed against (live label,
short answer and still-open line, when the draft carries them), or that the loader
(library.problems) would refuse, is left out and named on stderr; the exit code is 1
when any is, so a half-built file is never mistaken for a whole one.

    .venv/bin/python scripts/library_snapshot.py DRAFTS.json [--pages-dir DIR] [--out checked_library.json]
    .venv/bin/python scripts/library_snapshot.py DRAFTS.json --source db --db COPY.db [--out ...]
    .venv/bin/python scripts/library_snapshot.py DRAFTS.json --from-pages DIR   (offline, from saved pages)
"""
import argparse
import json
import os
import re
import shutil
import sqlite3
import ssl
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from urllib.parse import quote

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


BASE = "https://checkevident.com"
_RESULT = re.compile(r'<script id="server-result" type="application/json"[^>]*>(.*?)</script>', re.S)
# Fields the draft was reviewed against, as the draft names them, and where the page has them.
_REVIEWED = (("live_label", "label"), ("live_short_answer", "tldr"), ("live_still_open", "still_open"))


class Refused(Exception):
    """A read the site refused (or could not answer): stop, report, never retry."""
    def __init__(self, url, status):
        super().__init__(f"{url} answered {status}")
        self.url, self.status = url, status


def page_name(claim) -> str:
    return re.sub(r"[^a-z0-9]+", "-", db.normalize_claim(claim)).strip("-")[:80] + ".html"


def page_url(claim, base=BASE) -> str:
    return f"{base}/?q={quote(claim)}"


def fetch_live(claim, base=BASE):
    """(status, html) of one plain GET. Anything but 200 raises Refused: no retry, no other client string."""
    url = page_url(claim, base)
    req = urllib.request.Request(url, headers={"User-Agent": "evident-library-snapshot"}, method="GET")
    try:
        # This Mac's Python has no certificate store of its own; certifi (already installed with requests)
        # supplies the usual public roots. The certificate is still checked in full.
        try:
            import certifi
            context = ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            context = None
        with urllib.request.urlopen(req, timeout=60, context=context) as r:
            return r.status, r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        raise Refused(url, e.code) from None
    except (urllib.error.URLError, OSError) as e:
        raise Refused(url, type(e).__name__) from None


def served_payload(html):
    """The page's server-result JSON, or None."""
    m = _RESULT.search(html or "")
    if not m:
        return None
    try:
        out = json.loads(m.group(1))
    except ValueError:
        return None
    return out if isinstance(out, dict) else None


def entry_from_page(draft, html, source, now=None):
    """(entry, None) for a draft and the live page saved for it, or (None, why)."""
    now = now or datetime.now(timezone.utc)
    sv = served_payload(html)
    if sv is None:
        return None, "the page has no server-result payload"
    if sv.get("claim") != draft.get("claim"):
        return None, f"the page answers {sv.get('claim')!r}, not this claim"
    for dk, pk in _REVIEWED:
        if dk in draft and draft[dk] != sv.get(pk):
            return None, f"the live {pk} changed since the draft was reviewed"
    e = {k: draft[k] for k in ("claim", "authority_name", "authority_url", "authority_sentence",
                               "read_on", "plain_answer") if k in draft}
    e["checked_by"] = draft.get("checked_by") or library.DEFAULT_CHECKED_BY
    e["served"] = sv
    e["snapshot_at"] = now.isoformat(timespec="seconds")
    e["snapshot_source"] = source
    bad = library.problems(e)
    return (None, ", ".join(bad)) if bad else (e, None)


def build_live(drafts, pages_dir=None, from_pages=None, base=BASE, delay=1.0, now=None, fetch=fetch_live):
    """Entries from live pages (GET, one a second), or from pages already saved in `from_pages`.
    Raises Refused on the first refused read."""
    entries, left_out, first = [], [], True
    for d in drafts:
        if d.get("in_batch") is False:
            continue
        claim = d.get("claim")
        if not isinstance(claim, str):
            left_out.append((claim, "no claim"))
            continue
        if from_pages:
            path = os.path.join(from_pages, page_name(claim))
            if not os.path.exists(path):
                left_out.append((claim, "no saved page"))
                continue
            html = open(path, encoding="utf-8").read()
            source = f"saved page {page_name(claim)} of {page_url(claim, base)}"
        else:
            if not first:
                time.sleep(delay)
            first = False
            _status, html = fetch(claim, base)
            if pages_dir:
                os.makedirs(pages_dir, exist_ok=True)
                with open(os.path.join(pages_dir, page_name(claim)), "w", encoding="utf-8") as f:
                    f.write(html)
            source = f"GET {page_url(claim, base)}"
        e, why = entry_from_page(d, html, source, now)
        if e:
            entries.append(e)
        else:
            left_out.append((claim, why))
    return entries, left_out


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
    ap.add_argument("--source", choices=("live", "db"), default="live")
    ap.add_argument("--db", help="a copy of the saved-answers database (never the live file); with --source db")
    ap.add_argument("--base", default=BASE)
    ap.add_argument("--pages-dir", help="save each fetched page here")
    ap.add_argument("--from-pages", help="read pages already saved in this folder instead of fetching")
    ap.add_argument("--out", default=library.PATH)
    a = ap.parse_args(argv)
    if a.out.endswith((".db", ".sqlite", ".sqlite3")) or (a.db and os.path.abspath(a.out) == os.path.abspath(a.db)):
        print("refusing to write the output over a database", file=sys.stderr)
        return 2
    with open(a.drafts, encoding="utf-8") as f:
        drafts = json.load(f)
    if isinstance(drafts, dict):
        drafts = drafts.get("entries") or []
    if a.source == "db":
        if not a.db:
            print("--source db needs --db", file=sys.stderr)
            return 2
        entries, left_out = build(drafts, a.db)
    else:
        try:
            entries, left_out = build_live(drafts, a.pages_dir, a.from_pages, a.base)
        except Refused as e:
            print(f"stopped: {e.url} answered {e.status}; nothing written, nothing retried", file=sys.stderr)
            return 3
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(entries, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"wrote {len(entries)} entries to {a.out}")
    for claim, why in left_out:
        print(f"left out: {claim!r}: {why}", file=sys.stderr)
    return 1 if left_out else 0


if __name__ == "__main__":
    sys.exit(main())
