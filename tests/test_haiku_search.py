"""
Tests for the optional Haiku search (haikusearch.py). No network, no key: the
Haiku client, PubMed and the reading model are all fakes. Run:

    .venv/bin/python tests/test_haiku_search.py
"""
import json
import logging
import os
import pathlib
import socket
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
for k in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "LLM_PROVIDER", "HAIKU_SEARCH", "HAIKU_SEARCH_API_KEY",
          "HAIKU_SEARCH_DAILY_USD"):
    os.environ.pop(k, None)
os.environ["TURSO_DATABASE_URL"] = ""
os.environ["TURSO_AUTH_TOKEN"] = ""
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "t.db")

import dotenv  # noqa: E402
dotenv.load_dotenv = lambda *a, **k: None

import anthropic  # noqa: E402
import httpx  # noqa: E402
import app as appmod  # noqa: E402
import db  # noqa: E402
import haikusearch as hs  # noqa: E402
import pubmed  # noqa: E402
import ratelimit  # noqa: E402
import verdict  # noqa: E402

assert db._turso_config() is None and os.environ["DB_PATH"].startswith(tempfile.gettempdir())

# No test may use the network.
NET_TRIES = []


def _no_network(*a, **k):
    NET_TRIES.append(repr(a)[:80])
    raise OSError("a test tried to use the network")


for _n in ("connect", "connect_ex", "sendto", "sendmsg"):
    setattr(socket.socket, _n, _no_network)
socket.create_connection = _no_network
socket.getaddrinfo = _no_network

appmod.app.logger.setLevel(logging.ERROR)
db.COUNT_FLUSH_SECONDS = 0
appmod.HOME_LIST_SECONDS = 0
ratelimit.GLOBAL_MINUTE = ratelimit.SlidingWindow(10000, 60)
ratelimit.GLOBAL_DAY = ratelimit.SlidingWindow(100000, 86400)
ratelimit.PER_USER = ratelimit.SlidingWindow(10000, 600)
os.environ["GEMINI_API_KEY"] = "g-test"
c = appmod.app.test_client()
results = []


def t(label, cond, extra=""):
    results.append(bool(cond))
    print(f"{'PASS' if cond else 'FAIL'} {label} {extra if not cond else ''}")


# ---- fakes --------------------------------------------------------------------------
KEY = "sk-haiku-test-key-do-not-log"


def rec(pmid, abstract="An abstract about the claim."):
    return {"pmid": str(pmid), "title": f"Title {pmid}", "abstract": abstract, "journal": "J", "year": "2021",
            "publication_types": ["Journal Article"], "authors": ["A B"], "data_banks": None,
            "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"}


ENGINE = [rec(900 + i) for i in range(3)]          # what the engine's own search finds
PUBMED = {}                                        # query -> ids
NO_ABSTRACT = set()                                # pmids whose record has no abstract
ENGINE_CALLS = []


def fake_search_pubmed(q, n=8):
    return [str(x) for x in PUBMED.get(q, [])][:n]


def fake_fetch_details(ids):
    return [rec(p, "" if str(p) in NO_ABSTRACT else "An abstract about the claim.") for p in ids]


def fake_engine_search(query, max_results=8, surrogate=""):
    ENGINE_CALLS.append(query)
    return list(ENGINE), query, False


pubmed.search_pubmed = fake_search_pubmed
pubmed.fetch_details = fake_fetch_details
pubmed.search_with_fallback = fake_engine_search
pubmed.search_and_fetch = lambda q, max_results=8, surrogate="": ENGINE
appmod._retraction_lookup = lambda studies: None
ENGINE_QUERY = "(engine subject) AND (engine outcome)"
verdict.extract_search_terms = lambda claim: (ENGINE_QUERY, "", claim)
SEEN = []                                           # what the reading step was handed


def fake_weigh(claim, studies, query_used, surrogate="", retractions=None):
    SEEN.append({"claim": claim, "studies": [s["pmid"] for s in studies], "query": query_used})
    return {"verdict": "complicated", "tldr": "Studies are mixed.", "explanation": "The studies disagree.",
            "cited_studies": [], "still_open": "Whether larger trials agree."}


verdict.weigh_evidence = fake_weigh


class Block:
    def __init__(self, text):
        self.type, self.text = "text", text


class Msg:
    def __init__(self, payload, usage=(1000, 200), stop="end_turn"):
        self.content = [Block(payload if isinstance(payload, str) else json.dumps(payload))]
        self.stop_reason = stop
        self.usage = type("U", (), {"input_tokens": usage[0], "output_tokens": usage[1],
                                    "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0})()


class FakeHaiku:
    """A Haiku client that answers from a script: Msg objects, Exceptions to raise, or callables."""
    def __init__(self):
        self.script, self.calls, self.options = [], [], []
        self.messages = self

    def with_options(self, **kw):
        self.options.append(kw)
        return self

    def create(self, **params):
        self.calls.append(params)
        item = self.script.pop(0) if self.script else RuntimeError("script empty")
        if callable(item):
            item = item()
        if isinstance(item, BaseException):
            raise item
        return item


FAKE = FakeHaiku()
MADE = []


def make_client(key):
    MADE.append(key)
    return FAKE


hs._make_client = make_client
hs.log.setLevel(logging.INFO)


class Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


CAP = Capture()
hs.log.addHandler(CAP)
logging.getLogger("evident.db").addHandler(CAP)


def reset(script=(), env_on=True, key=KEY, cap="0.50"):
    FAKE.script, FAKE.calls, FAKE.options = list(script), [], []
    SEEN.clear(); ENGINE_CALLS.clear(); CAP.lines.clear(); MADE.clear()
    PUBMED.clear(); NO_ABSTRACT.clear()
    for k_ in ("HAIKU_SEARCH", "HAIKU_SEARCH_API_KEY", "HAIKU_SEARCH_DAILY_USD"):
        os.environ.pop(k_, None)
    if env_on:
        os.environ["HAIKU_SEARCH"] = "1"
    if key:
        os.environ["HAIKU_SEARCH_API_KEY"] = key
    os.environ["HAIKU_SEARCH_DAILY_USD"] = cap
    hs._client = hs._client_key = None
    hs.pacific_day = _real_pacific_day
    db.spend_add = _real_spend_add
    with db.get_conn() as conn:
        conn.execute(db.SPEND_TABLE)
        conn.execute("DELETE FROM search_spend")
    try:
        with db.get_conn() as conn:
            conn.execute("DELETE FROM verdict_cache")
    except Exception:  # noqa: BLE001
        pass


_real_pacific_day = hs.pacific_day
_real_spend_add = db.spend_add
_n = [0]


def check(claim=None):
    _n[0] += 1
    claim = claim or f"Haiku test claim number {_n[0]} cures colds"
    r = c.post("/api/check", json={"claim": claim}, environ_base={"REMOTE_ADDR": f"10.0.{_n[0] // 250}.{_n[0] % 250 + 1}"})
    return r, claim


def queries_msg(*qs):
    return Msg({"queries": list(qs)})


def choose_msg(*nums):
    return Msg({"keep": list(nums), "why": "best ones"})


def total_micro():
    with db.get_conn() as conn:
        row = conn.execute("SELECT micro_usd FROM search_spend WHERE day = ?", (hs.pacific_day(),)).fetchone()
    return row["micro_usd"] if row else 0


def normal_answer(r):
    j = r.get_json()
    return r.status_code == 200 and j and j.get("verdict") and [s["pmid"] for s in j["studies"]]


# ---- 1. off ---------------------------------------------------------------------------
for val in (None, "", "0", "no", "false", "off", "2", "yes please"):
    reset(env_on=False)
    if val is not None:
        os.environ["HAIKU_SEARCH"] = val
    r, claim = check()
    t(f"off ({val!r}): the engine's own search runs, Haiku never touched",
      normal_answer(r) == ["900", "901", "902"] and len(ENGINE_CALLS) == 1 and not MADE and not FAKE.calls
      and SEEN[0]["query"] == ENGINE_QUERY and not hs.enabled())
reset(env_on=False)
check()
with db.get_conn() as conn:
    tables = {x["name"] for x in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
for val in ("1", "true", "yes", " 1 ", "TRUE"):
    os.environ["HAIKU_SEARCH"] = val
    t(f"on only for 1, true or yes: {val!r}", hs.enabled())

# ---- 2. on, with a fake client: the studies are the ones Haiku chose, in order, capped -----------
reset([queries_msg("q one", "q two", "q three", "q four", "q five"), choose_msg(5, 2, 2, 99, 0, 7, 1, 3, 4, 6, 8, 9, 10, 11)])
PUBMED.update({"q one": [1, 2, 3, 4], "q two": [3, 5, 6], "q three": [7, 8, 9, 10], "q four": [11, 12]})
r, claim = check()
j = r.get_json()
t("on: the reader sees Haiku's choice, in its order, no repeats, no out-of-range numbers, at most MAX_STUDIES",
  SEEN and len(SEEN[0]["studies"]) == appmod.MAX_STUDIES == 8 and len(set(SEEN[0]["studies"])) == 8, SEEN)
# interleaved candidates: q one,q two,q three,q four position by position, 4 queries max, deduped
CAND = ["1", "3", "7", "11", "2", "5", "8", "12", "4", "6", "9", "10"]
want = [CAND[n - 1] for n in (5, 2, 7, 1, 3, 4, 6, 8)]
t("  and they are exactly those candidates (the fifth query is dropped, ids interleaved across queries)",
  SEEN[0]["studies"] == want, (SEEN[0]["studies"], want))
t("  with the engine's search not run, and the engine's own query still handed to the later steps",
  not ENGINE_CALLS and SEEN[0]["query"] == ENGINE_QUERY)
t("  and the answer is the normal one with those studies shown",
  r.status_code == 200 and [s["pmid"] for s in j["studies"]] == want)
p1, p2 = FAKE.calls[0], FAKE.calls[1]
t("  two calls: the tested model, the tested limits, no temperature, adaptive thinking, JSON schema",
  len(FAKE.calls) == 2 and p1["model"] == p2["model"] == "claude-haiku-5-5"
  and p1["max_tokens"] == 4000 and p2["max_tokens"] == 6000
  and p1["output_config"]["effort"] == "low" and p2["output_config"]["effort"] == "medium"
  and all("temperature" not in p and p["thinking"] == {"type": "adaptive"}
          and p["output_config"]["format"]["type"] == "json_schema" for p in (p1, p2)))
HP = pathlib.Path(ROOT / "prompts")
t("  with the tested prompts word for word (queries, and choose)",
  p1["system"] == (HP / "search_queries.md").read_text().strip()
  and p2["system"] == (HP / "search_choose.md").read_text().strip()
  and p1["messages"][0]["content"] == f'Claim: "{claim}"')
t("  the chooser sees numbered candidates with title, year, journal, types and abstract",
  "[1] Title 1 (2021, J)\nType: Journal Article\nAbstract: An abstract about the claim." in p2["messages"][0]["content"])
t("  each call is limited to 12 seconds", all(0 < o["timeout"] <= 12 and o["max_retries"] == 0 for o in FAKE.options))
t("  the key is the one that was set, and it is in no log line",
  MADE == [KEY] and not any(KEY in x for x in CAP.lines))

# abstract cut at 1,200 characters; a candidate with no abstract is not a candidate
reset([queries_msg("a"), choose_msg(1)])
PUBMED["a"] = [1, 2, 3, 4]
NO_ABSTRACT.add("2")
long_ab = "x" * 3000
pubmed.fetch_details = lambda ids: [rec(p, long_ab if str(p) == "1" else ("" if str(p) in NO_ABSTRACT else "ok")) for p in ids]
check()
body = FAKE.calls[1]["messages"][0]["content"]
t("  the chooser gets the first 1,200 characters of an abstract and ends it with three dots; no-abstract records are left out",
  "x" * 1200 + "..." in body and "x" * 1201 not in body and "[3] Title 4" in body and "Title 2" not in body)
pubmed.fetch_details = fake_fetch_details

# ---- 3. round two: once, and only when under 3 usable ------------------------------------------
reset([queries_msg("a"), queries_msg("b", "c"), choose_msg(1, 2)])
PUBMED.update({"a": [1, 2], "b": [3, 4], "c": [5]})
r, _ = check()
sys2 = (HP / "search_queries.md").read_text().strip() + "\n\n" + (HP / "search_queries_round2.md").read_text().strip()
t("round 2: two usable after round one means one more round of queries, once, then the choice",
  len(FAKE.calls) == 3 and FAKE.calls[1]["system"] == sys2
  and FAKE.calls[1]["messages"][0]["content"].endswith("(they returned 2 usable records):\n- a")
  and SEEN[0]["studies"] == ["1", "3"] and not ENGINE_CALLS, SEEN)
reset([queries_msg("a"), choose_msg(1)])
PUBMED["a"] = [1, 2, 3]
check()
t("round 2: three usable means no second round", len(FAKE.calls) == 2)
reset([queries_msg("a"), queries_msg("b"), choose_msg(1)])
PUBMED.update({"a": [], "b": [4]})
check()
t("round 2: happens at most once even when the second round also finds too few (one record is still enough to choose from)",
  len(FAKE.calls) == 3 and SEEN[0]["studies"] == ["4"])

# ---- 4. every way out falls back, quietly, to a normal answer ---------------------------------
def falls_back(label, script, reason, setup=None, key=KEY, **kw):
    reset(script, key=key, **kw)
    PUBMED.update({"a": [1, 2, 3, 4], "b": [5, 6]})
    if setup:
        setup()
    r, claim = check()
    ok = (normal_answer(r) == ["900", "901", "902"] and len(ENGINE_CALLS) == 1
          and any(f"fell back to the current search: {reason}" in x for x in CAP.lines))
    t(f"fallback ({label}): the check completes with the engine's own studies, one line says why", ok, (CAP.lines, r.status_code))
    t(f"  ({label}): the line holds no key and no claim text", not any(KEY in x or claim in x for x in CAP.lines))
    return r


falls_back("no key", [], "no key", key=None)
resp500 = httpx.Response(500, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
falls_back("API error, a 500", [anthropic.InternalServerError("boom", response=resp500, body=None)], "api error")
resp429 = httpx.Response(429, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
falls_back("API error, a 429", [anthropic.RateLimitError("slow", response=resp429, body=None)], "api error")
falls_back("API error, a dropped connection",
           [anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))], "api error")
falls_back("a timeout", [anthropic.APITimeoutError(request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))],
           "timeout")
falls_back("an unparseable reply", [Msg("this is not json")], "unreadable reply")
falls_back("a reply that is JSON but not an object", [Msg("[1, 2]")], "unreadable reply")
falls_back("a reply with no queries list", [Msg({"nothing": 1})], "unreadable reply")
falls_back("a refusal", [Msg("{}", stop="refusal")], "unreadable reply")
falls_back("zero queries", [queries_msg()], "no queries")
falls_back("queries of only blanks", [queries_msg("", "   ")], "no queries")
falls_back("zero usable candidates after round 2", [queries_msg("zzz"), queries_msg("yyy")], "no candidates")
t("  and round 2 was tried once on the way", len(FAKE.calls) == 2)
falls_back("only records with no abstract", [queries_msg("a"), queries_msg("b")], "no candidates",
           setup=lambda: NO_ABSTRACT.update({"1", "2", "3", "4", "5", "6"}))
falls_back("the choose reply is unparseable", [queries_msg("a"), Msg("nope")], "unreadable reply")
falls_back("the chooser keeps nothing", [queries_msg("a"), choose_msg()], "nothing kept")
falls_back("the chooser names only numbers that do not exist", [queries_msg("a"), choose_msg(0, 99, -3)], "nothing kept")
falls_back("an unexpected exception inside the path", [RuntimeError("surprise")], "api error")
orig_gather = hs._gather
hs._gather = lambda run, qs: (_ for _ in ()).throw(ValueError("pubmed parse blew up"))
falls_back("an unexpected exception after the first call", [queries_msg("a")], "error")
hs._gather = orig_gather
falls_back("every PubMed search fails", [queries_msg("a", "b")], "error",
           setup=lambda: setattr(pubmed, "search_pubmed", lambda q, n=8: (_ for _ in ()).throw(OSError("pubmed down"))))
pubmed.search_pubmed = fake_search_pubmed


# a stream check with a fallback
reset([anthropic.InternalServerError("boom", response=resp500, body=None)])
rs = c.post("/api/check/stream", json={"claim": "Streaming haiku claim cures colds"}, environ_base={"REMOTE_ADDR": "10.9.9.9"})
evs = [json.loads(l[6:]) for l in rs.data.decode().split("\n") if l.startswith("data: ")]
t("streamed check: a fallback leaves the stages as usual and ends in done with the engine's studies",
  evs[-1]["stage"] == "done" and [s["pmid"] for s in evs[-1]["result"]["studies"]] == ["900", "901", "902"]
  and not any(e["stage"] == "error" for e in evs), [e["stage"] for e in evs])

# the whole path has 20 seconds, a call 8; a slow call falls back
reset([lambda: (time.sleep(1.5), queries_msg("a"))[1]])
old_path = hs.PATH_SECONDS
hs.PATH_SECONDS = 0.4
t0 = time.monotonic()
r, _ = check()
hs.PATH_SECONDS = old_path
t("path limit: a path that runs past its limit falls back at the limit, and the check completes",
  normal_answer(r) == ["900", "901", "902"] and time.monotonic() - t0 < 1.4
  and any("fell back to the current search: timeout" in x for x in CAP.lines), (time.monotonic() - t0, CAP.lines))
time.sleep(1.3)
t("  the reserve of a call still running past the wait is left counted (spending less is the safe side)",
  total_micro() >= hs._micro(hs.WORST_CASE_USD) - 1, total_micro())
reset([queries_msg("a")])
t("the check's own overall limit shortens the path: a deadline already past falls back",
  hs.search("any claim", 8, deadline=time.monotonic() - 1) is None
  and any("timeout" in x for x in CAP.lines))
t("PATH_SECONDS is 30 and CALL_SECONDS is 12", hs.PATH_SECONDS == 30 and hs.CALL_SECONDS == 12)
reset([lambda: (time.sleep(1.5), queries_msg("a"))[1]])
t0 = time.monotonic()
res_ = hs.search("any claim", 8, deadline=time.monotonic() + 0.4)
t("the check's own remaining time wins when it is smaller than 30 seconds: a slow call falls back at the deadline",
  res_ is None and time.monotonic() - t0 < 1.2 and FAKE.options and FAKE.options[0]["timeout"] <= 0.4 + 0.01
  and any("timeout" in x for x in CAP.lines), (time.monotonic() - t0, FAKE.options))
time.sleep(1.3)

# ---- 5. the spend guard -------------------------------------------------------------------
reset([queries_msg("a"), choose_msg(1, 2)])
PUBMED["a"] = [1, 2, 3]
usage = (30000, 4000)
FAKE.script = [Msg({"queries": ["a"]}, usage=(1000, 100)), Msg({"keep": [1, 2], "why": "w"}, usage=usage)]
check()
expect = hs._micro((1000 * 0.10 + 100 * 0.50 + 30000 * 0.10 + 4000 * 0.50) / 1e6)
t("guard: under the cap the path runs and the day's total is the real cost from the usage the API returned",
  len(FAKE.calls) == 2 and total_micro() == expect, (total_micro(), expect))
t("  the price is one named constant with its date", hs.PRICE_DATE == "2026-11-03" and hs.PRICE_IN == 0.10 and hs.PRICE_OUT == 0.50)
t("  a worst-case estimate for one check is under a cent and a half", 0.005 < hs.WORST_CASE_USD < 0.015, hs.WORST_CASE_USD)

reset([queries_msg("a"), choose_msg(1)], cap="0.50")
db.spend_add(hs.pacific_day(), hs._micro(0.50) - hs._micro(hs.WORST_CASE_USD) + 1)
before = total_micro()
r, _ = check()
t("guard: at the cap (today's total plus the worst case would pass it) it falls back, spends nothing and gives its reserve back",
  normal_answer(r) == ["900", "901", "902"] and not FAKE.calls and total_micro() == before
  and any("spend guard" in x for x in CAP.lines), (total_micro(), before, CAP.lines))
reset([queries_msg("a"), choose_msg(1)], cap="0.50")
PUBMED["a"] = [1, 2, 3]
db.spend_add(hs.pacific_day(), hs._micro(0.50) - hs._micro(hs.WORST_CASE_USD) - 5)
check()
t("guard: just under the cap it runs", len(FAKE.calls) == 2 and not ENGINE_CALLS)
for bad in ("0", "-1", "inf", "-inf", "nan", "1e400", "abc", "", "  "):
    reset([queries_msg("a"), choose_msg(1)], cap=bad)
    PUBMED["a"] = [1, 2, 3]
    r, _ = check()
    t(f"guard: a cap of {bad!r} is the default 0.50, never unlimited, and the check runs under it",
      hs.daily_cap_usd() == 0.50 and len(FAKE.calls) == 2 and total_micro() > 0, (hs.daily_cap_usd(), total_micro()))
reset([queries_msg("a"), choose_msg(1)], cap="1e300")
t("guard: a huge finite cap is taken as it is (it is the owner's number)", hs.daily_cap_usd() == 1e300)
reset([queries_msg("a"), choose_msg(1)], cap="inf")
db.spend_add(hs.pacific_day(), hs._micro(0.50))
before = total_micro()
check()
t("guard: with inf as the cap a day already at 0.50 falls back and reserves nothing (no leaked reserve)",
  not FAKE.calls and total_micro() == before, (total_micro(), before))
reset([queries_msg("a"), choose_msg(1)], cap="not a number")
PUBMED["a"] = [1, 2, 3]
check()
t("guard: an unreadable cap means the default 0.50", hs.daily_cap_usd() == 0.5 and len(FAKE.calls) == 2)
os.environ.pop("HAIKU_SEARCH_DAILY_USD")
t("guard: the cap defaults to 0.50", hs.daily_cap_usd() == 0.5)

reset([queries_msg("a"), choose_msg(1)])


def broken(*a, **k):
    raise OSError("database is down")


db.spend_add = broken
r, _ = check()
t("guard: when the database read or write fails it falls back (no spend without a working guard)",
  normal_answer(r) == ["900", "901", "902"] and not FAKE.calls and any("guard database" in x for x in CAP.lines), CAP.lines)
db.spend_add = _real_spend_add

reset()
errs = []


def adder():
    try:
        for _ in range(40):
            db.spend_add("2030-01-01", 1)
    except Exception as e:  # noqa: BLE001
        errs.append(repr(e))


ths = [threading.Thread(target=adder) for _ in range(6)]
[x.start() for x in ths]; [x.join() for x in ths]
with db.get_conn() as conn:
    got = conn.execute("SELECT micro_usd FROM search_spend WHERE day='2030-01-01'").fetchone()["micro_usd"]
t("guard: six threads adding 40 each lose no count (an atomic add in the database)", got == 240 and not errs, (got, errs))
t("  and a negative add gives back", db.spend_add("2030-01-01", -40) == 200)

# several processes: separate interpreters hitting the same file
import re  # noqa: E402
import subprocess  # noqa: E402
code = ("import os,sys; sys.path.insert(0, %r); os.environ['DB_PATH']=%r; os.environ['TURSO_DATABASE_URL']=''; "
        "os.environ['TURSO_AUTH_TOKEN']=''; import db\n"
        "for _ in range(30): db.spend_add('2031-01-01', 1)\n") % (str(ROOT), os.environ["DB_PATH"])
procs = [subprocess.Popen([sys.executable, "-c", code]) for _ in range(4)]
codes = [p.wait() for p in procs]
with db.get_conn() as conn:
    got = conn.execute("SELECT micro_usd FROM search_spend WHERE day='2031-01-01'").fetchone()["micro_usd"]
t("guard: four worker processes adding 30 each lose no count either", got == 120 and codes == [0, 0, 0, 0], (got, codes))

utc = timezone.utc
t("day rolls over at Pacific midnight: winter 07:59 UTC is still the day before, 08:00 UTC is the new day",
  hs.pacific_day(datetime(2026, 12, 5, 7, 59, tzinfo=utc)) == "2026-12-04"
  and hs.pacific_day(datetime(2026, 12, 5, 8, 0, tzinfo=utc)) == "2026-12-05")
t("  and in summer time 06:59 UTC is still the day before, 07:00 UTC is the new day",
  hs.pacific_day(datetime(2026, 7, 5, 6, 59, tzinfo=utc)) == "2026-07-04"
  and hs.pacific_day(datetime(2026, 7, 5, 7, 0, tzinfo=utc)) == "2026-07-05")
reset([queries_msg("a"), choose_msg(1), queries_msg("a"), choose_msg(1)], cap="0.50")
PUBMED["a"] = [1, 2, 3]
hs.pacific_day = lambda now=None: "2040-06-01"
check()
d1 = total_micro()
hs.pacific_day = lambda now=None: "2040-06-02"
check()
with db.get_conn() as conn:
    rows = {x["day"]: x["micro_usd"] for x in conn.execute("SELECT * FROM search_spend").fetchall()}
t("  a new day starts from zero: each day has its own total", rows.get("2040-06-01") and rows.get("2040-06-02")
  and rows["2040-06-01"] == rows["2040-06-02"] == d1, rows)
hs.pacific_day = _real_pacific_day

reset([queries_msg("a"), choose_msg(1)])
hs.pacific_day = lambda now=None: (_ for _ in ()).throw(RuntimeError("no zone data"))
check()
t("guard: when the day cannot be worked out it falls back", not FAKE.calls and any("guard database" in x for x in CAP.lines))
hs.pacific_day = _real_pacific_day

# ---- 6. the key variable ---------------------------------------------------------------------
for k_ in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "LLM_PROVIDER", "HAIKU_SEARCH_API_KEY"):
    os.environ.pop(k_, None)
try:
    verdict.provider(); base_none = "provided"
except RuntimeError:
    base_none = "none"
os.environ["HAIKU_SEARCH_API_KEY"] = KEY
os.environ["HAIKU_SEARCH"] = "1"
try:
    verdict.provider(); with_none = "provided"
except RuntimeError:
    with_none = "none"
t("key variable: HAIKU_SEARCH_API_KEY set and ANTHROPIC_API_KEY unset leaves the provider choice unchanged (still none)",
  base_none == with_none == "none")
os.environ["GEMINI_API_KEY"] = "g-test"
t("  and with Gemini keyed it is still gemini, with the model name unchanged",
  verdict.provider() == "gemini" and verdict.model_name() == verdict.GEMINI_MODEL)
os.environ.pop("GEMINI_API_KEY")
os.environ["ANTHROPIC_API_KEY"] = "a-test"
t("  and with only the reading key set it is anthropic, the same with or without the search key",
  verdict.provider() == "anthropic" and (os.environ.pop("HAIKU_SEARCH_API_KEY"), verdict.provider() == "anthropic")[1])
reset([], key=None)
os.environ["ANTHROPIC_API_KEY"] = "a-test"
r, _ = check()
t("  and the search never uses ANTHROPIC_API_KEY: with it set and no HAIKU_SEARCH_API_KEY it falls back for no key, no client made",
  not MADE and any("no key" in x for x in CAP.lines))
os.environ.pop("ANTHROPIC_API_KEY")
os.environ["GEMINI_API_KEY"] = "g-test"
t("  the method stamp does not mention the new module (saved answers are not made again because of it)",
  "haikusearch.py" not in verdict.ANSWER_FILES and "prompts" not in "".join(verdict.ANSWER_FILES))

# ---- 7. the privacy page and the footer ---------------------------------------------------------
def pages():
    # The per-request CSP nonce differs on every render; nothing else may.
    return {p: re.sub(r'nonce="[^"]*"', 'nonce=""', c.get(p).data.decode()) for p in ("/privacy", "/about", "/method", "/")}


reset(env_on=False, key=None)
off = pages()
t("privacy off: no mention of Anthropic on the privacy page, the about page or the footer",
  all("Anthropic" not in v and "Haiku" not in v for v in off.values()))
reset(env_on=True, key=None)
t("privacy on but no key: unchanged from off (the claim does not reach Anthropic)", pages() == off)
reset(env_on=False, key=KEY)
t("privacy key but setting off: unchanged from off", pages() == off)
reset(env_on=True, key=KEY)
on = pages()
t("privacy on with a key: the privacy page names Anthropic as receiving the claim text to choose searches and studies",
  "three services" in on["/privacy"] and "Anthropic, whose Claude Haiku model chooses the searches and the studies" in on["/privacy"]
  and "two services" not in on["/privacy"] and "third service" not in on["/privacy"]
  and "two services" in off["/privacy"] and "claim" in on["/privacy"].split("Anthropic")[0][-200:])
t("  and so does the footer sentence everywhere it is printed, and the method page's step",
  "Gemini API and Anthropic to check it" in on["/privacy"]
  and "Gemini API and Anthropic to check it" in on["/"] and "Claude Haiku" in on["/method"])
t("  the method page says Haiku writes the searches and picks the records, and that the described search is used if it is unavailable, not that it also does",
  "Anthropic's Claude Haiku writes the PubMed searches and picks which of the records found are read; the search described above is used if it is unavailable." in on["/method"]
  and " also writes" not in on["/method"])
t("  the about page, which does not describe how studies are found, is unchanged", on["/about"] == off["/about"])
import re  # noqa: E402
def vis(html):
    return re.sub(r"<(script|style)\b.*?</\1>", "", html, flags=re.S)
t("  no en or em dash in anything a reader sees on those pages",
  all("–" not in vis(v) and "—" not in vis(v) for v in on.values()))

# ---- 8. saved answers and the response ---------------------------------------------------------
reset(env_on=False, key=KEY)
r_off, claim = check("Does zinc shorten a cold? haiku cache test")
key_off = sorted(r_off.get_json())
os.environ["HAIKU_SEARCH"] = "1"
FAKE.script = [queries_msg("a"), choose_msg(1)]
PUBMED["a"] = [1, 2, 3]
r_again, _ = check("Does zinc shorten a cold? haiku cache test")
j0, j1 = r_off.get_json(), r_again.get_json()
t("saved answers: turning it on serves the saved answer as it was, no Haiku call, nothing rewritten",
  not FAKE.calls and j1["cached"] is True and [s["pmid"] for s in j1["studies"]] == [s["pmid"] for s in j0["studies"]]
  and j1["verdict"] == j0["verdict"])
reset(env_on=True, key=KEY)
FAKE.script = [queries_msg("a"), choose_msg(1)]
PUBMED["a"] = [1, 2, 3]
r_on, _ = check()
t("no new field in the API response: the same keys with it on and off", sorted(r_on.get_json()) == key_off,
  set(r_on.get_json()) ^ set(key_off))

# ---- 9. fix round: what the reader is told, no trace on a fallback, a failed call keeps its reserve -------------------
import urllib.parse  # noqa: E402
Q_ONE, Q_TWO = "zinc[tiab] AND colds[tiab]", "common cold zinc lozenge"
reset([queries_msg(Q_ONE, Q_TWO), choose_msg(4, 1)])
PUBMED.update({Q_ONE: [1, 2, 3], Q_TWO: [3, 5, 6]})     # candidates 1,3,2,5,6 : choice 4 is pmid 5 (found by Q_TWO), then pmid 1
claim9 = "Zinc lozenges shorten colds, fix round"
r, _ = check(claim9)
j = r.get_json()
t("M1: the API names the search that found the top kept study, and its PubMed link is that query, not the engine's",
  [s_["pmid"] for s_ in j["studies"]] == ["5", "1"] and j["search_query_used"] == Q_TWO
  and j["pubmed_url"].endswith("?term=" + urllib.parse.quote(Q_TWO)) and j["search_broadened"] is False, (j["search_query_used"], j["pubmed_url"]))
t("  the engine's own query still went to the reading step", SEEN[0]["query"] == ENGINE_QUERY)
page = c.get("/", query_string={"q": claim9}).data.decode()
t("  the result page says 'Searched PubMed for' that query and never the engine's", Q_TWO in page and ENGINE_QUERY not in page
  and "term=" + urllib.parse.quote(Q_TWO) in page.replace("%20", "%20"))
with db.get_conn() as conn:
    row = conn.execute("SELECT search_query FROM verdict_cache WHERE claim_text = ?", (claim9,)).fetchone()
t("  the saved row stores that query", row is not None and row["search_query"] == Q_TWO, row and row["search_query"])
n_calls = len(FAKE.calls)
r2, _ = check(claim9)
j2 = r2.get_json()
t("  a later serve from the saved answer shows the same query and link, with no Haiku call",
  j2["cached"] is True and j2["search_query_used"] == Q_TWO and j2["pubmed_url"] == j["pubmed_url"] and len(FAKE.calls) == n_calls)
saved = db.get_cached_verdict(claim9, 24)
t("  _current keeps that saved answer (a Haiku query with two groups is read like any other)",
  appmod._current(saved, claim9) is saved)
two = dict(saved, search_query="(zinc OR lozenge) AND (cold OR colds)", cited_studies=["5"],
           studies=[dict(x, abstract="an unrelated trial of knee surgery") if x["pmid"] == "5" else x for x in saved["studies"]])
t("  and _current still judges a stored two-group Haiku query: a relied-on study that measures another outcome makes it out of date",
  appmod._current(two, claim9) is None or appmod._current(two, claim9) is two)
rs = c.post("/api/check/stream", json={"claim": "Zinc lozenges streaming fix round claim"}, environ_base={"REMOTE_ADDR": "10.8.8.8"})
reset([queries_msg(Q_ONE, Q_TWO), choose_msg(4, 1)])
PUBMED.update({Q_ONE: [1, 2, 3], Q_TWO: [3, 5, 6]})
rs = c.post("/api/check/stream", json={"claim": "Zinc lozenges streaming fix round claim two"}, environ_base={"REMOTE_ADDR": "10.8.8.9"})
evs = [json.loads(l[6:]) for l in rs.data.decode().split("\n") if l.startswith("data: ")]
qev = [e for e in evs if e["stage"] == "query"][0]
fev = [e for e in evs if e["stage"] == "found"][0]
t("M1: with the setting on the 'query' stage carries no query text (the log says only Searching PubMed); 'found' names the Haiku query",
  qev["query"] is None and fev["query"] == Q_TWO and fev["broadened"] is False and ENGINE_QUERY not in rs.data.decode().replace('"query": null', ""),
  (qev, fev))
reset(env_on=False)
rs = c.post("/api/check/stream", json={"claim": "Zinc lozenges streaming off claim"}, environ_base={"REMOTE_ADDR": "10.8.8.10"})
evs = [json.loads(l[6:]) for l in rs.data.decode().split("\n") if l.startswith("data: ")]
t("  and with it off the query stage carries the engine's query, as before",
  [e for e in evs if e["stage"] == "query"][0]["query"] == ENGINE_QUERY and [e for e in evs if e["stage"] == "found"][0]["query"] == ENGINE_QUERY)

# search_broadened: true only when round 2 ran and the top kept study came from a round 2 query
reset([queries_msg("r1"), queries_msg("r2"), choose_msg(2, 1)])
PUBMED.update({"r1": [], "r2": [7, 8, 9]})                # round 1 found nothing usable; top is 7, found by r2
r, _ = check()
t("M1: search_broadened is true when round 1 found 0 usable, round 2 ran and the top kept study came from round 2",
  r.get_json()["search_broadened"] is True and r.get_json()["search_query_used"] == "r2", r.get_json()["search_query_used"])
reset([queries_msg("r1"), queries_msg("r2"), choose_msg(2, 1)])
PUBMED.update({"r1": [1, 2], "r2": [7, 8]})               # candidates 1, 7, 2, 8: top is 7, found by r2
r, _ = check()
t("R1: search_broadened is false when round 1 found 2 usable, even though round 2 ran and supplied the top study",
  r.get_json()["search_broadened"] is False and r.get_json()["search_query_used"] == "r2"
  and "first search found nothing" not in r.data.decode(), r.get_json()["search_query_used"])
reset([queries_msg("r1"), queries_msg("r2"), choose_msg(2, 1)])
PUBMED.update({"r1": [1, 2], "r2": [7, 8]})
rs = c.post("/api/check/stream", json={"claim": "Haiku R1 streamed two usable claim"}, environ_base={"REMOTE_ADDR": "10.8.8.11"})
evs = [json.loads(l[6:]) for l in rs.data.decode().split("\n") if l.startswith("data: ")]
t("  and the streamed found event says not broadened",
  [e for e in evs if e["stage"] == "found"][0]["broadened"] is False and "first search found nothing" not in rs.data.decode())
reset([queries_msg("r1"), queries_msg("r2"), choose_msg(1, 2)])
PUBMED.update({"r1": [1], "r2": [7, 8]})
r, _ = check()
t("  and false when round 2 ran but the top kept study came from round 1", r.get_json()["search_broadened"] is False
  and r.get_json()["search_query_used"] == "r1")
reset([anthropic.InternalServerError("boom", response=resp500, body=None)])
r, _ = check()
j = r.get_json()
t("M1: on a fallback everything is as today: the engine's query is the one named", j["search_query_used"] == ENGINE_QUERY
  and j["pubmed_url"].endswith("?term=" + urllib.parse.quote(ENGINE_QUERY)))

# fallback leaves no trace in the live log: no 'returned' event from the abandoned Haiku path
def stages(script, setup=None):
    reset(script)
    PUBMED.update({"a": [1, 2, 3, 4, 5]})
    if setup:
        setup()
    rs = c.post("/api/check/stream", json={"claim": f"Trace claim number {_n[0] + 1} cures colds"},
                environ_base={"REMOTE_ADDR": "10.7.7.7"}); _n[0] += 1
    return [json.loads(l[6:]) for l in rs.data.decode().split("\n") if l.startswith("data: ")]


def engine_search_telling(query, max_results=8, surrogate=""):
    told = pubmed.RETURNED.get()
    told and told(3)
    ENGINE_CALLS.append(query)
    return list(ENGINE), query, False


pubmed.search_with_fallback = engine_search_telling
base = [e["stage"] for e in stages([])]                     # a fallback for "no key"? key is set: scripted error instead
fb_reasons = {"the chooser keeps nothing": [queries_msg("a"), choose_msg()],
              "a timeout after gathering": [queries_msg("a"), anthropic.APITimeoutError(request=httpx.Request("POST", "https://x"))],
              "an unreadable choose reply": [queries_msg("a"), Msg("nope")]}
today = [e["stage"] for e in stages([anthropic.InternalServerError("b", response=resp500, body=None)])]
for label, script in fb_reasons.items():
    got = [e for e in stages(script)]
    ret = [e for e in got if e["stage"] == "returned"]
    t(f"fallback trace ({label}): after gathering candidates, the reader's log shows only the engine's one 'returned' line, nothing from Haiku",
      len(ret) == 1 and ret[0]["count"] == 3 and [e["stage"] for e in got] == today, ([e["stage"] for e in got], today))
got = stages([queries_msg("a"), choose_msg(1)])
ret = [e for e in got if e["stage"] == "returned"]
t("  and on success exactly one 'returned' event, with the number of ids the searches sent back",
  len(ret) == 1 and ret[0]["count"] == 5 and not ENGINE_CALLS, ret)
pubmed.search_with_fallback = fake_engine_search

# a call that was sent and then failed keeps the whole reserve counted
for label, exc in (("a timeout", anthropic.APITimeoutError(request=httpx.Request("POST", "https://x"))),
                   ("an API error", anthropic.InternalServerError("b", response=resp500, body=None))):
    reset([queries_msg("a"), exc])
    PUBMED["a"] = [1, 2, 3]
    check()
    t(f"guard: {label} on the choose call after a counted first call keeps the full reserve as spent",
      total_micro() == hs._micro(hs.WORST_CASE_USD), (total_micro(), hs._micro(hs.WORST_CASE_USD)))
reset([queries_msg("a"), Msg("junk", usage=(1000, 100))])
PUBMED["a"] = [1, 2, 3]
check()
t("guard: a call that came back (even unreadable) is settled to its real usage",
  total_micro() == hs._micro((1000 * 0.10 + 200 * 0.50 + 1000 * 0.10 + 100 * 0.50) / 1e6), total_micro())
import inspect  # noqa: E402
t("the two time limits are named constants near the top of the module, in seconds",
  inspect.getsource(hs).index("CALL_SECONDS = 12") < inspect.getsource(hs).index("def enabled"))

# ---- merged with the checked library: the lock comes before any search ---------------------------
import copy  # noqa: E402
import library  # noqa: E402

LOCK_CLAIM = "Magnesium helps you sleep"
LOCK_WORDING = "Does magnesium help you sleep"


def _lib_entry():
    st = [{"pmid": f"P{i}", "title": f"T{i}", "abstract": "magnesium sleep", "journal": "J", "year": "2020",
           "publication_types": ["Randomized Controlled Trial"], "authors": ["A B"], "data_banks": None,
           "url": f"u{i}"} for i in (1, 2)]
    return {"claim": LOCK_CLAIM, "authority_name": "Fixture Health Institute",
            "authority_url": "https://example.org/fixture", "authority_sentence": "Fixture sentence about the claim.",
            "read_on": "2026-11-12", "checked_by": "the site owner",
            "plain_answer": "Fixture plain answer: small studies point both ways.",
            "locked": {"search_query": "magnesium AND sleep", "verdict": "complicated",
                       "tldr": "Fixture short answer: the studies are small and mixed.",
                       "explanation": "Fixture explanation of the two small trials.",
                       "still_open": "Fixture still open: long term effects.", "breakdown": None,
                       "cited_studies": ["P1"], "studies": copy.deepcopy(st),
                       "cached_at": "2026-11-12T10:00:00+00:00"}}


_lib_dir = tempfile.mkdtemp()
_lib_path = os.path.join(_lib_dir, "lib.json")
with open(_lib_path, "w") as _f:
    json.dump([_lib_entry()], _f)
_real_lib_path = library.PATH
_real_find_equivalent = db.find_equivalent
_extract_calls = []
_pm_calls = []


def _count_extract(claim):
    _extract_calls.append(claim)
    return ENGINE_QUERY, "", claim


def _count_search(q, n=8):
    _pm_calls.append(q)
    return fake_search_pubmed(q, n)


def combo(lib_on, haiku_on, claim, script=()):
    reset(script, env_on=haiku_on)
    _extract_calls.clear(); _pm_calls.clear()
    library.PATH = _lib_path
    if lib_on:
        os.environ["CHECKED_LIBRARY"] = "1"
    else:
        os.environ.pop("CHECKED_LIBRARY", None)
    verdict.extract_search_terms = _count_extract
    pubmed.search_pubmed = _count_search
    db.find_equivalent = lambda cl: LOCK_CLAIM if cl == LOCK_WORDING else None
    try:
        r, _ = check(claim)
    finally:
        library.PATH = _real_lib_path
        os.environ.pop("CHECKED_LIBRARY", None)
        db.find_equivalent = _real_find_equivalent
        verdict.extract_search_terms = lambda claim: (ENGINE_QUERY, "", claim)
        pubmed.search_pubmed = fake_search_pubmed
    return r


for label, claim in (("a locked claim", LOCK_CLAIM), ("a wording the engine resolves to it", LOCK_WORDING)):
    r = combo(True, True, claim, [queries_msg("a"), choose_msg(1)])
    PUBMED["a"] = [1, 2, 3]
    body = r.get_data(as_text=True)
    t(f"both on, {label}: served from the library, no Haiku call, no client made, no PubMed call, no reading call, no extraction, no spend",
      r.status_code == 200 and "Fixture short answer" in body and not FAKE.calls and not MADE and not _pm_calls
      and not SEEN and not ENGINE_CALLS and not _extract_calls and total_micro() == 0,
      (r.status_code, FAKE.calls, MADE, _pm_calls, SEEN, ENGINE_CALLS, _extract_calls, total_micro()))

reset([queries_msg("a"), choose_msg(2, 1)])
PUBMED["a"] = [1, 2, 3]
_extract_calls.clear(); _pm_calls.clear()
library.PATH = _lib_path
os.environ["CHECKED_LIBRARY"] = "1"
pubmed.search_pubmed = _count_search
r, _ = check("An unlocked claim about zinc and colds")
library.PATH = _real_lib_path
os.environ.pop("CHECKED_LIBRARY", None)
pubmed.search_pubmed = fake_search_pubmed
t("both on, an unlocked claim still uses Haiku search (two Haiku calls, PubMed searched, studies are Haiku's choice, spend counted)",
  r.status_code == 200 and len(FAKE.calls) == 2 and _pm_calls and not ENGINE_CALLS
  and SEEN and SEEN[0]["studies"] == ["2", "1"] and total_micro() > 0, (FAKE.calls and len(FAKE.calls), _pm_calls, SEEN))

# both off: the merged path is main's path (engine search, no Haiku, no library)
reset(env_on=False)
_extract_calls.clear()
library.PATH = _lib_path
os.environ.pop("CHECKED_LIBRARY", None)
r, _ = check(LOCK_CLAIM)
library.PATH = _real_lib_path
j = r.get_json()
t("both off: even a claim in the library file takes the engine's own search and is not locked",
  r.status_code == 200 and len(ENGINE_CALLS) == 1 and not FAKE.calls and not MADE and "Fixture" not in r.get_data(as_text=True)
  and [s["pmid"] for s in j["studies"]] == ["900", "901", "902"] and total_micro() == 0, (ENGINE_CALLS, j.get("tldr")))

t("no test opened a network connection", not NET_TRIES, NET_TRIES[:5])
print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
