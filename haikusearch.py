"""
Optional Haiku search: Claude Haiku writes the PubMed queries and picks the
studies, in place of the engine's own search. OFF unless HAIKU_SEARCH is
exactly 1, true or yes. With it off nothing in this file runs.

The method is the one that was tested (QUEUE 18 and 19), not a new one: one
call writes up to 4 queries; the engine's own pubmed.search_pubmed (15 ids a
query) and pubmed.fetch_details read up to 40 distinct candidates, interleaved
across the queries; with fewer than 3 usable, one more round of queries, once;
one call sees each candidate's title, year, journal, publication types and the
first 1,200 characters of its abstract and keeps at most MAX_STUDIES, best
first. The prompts are the tested ones, word for word, in prompts/search_*.md.

Every way this can go wrong ends the same way: search() returns None, one line
is logged with the reason (never the key, never the claim), and the caller runs
the engine's own search for that check. See the reasons in FALLBACKS.

The key is HAIKU_SEARCH_API_KEY and nothing else. ANTHROPIC_API_KEY is not read
here: verdict.py uses that name to choose the model that reads the studies, and
setting the search key must never change that.

This file is not one of verdict.ANSWER_FILES, so adding it does not change the
method stamp and no saved answer is made again because of it.
"""

import concurrent.futures as cf
import contextvars
import json
import logging
import math
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import db
import pubmed

log = logging.getLogger("evident.haiku")

MODEL = "claude-haiku-5-5"
HERE = Path(__file__).resolve().parent

# Tested settings (the harness's config.py). No temperature: the API refuses
# one on this model. Thinking is adaptive; effort is the depth control.
QUERIES_STEP = {"max_tokens": 4000, "effort": "low"}
CHOOSE_STEP = {"max_tokens": 6000, "effort": "medium"}
MAX_QUERIES = 4
PER_QUERY_HITS = 15
MAX_CANDIDATES = 40
MIN_CANDIDATES = 3
ABSTRACT_CHARS = 1200

# Time: one Haiku call, and the whole Haiku path (its PubMed fetches included).
CALL_SECONDS = 12
PATH_SECONDS = 30

# Normal (not batch) Haiku price, US dollars per million tokens, as of
# 2026-11-03 (the harness's config.py). Change it here and only here.
PRICE_DATE = "2026-11-03"
PRICE_IN, PRICE_OUT, PRICE_CACHE_READ = 0.10, 0.50, 0.01
CACHE_WRITE_FACTOR = 1.25

# Worst case for one check: both query rounds and the choose call each spend
# their whole max_tokens, and the choose call reads 40 candidates of 1,200
# abstract characters plus headers (2.5 characters a token, deliberately
# pessimistic). Reserved before the path runs, settled to the real cost after.
_CHOOSE_IN_TOKENS = MAX_CANDIDATES * (ABSTRACT_CHARS + 500) / 2.5
WORST_CASE_USD = (2 * (QUERIES_STEP["max_tokens"] * PRICE_OUT + 2000 * PRICE_IN)
                  + CHOOSE_STEP["max_tokens"] * PRICE_OUT + _CHOOSE_IN_TOKENS * PRICE_IN) / 1e6

DEFAULT_DAILY_USD = 0.50

FALLBACKS = ("setting off", "no key", "spend guard", "guard database", "api error", "timeout",
             "unreadable reply", "no queries", "no candidates", "nothing kept", "error")

_QSCHEMA = {"type": "object", "properties": {"queries": {"type": "array", "items": {"type": "string"}}},
            "required": ["queries"], "additionalProperties": False}
_CSCHEMA = {"type": "object", "properties": {"keep": {"type": "array", "items": {"type": "integer"}},
                                             "why": {"type": "string"}},
            "required": ["keep", "why"], "additionalProperties": False}

_pool = cf.ThreadPoolExecutor(max_workers=8, thread_name_prefix="haiku-search")
_client = None
_client_key = None
_client_lock = threading.Lock()


class Fallback(Exception):
    """The Haiku path cannot give a list for this check. `reason` is one of FALLBACKS."""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(reason)
        self.reason = reason
        self.detail = detail


# ---- the setting and the key -----------------------------------------------------------

def enabled() -> bool:
    """On only when HAIKU_SEARCH is exactly 1, true or yes (any case, spaces ignored)."""
    return (os.environ.get("HAIKU_SEARCH") or "").strip().lower() in ("1", "true", "yes")


def _key() -> str | None:
    v = (os.environ.get("HAIKU_SEARCH_API_KEY") or "").strip()
    return None if not v or v.startswith("your_") else v


def disclosed() -> bool:
    """True when the claim can reach Anthropic through this feature: the setting
    is on and a key is present. The privacy page and the footer say so exactly then."""
    return enabled() and _key() is not None


def daily_cap_usd() -> float:
    """The daily cap. Anything that is not a finite number above zero (junk,
    empty, inf, nan, zero, negative) is the default: never unlimited, never a
    cap that quietly turns the feature off."""
    try:
        v = float((os.environ.get("HAIKU_SEARCH_DAILY_USD") or "").strip())
    except ValueError:
        return DEFAULT_DAILY_USD
    return v if math.isfinite(v) and v > 0 else DEFAULT_DAILY_USD


# ---- the spend guard -------------------------------------------------------------------

def pacific_day(now: datetime | None = None) -> str:
    """The calendar day in US Pacific time. Raises when the zone is unavailable,
    which the guard treats as a failure (no spend without a working guard)."""
    from zoneinfo import ZoneInfo
    return (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("America/Los_Angeles")).strftime("%Y-%m-%d")


def cost_usd(usage: dict) -> float:
    return (usage.get("input_tokens", 0) * PRICE_IN + usage.get("cache_read_tokens", 0) * PRICE_CACHE_READ
            + usage.get("cache_write_tokens", 0) * PRICE_IN * CACHE_WRITE_FACTOR
            + usage.get("output_tokens", 0) * PRICE_OUT) / 1e6


def _micro(usd: float) -> int:
    return int(round(usd * 1e6))


def _reserve() -> tuple[str, int]:
    """Atomically add the worst case for one check to today's total. Returns
    (day, reserved micro-dollars) when the total, that reserve included, is
    within the cap; otherwise gives it back and raises Fallback."""
    try:
        day = pacific_day()
        reserved = _micro(WORST_CASE_USD)
        total = db.spend_add(day, reserved)
    except Exception as e:  # noqa: BLE001
        raise Fallback("guard database", type(e).__name__) from None
    if total > _micro(daily_cap_usd()):
        try:
            db.spend_add(day, -reserved)
        except Exception as e:  # noqa: BLE001
            log.warning("Haiku search guard could not give back a reserve (%s)", type(e).__name__)
        raise Fallback("spend guard")
    return day, reserved


def _settle(day: str, reserved: int, spent_usd: float) -> None:
    """Replace the reserve with what was really spent. If this fails the reserve
    stays counted, which only errs toward spending less."""
    try:
        db.spend_add(day, _micro(spent_usd) - reserved)
    except Exception as e:  # noqa: BLE001
        log.warning("Haiku search guard could not settle its reserve (%s)", type(e).__name__)


# ---- the model calls -------------------------------------------------------------------

def _make_client(key: str):
    import anthropic
    return anthropic.Anthropic(api_key=key, max_retries=0)


def _client_for(key: str):
    global _client, _client_key
    with _client_lock:
        if _client is None or _client_key != key:
            _client, _client_key = _make_client(key), key
        return _client


def _usage_of(u) -> dict:
    g = lambda n: getattr(u, n, 0) or 0  # noqa: E731
    return {"input_tokens": g("input_tokens"), "cache_read_tokens": g("cache_read_input_tokens"),
            "cache_write_tokens": g("cache_creation_input_tokens"), "output_tokens": g("output_tokens")}


class _Run:
    """One check's Haiku path: its clock, its spend, its prompts."""

    def __init__(self, key: str, claim: str, deadline: float):
        self.key, self.claim, self.deadline = key, claim, deadline
        self.spent = 0.0
        self.sent_and_failed = False   # a call was sent and then failed or timed out
        self.lock = threading.Lock()

    def left(self) -> float:
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise Fallback("timeout")
        return left

    def call(self, system: str, user: str, schema: dict, step: dict) -> dict:
        import anthropic
        params = {"model": MODEL, "max_tokens": step["max_tokens"],
                  "messages": [{"role": "user", "content": user}],
                  "thinking": {"type": "adaptive"}, "system": system,
                  "output_config": {"effort": step["effort"],
                                    "format": {"type": "json_schema", "schema": schema}}}
        try:
            msg = _client_for(self.key).with_options(
                timeout=min(CALL_SECONDS, self.left()), max_retries=0).messages.create(**params)
        except anthropic.APITimeoutError:
            self.sent_and_failed = True   # it may have been billed: the whole reserve stays spent
            raise Fallback("timeout") from None
        except Exception as e:  # noqa: BLE001 - any API failure, non-200 and connection errors included
            self.sent_and_failed = True
            raise Fallback("api error", type(e).__name__) from None
        with self.lock:
            self.spent += cost_usd(_usage_of(msg.usage))
        if getattr(msg, "stop_reason", None) == "refusal":
            raise Fallback("unreadable reply")
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        try:
            d = json.loads(text.strip())
        except ValueError:
            raise Fallback("unreadable reply") from None
        if not isinstance(d, dict):
            raise Fallback("unreadable reply")
        return d


def _prompt(name: str) -> str:
    return (HERE / "prompts" / name).read_text(encoding="utf-8").strip()


def _queries(d: dict) -> list[str]:
    qs = d.get("queries")
    if not isinstance(qs, list):
        raise Fallback("unreadable reply")
    return [q for q in qs if isinstance(q, str) and q.strip()][:MAX_QUERIES]


def _gather(run: _Run, queries: list[str]):
    """Every query on PubMed (the engine's own search), interleaved, capped at
    40 distinct ids, fetched and parsed with the engine's own functions, the
    ones with an abstract kept, in that interleaved order."""
    futures = [pubmed._ahead(pubmed.search_pubmed, q, PER_QUERY_HITS) for q in queries]
    lists, failed = [], 0
    for q, f in zip(queries, futures):
        try:
            lists.append(f.result(timeout=run.left()) or [])
        except cf.TimeoutError:
            raise Fallback("timeout") from None
        except Exception:  # noqa: BLE001 - one query failing leaves the others
            lists.append([])
            failed += 1
        finally:
            pubmed._UNKNOWN_PHRASES.pop(q, None)
    if failed == len(queries):
        raise Fallback("error")
    merged, seen = [], set()
    for i in range(PER_QUERY_HITS):
        for ids in lists:
            if i < len(ids) and ids[i] not in seen:
                seen.add(ids[i])
                merged.append(ids[i])
    merged = merged[:MAX_CANDIDATES]
    found_by = {}      # the first query whose list holds the id
    for q, ids in zip(queries, lists):
        for p in ids:
            found_by.setdefault(p, q)
    run.left()
    recs = pubmed.fetch_details(merged) if merged else []
    order = {p: n for n, p in enumerate(merged)}
    # Nothing is reported to the reader's live log from here: an abandoned
    # Haiku path must leave no trace (search() reports once it has succeeded).
    return sorted(pubmed.usable(recs), key=lambda r: order.get(r["pmid"], 99)), found_by, len(merged)


def _block(n: int, r: dict) -> str:
    ab = (r.get("abstract") or "(no abstract)").strip()
    if len(ab) > ABSTRACT_CHARS:
        ab = ab[:ABSTRACT_CHARS] + "..."
    return (f"[{n}] {r.get('title')} ({r.get('year') or 'year unknown'}, {r.get('journal') or 'journal unknown'})\n"
            f"Type: {', '.join(r.get('publication_types') or []) or 'not specified'}\nAbstract: {ab}")


def _find(run: _Run, max_studies: int):
    """(studies, the query that found the top one, whether that is a round 2
    query, how many ids the searches sent back)."""
    claim = run.claim
    sysq = _prompt("search_queries.md")
    queries1 = _queries(run.call(sysq, f'Claim: "{claim}"', _QSCHEMA, QUERIES_STEP))
    if not queries1:
        raise Fallback("no queries")
    cands, found_by, returned = _gather(run, queries1)
    queries2 = []
    round1_empty = not cands
    if len(cands) < MIN_CANDIDATES:          # one more round, once
        sys2 = sysq + "\n\n" + _prompt("search_queries_round2.md")
        user = (f'Claim: "{claim}"\n\nQueries already tried (they returned {len(cands)} usable records):\n'
                + "\n".join("- " + q for q in queries1))
        queries2 = _queries(run.call(sys2, user, _QSCHEMA, QUERIES_STEP))
        cands, found_by, returned = _gather(run, queries1 + queries2)
    if not cands:
        raise Fallback("no candidates")
    user = (f'Claim: "{claim}"\n\nCandidates:\n\n' + "\n\n".join(_block(n, r) for n, r in enumerate(cands, 1)))
    d = run.call(_prompt("search_choose.md"), user, _CSCHEMA, CHOOSE_STEP)
    keep, seen = [], set()
    for n in d.get("keep") if isinstance(d.get("keep"), list) else []:
        if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= len(cands) and cands[n - 1]["pmid"] not in seen:
            seen.add(cands[n - 1]["pmid"])
            keep.append(cands[n - 1])
    if not keep:
        raise Fallback("nothing kept")
    keep = keep[:max_studies]
    top_query = found_by.get(keep[0]["pmid"]) or queries1[0]
    return keep, top_query, (top_query in queries2 and top_query not in queries1 and round1_empty), returned


# ---- the one entry point ---------------------------------------------------------------

def search(claim: str, max_studies: int, deadline: float | None = None):
    """
    (studies Haiku chose for `claim`, best first; the query that found the top
    one; whether that query came from round 2), or None when this check
    must use the engine's own search instead (one line is logged saying why).
    Never raises. `deadline` is the check's own overall limit (time.monotonic()),
    when it has one: the Haiku path never runs past it.
    """
    day = reserved = None
    run = future = None
    try:
        key = _key()
        if key is None:
            raise Fallback("no key")
        day, reserved = _reserve()
        end = time.monotonic() + PATH_SECONDS
        if deadline is not None:
            end = min(end, deadline)
        run = _Run(key, claim, end)
        ctx = contextvars.copy_context()
        future = _pool.submit(ctx.run, _find, run, max_studies)
        try:
            keep, query, broadened, returned = future.result(timeout=run.left())
        except cf.TimeoutError:
            raise Fallback("timeout") from None
        # Only now, with the path a success, does the reader's live log hear of it.
        told = pubmed.RETURNED.get()
        if told is not None and returned:
            told(returned)
        return keep, query, broadened
    except Fallback as f:
        log.warning("Haiku search fell back to the current search: %s%s", f.reason,
                    f" ({f.detail})" if f.detail else "")
    except Exception as e:  # noqa: BLE001 - nothing inside this path may fail a check
        log.warning("Haiku search fell back to the current search: error (%s)", type(e).__name__)
    finally:
        if reserved is not None:
            if run is not None and run.sent_and_failed:
                # A call was sent and failed: it may have been billed, so the
                # whole reserve for this check stays counted as spent.
                pass
            elif future is not None and not future.done():
                # Still running past its wait: it may yet spend, so the whole
                # reserve stays counted (this errs toward spending less).
                pass
            else:
                _settle(day, reserved, run.spent if run is not None else 0.0)
    return None
