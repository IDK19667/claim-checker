"""
Held source-checked pages (checked_pages.json). The app does not import or
read this module or its file: serving a held page needs the owner's decision
(DECISIONS.md, 2026-12-22, D2). This module only loads, validates and matches,
so the pages can be drafted and tested while they wait.

A page is reached only by its own claim or one of its five listed "reach"
wordings, compared by the engine's fold (db.claim_fold). No model, no network.
"""
import json
import os
import re
import unicodedata
import urllib.parse
from datetime import date

import breakdown
import db
import library

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "checked_pages.json")

KEYS = ("id", "claim", "about", "verdict", "label", "short_answer", "plain_answer", "careful", "see_doctor",
        "still_open", "sources", "reach", "miss", "reading_grade", "locked_on", "checks")
ABOUT_KEYS = ("who", "what", "result")
SOURCE_KEYS = ("body", "url", "checked_on")
# Optional on a source: the review date as printed on the source page, or exactly "not stated" (owner's rule b).
SOURCE_OPTIONAL = ("review_date",)
MISS_KEYS = ("text", "differs_by")
GRADE_KEYS = ("short_answer", "plain_answer")
# Official health bodies only: the host is one of these or ends with "." and one of these.
HOSTS = ("nhs.uk", "cdc.gov", "nih.gov", "who.int", "cochrane.org", "cochranelibrary.com", "medlineplus.gov")
# The text a reader would see on a page.
READER_TEXT = ("claim", "label", "short_answer", "plain_answer", "careful", "see_doctor", "still_open")
REACH_COUNT = 5
MISS_COUNT = 5

_DASH = re.compile("[\u2013\u2014]")
_REVIEWED = re.compile(r"doctor[\s-]*reviewed|reviewed\s+by|medically\s+reviewed", re.I)
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_ID = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
# Four Hangul fillers and the empty Braille cell: Unicode calls them letters and a symbol, and nothing shows.
_BLANK = "\u115f\u1160\u3164\uffa0\u2800"


def load(path=None) -> list:
    """The held pages as a list. A missing or unreadable file, or one that is not a list, is an empty list."""
    try:
        with open(path or PATH, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, RecursionError):
        return []
    return data if isinstance(data, list) else []


def _text(v) -> bool:
    """Text with at least one character a reader can see: not a space, a control or invisible one, or a lone accent."""
    return isinstance(v, str) and any(unicodedata.category(c)[0] not in "CZM" and c not in _BLANK for c in v)


def _is_date(v) -> bool:
    if not isinstance(v, str) or not _DATE.fullmatch(v):
        return False
    try:
        date.fromisoformat(v)
    except ValueError:
        return False
    return True


def _host_ok(url) -> bool:
    if not isinstance(url, str):
        return False
    try:
        u = urllib.parse.urlsplit(url)
        port = u.port
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    if u.scheme != "https" or not host or u.username or u.password or port is not None:
        return False
    return any(host == h or host.endswith("." + h) for h in HOSTS)


def _strings(v):
    """Every string inside a value, however nested. A loop, because a function that calls itself raises on deep nesting."""
    left = [v]
    while left:
        v = left.pop()
        if isinstance(v, str):
            yield v
        elif isinstance(v, (dict, list)):
            left.extend(v.values() if isinstance(v, dict) else v)


def problems(entry) -> list:
    """Why a held page cannot stand, as short codes. Empty when it is valid."""
    if not isinstance(entry, dict):
        return ["not_an_object"]
    out = [f"missing:{k}" for k in KEYS if k not in entry]
    out += [f"unknown_key:{k}" for k in entry if k not in KEYS]
    if "id" in entry and not (isinstance(entry["id"], str) and _ID.fullmatch(entry["id"])):
        out.append("bad_id")
    for k in ("claim", "short_answer", "plain_answer", "careful", "see_doctor", "still_open"):
        if k in entry and not _text(entry[k]):
            out.append(f"empty:{k}")
    about = entry.get("about")
    if "about" in entry:
        if not isinstance(about, dict) or set(about) != set(ABOUT_KEYS) or not all(_text(about[k]) for k in ABOUT_KEYS):
            out.append("bad_about")
    # The label is one the app shows, and the one it shows for this verdict ("False" only beside a false verdict).
    # Anything but text counts as none: a list or object here cannot be looked up and would raise.
    verdict, label = (v if isinstance(v, str) else None for v in (entry.get("verdict"), entry.get("label")))
    if "verdict" in entry and verdict not in library.LABELS:
        out.append("bad_verdict")
    if "label" in entry:
        if label not in set(library.LABELS.values()) | {library.FIRM_FALSE}:
            out.append("label_not_the_apps")
        elif verdict in library.LABELS and label != library.LABELS[verdict] and not (
                verdict == "false" and label == library.FIRM_FALSE):
            out.append("label_not_the_verdicts")
    sources = entry.get("sources")
    if "sources" in entry:
        if not isinstance(sources, list) or not sources:
            out.append("no_sources")
        else:
            for i, s in enumerate(sources):
                if (not isinstance(s, dict) or not set(SOURCE_KEYS) <= set(s) <= set(SOURCE_KEYS + SOURCE_OPTIONAL)
                        or not _text(s.get("body"))):
                    out.append(f"bad_source:{i}")
                    continue
                if not _host_ok(s["url"]):
                    out.append(f"source_not_official:{i}")
                if not _is_date(s["checked_on"]):
                    out.append(f"bad_date:sources.{i}.checked_on")
                if "review_date" in s and not _text(s["review_date"]):
                    out.append(f"bad_review_date:{i}")
    reach = entry.get("reach")
    if "reach" in entry:
        if not isinstance(reach, list) or len(reach) != REACH_COUNT or not all(_text(r) for r in reach):
            out.append("reach_not_five_wordings")
    miss = entry.get("miss")
    if "miss" in entry:
        if (not isinstance(miss, list) or len(miss) != MISS_COUNT
                or not all(isinstance(m, dict) and set(m) == set(MISS_KEYS) and all(_text(m[k]) for k in MISS_KEYS)
                           for m in miss)):
            out.append("miss_not_five_near_misses")
    # The page's own folds: its claim and each reach wording fold to something, and no near miss folds to one of them.
    if _text(entry.get("claim")) and "reach_not_five_wordings" not in out and isinstance(reach, list):
        own = folds_of(entry)
        if () in own:
            out.append("empty_fold")
        if isinstance(miss, list) and "miss_not_five_near_misses" not in out:
            if any(db.claim_fold(m["text"]) in own for m in miss):
                out.append("miss_reaches_page")
    for k in READER_TEXT:
        if isinstance(entry.get(k), str) and _DASH.search(entry[k]):
            out.append(f"dash_in:{k}")
    if isinstance(about, dict) and any(isinstance(v, str) and _DASH.search(v) for v in about.values()):
        out.append("dash_in:about")
    if isinstance(sources, list) and any(isinstance(s, dict) and any(isinstance(s.get(k), str) and _DASH.search(s[k])
                                                                     for k in ("body", "review_date"))
                                         for s in sources):
        out.append("dash_in:sources")
    if any(_REVIEWED.search(s) for s in _strings(entry)):
        out.append("reviewed_wording")
    if "locked_on" in entry and not _is_date(entry["locked_on"]):
        out.append("bad_date:locked_on")
    grade = entry.get("reading_grade")
    if "reading_grade" in entry:
        if (not isinstance(grade, dict) or set(grade) != set(GRADE_KEYS)
                or not all(isinstance(grade[k], (int, float)) and not isinstance(grade[k], bool) for k in GRADE_KEYS)):
            out.append("bad_reading_grade")
        elif _text(entry.get("claim")) and all(_text(entry.get(k)) for k in GRADE_KEYS):
            skip = breakdown.claim_terms(entry["claim"])
            if any(grade[k] != breakdown.reading_grade(entry[k], skip) for k in GRADE_KEYS):
                out.append("reading_grade_not_the_codes")
            elif max(grade.values()) > breakdown.TARGET_GRADE:
                out.append("reading_grade_above_target")
    if "checks" in entry and entry["checks"] != {"a": "PASS", "b": "PASS"}:
        out.append("checks_not_both_pass")
    return out


def folds_of(entry) -> set:
    """The folds that reach a page: its claim's and each reach wording's."""
    reach = entry.get("reach")
    return {db.claim_fold(entry["claim"])} | {db.claim_fold(r) for r in (reach if isinstance(reach, list) else [])
                                              if isinstance(r, str)}


def set_problems(entries) -> list:
    """Problems across the whole file: each entry's own, a repeated id, and a fold that reaches two pages."""
    out = []
    seen_ids, owner = {}, {}
    for i, e in enumerate(entries):
        out += [f"entry {i}: {p}" for p in problems(e)]
        if not isinstance(e, dict):
            continue
        if isinstance(e.get("id"), str):
            if e["id"] in seen_ids:
                out.append(f"entry {i}: id_repeated:{e['id']}")
            seen_ids.setdefault(e["id"], i)
        if _text(e.get("claim")):
            for f in folds_of(e):
                if f and owner.setdefault(f, i) != i:
                    out.append(f"entry {i}: fold_shared_with_entry_{owner[f]}:{' '.join(f)}")
    return out


def match(claim, entries=None):
    """The held page whose claim or reach wording has the typed claim's fold, or None. Only valid pages match, and
    a fold that two pages share matches neither (set_problems reports it)."""
    if not isinstance(claim, str):
        return None
    fold = db.claim_fold(claim)
    if not fold:
        return None
    found = [e for e in (load() if entries is None else entries)
             if isinstance(e, dict) and not problems(e) and fold in folds_of(e)]
    return found[0] if len(found) == 1 else None
