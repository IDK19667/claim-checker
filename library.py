"""
The checked library: a short list of claims whose saved answer a person has
read next to one named authority's page.

A claim on the list, when the setting is on, always gets its saved answer and
that answer is never made again. Nothing here asks a model or PubMed for
anything. The engine never marks a claim checked: an entry is put in the file
by a person (see DECISIONS.md, "The checked library").

The setting is the environment variable CHECKED_LIBRARY, on only when it is
exactly 1, true or yes. Off, nothing in this module is consulted by the app.

An entry that fails any test below is refused when the file is read: it is
logged and left out, and the app starts and serves as it does with no entry.
"""
import copy
import json
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from urllib.parse import quote

import display

log = logging.getLogger("library")

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "checked_library.json")
LAPSE_DAYS = 180
DEFAULT_CHECKED_BY = "the site owner"

# The engine's own labels: what a locked answer may carry.
VERDICTS = display.SAVED_VERDICTS

# What the app shows for a verdict (app.VERDICT_LABELS, and app.FIRM_FALSE for a settled false). A test holds
# these equal to the app's own, so a served label cannot be one the app would never show.
LABELS = {"true": "Likely true", "false": "Likely false", "complicated": "It's complicated",
          "insufficient": "Not enough evidence"}
FIRM_FALSE = "False"
PACIFIC = ZoneInfo("America/Los_Angeles")

_DASH = re.compile("[–—]")
_TEXT = ("authority_name", "authority_sentence", "plain_answer")
# Everything the engine stores and _check_response reads for a saved answer.
_LOCKED_STRINGS = ("search_query", "tldr", "explanation", "still_open", "cached_at")


def enabled() -> bool:
    """On only when CHECKED_LIBRARY is exactly 1, true or yes (as TRUST_PROXY is)."""
    return os.environ.get("CHECKED_LIBRARY", "") in ("1", "true", "yes")


def _hidden_form(text) -> str:
    import db
    return db.normalize_claim(text)


def _hidden_forms() -> frozenset:
    return frozenset(_hidden_form(c) for c in display.HIDDEN_CLAIMS)


def _worded(line) -> bool:
    return any(ch.isalnum() for ch in str(line or ""))


def _read_on(value):
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def problems(entry) -> list:
    """What is wrong with one entry, by name; an empty list means it can be used."""
    if not isinstance(entry, dict):
        return ["not_an_object"]
    out = []
    claim = entry.get("claim")
    if not isinstance(claim, str) or not claim.strip():
        return ["no_claim"]
    if display.curated_wording(claim) != claim:
        out.append("not_a_curated_claim")
    if _hidden_form(claim) in _hidden_forms():
        out.append("hidden_claim")
    for k in _TEXT:
        v = entry.get(k)
        if not isinstance(v, str) or not _worded(v):
            out.append(f"empty_{k}")
        elif _DASH.search(v):
            out.append(f"dash_in_{k}")
    url = entry.get("authority_url")
    if not isinstance(url, str) or not url.startswith("https://") or len(url) < 12 or re.search(r"\s", url):
        out.append("authority_url_not_https")
    read_on = _read_on(entry.get("read_on"))
    if read_on is None:
        out.append("bad_read_on")
    elif read_on > datetime.now(PACIFIC).date():
        out.append("read_on_in_the_future")
    by = entry.get("checked_by", DEFAULT_CHECKED_BY)
    if not isinstance(by, str) or not _worded(by):
        out.append("bad_checked_by")
    has_served, has_locked = "served" in entry, "locked" in entry
    if has_served == has_locked:
        return out + ["need_exactly_one_of_served_or_locked"]
    if has_served:
        return out + _served_problems(claim, entry["served"])
    locked = entry.get("locked")
    if not isinstance(locked, dict):
        return out + ["no_locked_answer"]
    if locked.get("verdict") not in VERDICTS:
        out.append("unknown_verdict")
    for k in _LOCKED_STRINGS:
        if not isinstance(locked.get(k), str):
            out.append(f"locked_{k}_not_text")
    if not _worded(locked.get("tldr")) or not _worded(locked.get("still_open")):
        out.append("locked_answer_not_whole")
    if not isinstance(locked.get("studies"), list) or not isinstance(locked.get("cited_studies"), list):
        return out + ["locked_studies_unreadable"]
    if locked.get("breakdown") is not None and not isinstance(locked.get("breakdown"), dict):
        out.append("locked_breakdown_unreadable")
    if not out:
        out += display.indexing_problems(
            claim, locked["verdict"], locked["cited_studies"], locked["studies"],
            locked.get("breakdown"), locked["search_query"], locked["cached_at"])
    return out


# What the live result page's own JSON ("server-result") must carry for a claim locked from it. That payload is
# the answer AFTER the display-side steps (safety line joined to the short answer, shown label, fixed answer), so
# it is stored and served as it stands: nothing is run on it a second time.
_SERVED_TEXT = ("claim", "label", "tldr", "explanation", "still_open", "cached_at", "search_query_used",
                "share_url", "review_line")


def cited_of(served) -> list:
    """The PMIDs the served answer relied on, as its studies mark them."""
    return [s["pmid"] for s in served.get("studies") or [] if isinstance(s, dict) and s.get("cited_in_verdict")]


def _served_problems(claim, sv) -> list:
    if not isinstance(sv, dict):
        return ["served_not_an_object"]
    out = []
    for k in _SERVED_TEXT:
        if not isinstance(sv.get(k), str):
            out.append(f"served_{k}_not_text")
    if sv.get("claim") != claim:
        out.append("served_claim_differs")
    if sv.get("verdict") not in VERDICTS:
        out.append("unknown_verdict")
    if not _worded(sv.get("tldr")) or not _worded(sv.get("still_open")) or not _worded(sv.get("label")):
        out.append("served_answer_not_whole")
    if sv.get("typed") is not None:
        out.append("served_is_to_other_words")
    if "checked" in sv:
        out.append("served_already_checked")
    if not isinstance(sv.get("studies"), list) or not all(isinstance(s, dict) and s.get("pmid") for s in sv["studies"]):
        return out + ["served_studies_unreadable"]
    # Non-negotiable 2: an answer shown as checked rests on studies it was shown and cites at least one.
    if not sv["studies"]:
        out.append("served_no_studies")
    elif not cited_of(sv):
        out.append("served_no_cited_study")
    # The label is the one the app shows for the verdict, never another.
    ok_labels = {LABELS.get(sv.get("verdict"))} | ({FIRM_FALSE} if sv.get("verdict") == "false" else set())
    if isinstance(sv.get("label"), str) and sv["label"] not in ok_labels:
        out.append("served_label_not_the_apps")
    # Engine-written visible prose carries no em or en dash (study titles, journals and authors come from PubMed).
    for k in ("tldr", "still_open"):
        if isinstance(sv.get(k), str) and _DASH.search(sv[k]):
            out.append(f"dash_in_served_{k}")
    for k in ("evidence", "review_when"):
        if not isinstance(sv.get(k), dict):
            out.append(f"served_{k}_missing")
    if sv.get("breakdown") is not None and not isinstance(sv.get("breakdown"), dict):
        out.append("served_breakdown_unreadable")
    if not out:
        out += display.indexing_problems(claim, sv["verdict"], cited_of(sv), sv["studies"], sv.get("breakdown"),
                                         sv["search_query_used"], sv["cached_at"])
    return out


_loaded = {"state": (None, {})}


def entries(path=None) -> dict:
    """The usable entries by the curated claim's form. Read again when the file changes.
    A missing, unreadable or empty file is an empty library; nothing here raises."""
    path = path or PATH
    try:
        st = os.stat(path)
        key = (path, st.st_mtime_ns, st.st_size)
    except OSError:
        return {}
    state = _loaded["state"]
    if state[0] == key:
        return state[1]
    found = {}
    try:
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)
        if not isinstance(rows, list):
            raise ValueError("the file is not a list")
    except Exception as e:  # noqa: BLE001 — any failure, RecursionError and MemoryError included, is an empty library
        log.warning("Checked library not read (%s): %s", path, type(e).__name__)
        rows = []
    for i, row in enumerate(rows):
        form = None
        try:
            bad = problems(row)
            if not bad:
                form = display._claim_form(row["claim"])
                if form in found:
                    bad = ["duplicate_claim"]
        except Exception as e:  # noqa: BLE001 — a wrongly typed row is refused, never a crash
            bad = [f"unreadable_entry_{type(e).__name__}"]
        if bad:
            try:
                name = (row.get("claim") if isinstance(row, dict) else None) or "no claim"
            except Exception:  # noqa: BLE001
                name = "no claim"
            log.warning("Checked library entry %d refused (%s): %s", i, str(name)[:80], ", ".join(bad))
            continue
        found[form] = row
    # One swap, so no thread ever sees a new key with the old entries.
    _loaded["state"] = (key, found)
    return found


def _today(today=None) -> date:
    if today is None:
        return datetime.now(timezone.utc).date()
    return today.date() if isinstance(today, datetime) else today


def lapsed(entry, today=None) -> bool:
    return _today(today) > _read_on(entry["read_on"]) + timedelta(days=LAPSE_DAYS)


def lookup(claim, today=None, path=None):
    """The live entry for `claim`, or None: the setting is off, the claim is not
    one of the curated wordings (case, spacing and end punctuation aside), it has
    no entry, or its entry has lapsed (a lapsed entry is ignored entirely)."""
    if not enabled():
        return None
    wording = display.curated_wording(claim)
    if not wording:
        return None
    entry = entries(path).get(display._claim_form(wording))
    if entry is None or lapsed(entry, today):
        return None
    return entry


def lookup_fold(claim, today=None, path=None):
    """The live entry whose claim the engine's own fold (db.claim_fold, the one find_equivalent uses) counts as
    the same claim as `claim`, or None. No other matching: an empty fold matches nothing. Only live entries are
    considered, and entries are curated, never hidden, claims."""
    if not enabled():
        return None
    import db
    want = db.claim_fold(claim)
    if not want:
        return None
    for e in entries(path).values():
        if not lapsed(e, today) and db.claim_fold(e["claim"]) == want:
            return e
    return None


def live(today=None, path=None) -> list:
    """Every live entry (empty when the setting is off)."""
    if not enabled():
        return []
    return [e for e in entries(path).values() if not lapsed(e, today)]


def served(entry, base_url) -> dict | None:
    """The stored served payload, ready to send, or None for an entry locked from a database row.
    Only share_url is worked out again, because it carries this server's own address."""
    sv = entry.get("served")
    if sv is None:
        return None
    out = copy.deepcopy(sv)
    out["share_url"] = f"{base_url}/?q={quote(out['claim'])}"
    return out


def row(entry) -> dict:
    """The locked answer as db.get_cached_by_key returns a saved answer. For an entry locked from a served
    payload this is a stand-in with the payload's own words, used for the page's link preview and markup
    (the answer itself is served by `served`)."""
    sv = entry.get("served")
    if sv is not None:
        return {
            "claim_text": entry["claim"], "search_query": sv["search_query_used"], "verdict": sv["verdict"],
            "tldr": sv["tldr"], "explanation": sv["explanation"], "still_open": sv["still_open"],
            "breakdown": sv.get("breakdown"), "cited_studies": cited_of(sv), "studies": list(sv["studies"]),
            "cached_at": sv["cached_at"], "method_stamp": None,
        }
    k = entry["locked"]
    return {
        "claim_text": entry["claim"],
        "search_query": k["search_query"],
        "verdict": k["verdict"],
        "tldr": k["tldr"],
        "explanation": k["explanation"],
        "still_open": k["still_open"],
        "breakdown": k.get("breakdown"),
        "cited_studies": list(k["cited_studies"]),
        "studies": list(k["studies"]),
        "cached_at": k["cached_at"],
        "method_stamp": k.get("method_stamp"),
    }


def day_text(iso) -> str:
    d = _read_on(iso)
    return f"{d.day} {d:%b} {d.year}"


def checked_block(entry) -> dict:
    """What the page prints under the short answer for a locked claim."""
    return {
        "plain_answer": entry["plain_answer"],
        "authority_name": entry["authority_name"],
        "authority_url": entry["authority_url"],
        "read_on": entry["read_on"],
        "read_on_text": day_text(entry["read_on"]),
        "checked_by": entry.get("checked_by") or DEFAULT_CHECKED_BY,
    }


def checked_sentence(block) -> str:
    """The quiet line, as plain text (the shared text and the card)."""
    return f"Checked against {block['authority_name']} on {block['read_on_text']}."
